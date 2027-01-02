"""Persist file handoffs and reconstruct their actual execution ownership."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, String, and_, cast, func, select
from sqlalchemy.orm import Session, sessionmaker

from core.workflow.file_reference import build_file_reference, parse_file_reference
from libs.datetime_utils import naive_utc_now
from models.agent_call import AgentCall, AgentCallFile, AgentCallMessage, AgentCallParentRun
from models.enums import MessageStatus
from models.model import Conversation, Message, UploadFile
from models.tools import ToolFile
from services.agent_calls.contracts import (
    CallStatus,
    DispatchInput,
    MessageKind,
    ParentScope,
    ParentSurface,
    PrincipalKind,
    TargetKind,
)
from services.agent_calls.files import CallFile, CallFileError, CallFileSlot, RunFileOwner

from .repository import (
    _call,
    _effective_call_deadline,
    _is_feedable,
    _matching_external_invocation,
    _parent,
    _parent_is_active,
    _read_parent_config,
    _scope_filters,
    _scope_from_row,
)
from .runtime_registration import agent_app_call_root_id
from .workflow_logs import find_logged_run


@dataclass(frozen=True, slots=True)
class OwnedFileContent:
    """A scoped file that may be streamed without opening a new metadata query."""

    description: CallFile
    storage_key: str


def record_id(reference: str) -> str:
    """Extract UUID identity and reject caller-supplied storage locators."""
    parsed = parse_file_reference(reference)
    if parsed is None or parsed.storage_key is not None:
        raise CallFileError("invalid_material_reference")
    try:
        return str(UUID(parsed.record_id))
    except ValueError as exc:
        raise CallFileError("invalid_material_reference") from exc


def describe_tool_file(file: ToolFile) -> CallFile:
    """Return stable metadata without exposing private storage or expiring tokens."""
    return CallFile(
        file.id, build_file_reference(record_id=file.id), file.name, file.mimetype, file.size, file.original_url
    )


def describe_delivery(file: AgentCallFile) -> CallFile:
    """Keep previously delivered metadata even after storage deletion."""
    return CallFile(
        file.file_id,
        build_file_reference(record_id=file.file_id),
        file.name,
        file.mime_type,
        file.size,
        file.source_url,
    )


def _delivery_for_parent(session: Session, scope: ParentScope, file_id: str) -> bool:
    """A delivery authorizes the Parent that actually received it."""
    return (
        session.scalar(
            select(AgentCallFile.id)
            .join(AgentCall, (AgentCall.id == AgentCallFile.call_id) & (AgentCall.tenant_id == AgentCallFile.tenant_id))
            .where(
                AgentCallFile.tenant_id == scope.tenant_id,
                AgentCallFile.file_id == file_id,
                AgentCall.parent_run_id == scope.parent_run_id,
                AgentCall.root_run_id == scope.root_run_id,
            )
            .limit(1)
        )
        is not None
    )


def selected_materials(
    session: Session,
    scope: ParentScope,
    references: tuple[str, ...],
    *,
    grants: frozenset[str] | None = None,
    require_all: bool = True,
) -> tuple[UploadFile | ToolFile, ...]:
    """Resolve only uploads already granted to this run or ToolFiles it owns or received."""
    if not references:
        return ()
    ids = tuple(dict.fromkeys(record_id(reference) for reference in references))
    parent = _parent(session, scope, lock=False) if grants is None or not set(ids).issubset(grants) else None
    if grants is None:
        assert parent is not None
        config = _read_parent_config(parent.config)
        grants = config.granted_upload_ids if config is not None else frozenset()
    uploads = {
        file.id: file
        for file in session.scalars(
            select(UploadFile).where(UploadFile.tenant_id == scope.tenant_id, UploadFile.id.in_(set(ids) & grants))
        )
    }
    tools = (
        {
            file.id: file
            for file in session.scalars(
                select(ToolFile).where(ToolFile.tenant_id == scope.tenant_id, ToolFile.id.in_(set(ids) - grants))
            )
            if (parent.native_run_id is not None and file.agent_run_id == parent.native_run_id)
            or _delivery_for_parent(session, scope, file.id)
        }
        if parent is not None and not set(ids).issubset(grants)
        else {}
    )
    result = {**tools, **uploads}
    if require_all and len(result) != len(ids):
        reason = (
            "file_deleted" if set(ids).issubset(set(uploads) | set(tools) | grants) else "material_scope_unavailable"
        )
        raise CallFileError(reason)
    return tuple(result[file_id] for file_id in ids if file_id in result)


class AgentCallFileRepository:
    """Verify Parent, child run and live grants using the existing Call mutex."""

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def reply_deliveries(
        self,
        *,
        tenant_id: str,
        app_id: str,
        conversation_id: str,
        principal: PrincipalKind,
        actor_id: str,
        message_ids: tuple[str, ...],
    ) -> list[tuple[str, RunFileOwner, OwnedFileContent]]:
        """Return only accepted direct handoffs to this sender's live Agent App turns.

        A staged tool file, an input grant or a nested Call cannot establish delivery.
        Recompute the same ownership chain for history and for each download.
        """
        roots = {agent_app_call_root_id(app_id, mid): mid for mid in message_ids}
        if not roots:
            return []
        parent = AgentCallParentRun
        if principal == PrincipalKind.ACCOUNT:
            sender = Message.from_account_id
            owner = Conversation.from_account_id
        else:
            sender = Message.from_end_user_id
            owner = Conversation.from_end_user_id
        stmt = (
            select(parent, AgentCallFile, ToolFile.file_key)
            .select_from(parent)
            .join(Message, Message.id == parent.source_message_id)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .join(AgentCall, AgentCall.parent_run_id == parent.id)
            .join(AgentCallFile, AgentCallFile.call_id == AgentCall.id)
            .join(ToolFile, ToolFile.id == AgentCallFile.file_id)
            .where(
                parent.tenant_id == tenant_id,
                parent.app_id == app_id,
                parent.principal_kind == principal,
                parent.principal_id == actor_id,
                parent.surface == ParentSurface.AGENT_APP,
                parent.parent_call_id.is_(None),
                parent.id == parent.root_run_id,
                parent.id.in_(roots),
                parent.native_run_id.is_not(None),
                parent.conversation_id == conversation_id,
                Message.conversation_id == conversation_id,
                Message.app_id == app_id,
                Message.status == MessageStatus.NORMAL,
                Message.error.is_(None),
                Conversation.app_id == app_id,
                Conversation.is_deleted.is_(False),
                sender == actor_id,
                owner == actor_id,
                AgentCall.tenant_id == tenant_id,
                AgentCall.root_run_id == parent.id,
                AgentCall.status == CallStatus.SUCCEEDED,
                AgentCall.delivery_consumed_at.is_not(None),
                AgentCallFile.tenant_id == tenant_id,
                ToolFile.tenant_id == tenant_id,
                ToolFile.user_id == actor_id,
                ToolFile.agent_run_id.is_not(None),
                # Native IDs may be compact or hyphenated. The External producer
                # is the durable Call itself, never a remote Task identifier.
                (
                    (
                        AgentCall.target_kind.in_((TargetKind.DIFY, TargetKind.TEMPORARY))
                        & (
                            func.replace(cast(ToolFile.agent_run_id, String), "-", "")
                            == func.replace(AgentCall.execution_ref, "-", "")
                        )
                    )
                    | ((AgentCall.target_kind == TargetKind.EXTERNAL) & (ToolFile.agent_run_id == AgentCall.id))
                ),
            )
            .order_by(AgentCallFile.created_at, AgentCallFile.id)
        )
        with self._sessions() as session:
            return [
                (
                    roots[row.id],
                    RunFileOwner(_scope_from_row(row), row.native_run_id),
                    OwnedFileContent(describe_delivery(file), key),
                )
                for row, file, key in session.execute(stmt)
                if row.native_run_id and row.source_message_id == roots[row.id]
            ]

    def resolve_owner(self, parent_run_id: str, run_id: str, child_call_id: str | None) -> RunFileOwner:
        """Resolve persisted identity after verification of a signed download/upload ticket."""
        with self._sessions() as session:
            row = session.get(AgentCallParentRun, parent_run_id)
            if row is None:
                raise CallFileError("permission_denied")
            owner = RunFileOwner(_scope_from_row(row), run_id, child_call_id)
            self._owned_run(session, owner, now=naive_utc_now(), lock=False, writing=False)
            return owner

    @staticmethod
    def _owned_run(
        session: Session, owner: RunFileOwner, *, now: datetime, lock: bool, writing: bool
    ) -> tuple[AgentCallParentRun, AgentCall | None]:
        if owner.child_call_id is None:
            parent = _parent(session, owner.scope, lock=lock)
            if parent.native_run_id != owner.run_id or (writing and not _parent_is_active(parent, now)):
                raise CallFileError("permission_denied")
            return parent, None
        parent, call, context = _call(session, owner.scope, owner.child_call_id, lock=lock)
        if call.target_kind not in (TargetKind.DIFY, TargetKind.TEMPORARY) or call.execution_ref not in (
            owner.run_id,
            UUID(owner.run_id).hex,
        ):
            raise CallFileError("permission_denied")
        if writing and (
            not _parent_is_active(parent, now)
            or now >= _effective_call_deadline(parent, call)
            or not _is_feedable(call, context)
        ):
            raise CallFileError("permission_denied")
        return parent, call

    def require_live(self, owner: RunFileOwner) -> None:
        """Reject allocation for expired, revoked or unrelated producer executions."""
        with self._sessions() as session:
            self._owned_run(session, owner, now=naive_utc_now(), lock=False, writing=True)

    def content(self, owner: RunFileOwner, file_id: str, *, local_file: bool) -> OwnedFileContent:
        """Authorize the referenced file against this actual runner before reading bytes."""
        with self._sessions() as session:
            now = naive_utc_now()
            parent, call = self._owned_run(session, owner, now=now, lock=False, writing=False)
            if call is None:
                config = _read_parent_config(parent.config)
                if local_file and config and file_id in config.granted_upload_ids:
                    return self._upload_content(session, owner.scope, file_id)
                if not local_file:
                    if _delivery_for_parent(session, owner.scope, file_id):
                        return self._tool_content(session, owner.scope, file_id)
                    own = session.scalar(
                        select(ToolFile).where(
                            ToolFile.tenant_id == owner.scope.tenant_id,
                            ToolFile.id == file_id,
                            ToolFile.agent_run_id == owner.run_id,
                        )
                    )
                    if own is not None:
                        return OwnedFileContent(describe_tool_file(own), own.file_key)
                raise CallFileError("permission_denied")

            nested = session.scalar(
                select(AgentCallParentRun).where(
                    AgentCallParentRun.tenant_id == owner.scope.tenant_id,
                    AgentCallParentRun.root_run_id == owner.scope.root_run_id,
                    AgentCallParentRun.parent_call_id == call.id,
                    AgentCallParentRun.native_run_id == owner.run_id,
                )
            )
            if (
                nested is not None
                and not local_file
                and _delivery_for_parent(session, _scope_from_row(nested), file_id)
            ):
                return self._tool_content(session, owner.scope, file_id)
            self._owned_run(session, owner, now=now, lock=False, writing=True)
            if not local_file:
                own = session.scalar(
                    select(ToolFile).where(
                        ToolFile.tenant_id == owner.scope.tenant_id,
                        ToolFile.id == file_id,
                        ToolFile.agent_run_id == owner.run_id,
                    )
                )
                if own is not None:
                    return OwnedFileContent(describe_tool_file(own), own.file_key)
            material_sets = session.scalars(
                select(AgentCallMessage.material_ids).where(
                    AgentCallMessage.tenant_id == call.tenant_id,
                    AgentCallMessage.call_id == call.id,
                    AgentCallMessage.kind == MessageKind.SUPPLEMENT.value,
                    AgentCallMessage.material_ids.is_not(None),
                )
            )
            selected = {record_id(ref) for ref in call.material_ids}
            selected.update(record_id(ref) for group in material_sets if group for ref in group)
            if file_id not in selected:
                raise CallFileError("permission_denied")
            (resource,) = selected_materials(session, owner.scope, (file_id,))
            if local_file and isinstance(resource, UploadFile):
                return self._upload_content(session, owner.scope, file_id)
            if not local_file and isinstance(resource, ToolFile):
                return OwnedFileContent(describe_tool_file(resource), resource.file_key)
            raise CallFileError("permission_denied")

    def supplement_materials(
        self, owner: RunFileOwner, references: tuple[str, ...]
    ) -> tuple[tuple[str, OwnedFileContent], ...]:
        """Resolve a delivered supplement's members while the original child retains access."""
        with self._sessions() as session:
            self._owned_run(session, owner, now=naive_utc_now(), lock=False, writing=True)
            return tuple(
                ("local_file", self._upload_content(session, owner.scope, item.id))
                if isinstance(item, UploadFile)
                else ("tool_file", OwnedFileContent(describe_tool_file(item), item.file_key))
                for item in selected_materials(session, owner.scope, references, require_all=False)
            )

    @staticmethod
    def _upload_content(session: Session, scope: ParentScope, file_id: str) -> OwnedFileContent:
        file = session.scalar(
            select(UploadFile).where(UploadFile.tenant_id == scope.tenant_id, UploadFile.id == file_id)
        )
        if file is None:
            raise CallFileError("file_deleted")
        item = CallFile(
            file.id,
            build_file_reference(record_id=file.id),
            file.name,
            file.mime_type or "application/octet-stream",
            file.size,
        )
        return OwnedFileContent(item, file.key)

    @staticmethod
    def _tool_content(session: Session, scope: ParentScope, file_id: str) -> OwnedFileContent:
        file = session.scalar(select(ToolFile).where(ToolFile.tenant_id == scope.tenant_id, ToolFile.id == file_id))
        if file is None:
            raise CallFileError("file_deleted")
        return OwnedFileContent(describe_tool_file(file), file.file_key)

    def owned_upload(
        self, owner: RunFileOwner, file_id: str, *, key: str, name: str, mime_type: str, size: int
    ) -> CallFile:
        """Commit an upload only for its live producer. Replaying a ticket preserves its identity."""
        with self._sessions.begin() as session:
            self._owned_run(session, owner, now=naive_utc_now(), lock=True, writing=True)
            file = self._persist_tool(
                session,
                owner,
                file_id,
                key=key,
                name=name,
                mime_type=mime_type,
                size=size,
                source_url=None,
            )
            return describe_tool_file(file)

    @staticmethod
    def _persist_tool(
        session: Session,
        owner: RunFileOwner,
        file_id: str,
        *,
        key: str,
        name: str,
        mime_type: str,
        size: int,
        source_url: str | None,
    ) -> ToolFile:
        file = session.get(ToolFile, file_id)
        if file is not None:
            if (
                file.tenant_id != owner.scope.tenant_id
                or file.agent_run_id != owner.run_id
                or file.file_key.rsplit("/", 1)[0] != key.rsplit("/", 1)[0]
                or file.name != name
                or file.mimetype != mime_type
            ):
                raise CallFileError("file_receipt_conflict")
            return file
        file = ToolFile(
            tenant_id=owner.scope.tenant_id,
            user_id=owner.scope.principal_id,
            conversation_id=owner.scope.conversation_id,
            file_key=key,
            name=name,
            mimetype=mime_type,
            size=size,
            original_url=source_url,
            agent_run_id=owner.run_id,
        )
        file.id = file_id
        session.add(file)
        session.flush()
        return file

    def publish_child(self, owner: RunFileOwner, file_id: str, *, slot: CallFileSlot | None = None) -> CallFile:
        """Atomically publish a live child's own upload and its optional output position."""
        if owner.child_call_id is None:
            raise CallFileError("permission_denied")
        with self._sessions.begin() as session:
            _, call = self._owned_run(session, owner, now=naive_utc_now(), lock=True, writing=True)
            assert call is not None
            file = session.scalar(
                select(ToolFile).where(
                    ToolFile.id == file_id, ToolFile.tenant_id == call.tenant_id, ToolFile.agent_run_id == owner.run_id
                )
            )
            if file is None:
                raise CallFileError("permission_denied")
            return self._link(session, call, file, slot)

    @staticmethod
    def _bind_slot(call: AgentCall, file_id: str, slot: CallFileSlot) -> None:
        """Bind a position under the Call lock. A retry cannot replace another file or change a group's type."""
        slots = call.output_file_slots or []
        for previous in slots:
            if previous["variable_name"] == slot.variable_name:
                if previous["variable_type"] != slot.variable_type:
                    raise CallFileError("file_variable_type_conflict")
                if previous["variable_index"] == slot.variable_index:
                    if previous["file_id"] != file_id:
                        raise CallFileError("file_position_conflict")
                    return
        call.output_file_slots = [*slots, {**slot.model_dump(mode="json"), "file_id": file_id}]

    @staticmethod
    def _link(session: Session, call: AgentCall, file: ToolFile, slot: CallFileSlot | None) -> CallFile:
        """Record one physical delivery and any named uses in the same owner-checked transaction."""
        linked = session.scalar(
            select(AgentCallFile).where(
                AgentCallFile.tenant_id == call.tenant_id,
                AgentCallFile.call_id == call.id,
                AgentCallFile.file_id == file.id,
            )
        )
        if linked is None:
            linked = AgentCallFile(
                id=str(uuid4()),
                tenant_id=call.tenant_id,
                call_id=call.id,
                file_id=file.id,
                name=file.name,
                mime_type=file.mimetype,
                size=file.size,
                source_url=file.original_url,
            )
            session.add(linked)
        if slot is not None:
            AgentCallFileRepository._bind_slot(call, file.id, slot)
        return describe_delivery(linked)

    def publish_external(
        self,
        attempt: DispatchInput,
        file_id: str,
        *,
        key: str,
        name: str,
        mime_type: str,
        size: int,
        source_url: str | None,
        slot: CallFileSlot | None = None,
    ) -> CallFile:
        """Attach only the original transport's verified output before the Call is settled."""
        with self._sessions.begin() as session:
            _, call, _ = _call(session, attempt.scope, attempt.permit.call_id, lock=True)
            if (
                call.target_kind != TargetKind.EXTERNAL
                or call.dispatch_token != attempt.permit.dispatch_token
                or call.snapshot_id != attempt.permit.snapshot_id
                or call.terminal_at is not None
            ):
                raise CallFileError("permission_denied")
            invocation = _matching_external_invocation(session, attempt.scope, call, call.id)
            if invocation is None or invocation.remote_state != "completed":
                raise CallFileError("permission_denied")
            file = self._persist_tool(
                session,
                RunFileOwner(attempt.scope, call.id),
                file_id,
                key=key,
                name=name,
                mime_type=mime_type,
                size=size,
                source_url=source_url,
            )
            return self._link(session, call, file, slot)

    def list_delivered(self, scope: ParentScope, call_id: str) -> tuple[CallFile, ...]:
        """Project metadata from the exact Parent/Call pair."""
        with self._sessions() as session:
            _, call, _ = _call(session, scope, call_id, lock=False)
            return tuple(
                describe_delivery(row)
                for row in session.scalars(
                    select(AgentCallFile)
                    .where(AgentCallFile.tenant_id == scope.tenant_id, AgentCallFile.call_id == call.id)
                    .order_by(AgentCallFile.created_at, AgentCallFile.id)
                )
            )

    def is_managed_tool(self, tenant_id: str, file_id: str) -> bool:
        """Route scoped ToolFiles through this boundary even when another run presents their reference."""
        with self._sessions() as session:
            return (
                session.scalar(
                    select(ToolFile.id).where(
                        ToolFile.tenant_id == tenant_id, ToolFile.id == file_id, ToolFile.agent_run_id.is_not(None)
                    )
                )
                is not None
            )

    def is_own_run_tool(self, owner: RunFileOwner, file_id: str) -> bool:
        """Return True only when this top-level Parent run itself uploaded the ToolFile."""
        if owner.child_call_id is not None:
            return False
        with self._sessions() as session:
            return (
                session.scalar(
                    select(ToolFile.id).where(
                        ToolFile.tenant_id == owner.scope.tenant_id,
                        ToolFile.id == file_id,
                        ToolFile.agent_run_id == owner.run_id,
                    )
                )
                is not None
            )

    def has_storage_reference(self, tenant_id: str, key: str) -> bool:
        """Avoid deleting a committed file when a concurrent replay wins."""
        with self._sessions() as session:
            return (
                session.scalar(
                    select(ToolFile.id).where(ToolFile.tenant_id == tenant_id, ToolFile.file_key == key).limit(1)
                )
                is not None
            )

    def retired_child_files(self, limit: int = 64) -> tuple[tuple[str, str, str], ...]:
        """Find only undelivered staged files of confirmed terminal Native children."""
        normalized_run = func.replace(cast(ToolFile.agent_run_id, String), "-", "")
        normalized_execution = func.replace(AgentCall.execution_ref, "-", "")
        delivered = (
            select(AgentCallFile.id)
            .where(AgentCallFile.tenant_id == ToolFile.tenant_id, AgentCallFile.file_id == ToolFile.id)
            .exists()
        )
        with self._sessions() as session:
            records = session.execute(
                select(ToolFile.tenant_id, ToolFile.id, ToolFile.file_key)
                .join(
                    AgentCall,
                    and_(AgentCall.tenant_id == ToolFile.tenant_id, normalized_execution == normalized_run),
                )
                .where(
                    ToolFile.agent_run_id.is_not(None),
                    AgentCall.target_kind.in_((TargetKind.DIFY.value, TargetKind.TEMPORARY.value)),
                    AgentCall.terminal_at.is_not(None),
                    ~delivered,
                )
                .order_by(ToolFile.id)
                .limit(limit)
            )
            return tuple((tenant_id, file_id, key) for tenant_id, file_id, key in records)

    def forget_retired_file(self, tenant_id: str, file_id: str, key: str) -> None:
        """Clear metadata for the exact deleted staged file while protecting all handoffs."""
        with self._sessions.begin() as session:
            file = session.scalar(
                select(ToolFile)
                .where(ToolFile.tenant_id == tenant_id, ToolFile.id == file_id, ToolFile.file_key == key)
                .with_for_update()
            )
            if file is not None:
                session.delete(file)

    def agent_log_content(
        self,
        *,
        tenant_id: str,
        account_id: str,
        app_id: str,
        agent_id: str,
        conversation_id: str,
        message_id: str,
        root_run_id: str,
        call_id: str,
        file_id: str,
    ) -> OwnedFileContent:
        """Require the retained Agent App message and its actual delegation root."""
        with self._sessions() as session:
            root = session.scalar(
                select(AgentCallParentRun.id)
                .join(Conversation, Conversation.id == AgentCallParentRun.conversation_id)
                .join(Message, Message.conversation_id == Conversation.id)
                .where(
                    AgentCallParentRun.id == root_run_id,
                    AgentCallParentRun.root_run_id == root_run_id,
                    AgentCallParentRun.tenant_id == tenant_id,
                    AgentCallParentRun.app_id == app_id,
                    AgentCallParentRun.parent_agent_id == agent_id,
                    AgentCallParentRun.principal_kind == PrincipalKind.ACCOUNT,
                    AgentCallParentRun.principal_id == account_id,
                    AgentCallParentRun.parent_call_id.is_(None),
                    AgentCallParentRun.surface == ParentSurface.AGENT_APP,
                    Conversation.app_id == app_id,
                    Conversation.id == conversation_id,
                    Conversation.is_deleted.is_(False),
                    Message.app_id == app_id,
                    Message.id == message_id,
                )
            )
            if root is None:
                raise CallFileError("permission_denied")
            return self._log_delivery_content(
                session, tenant_id, account_id, root, call_id, file_id, AgentCallParentRun.id == root
            )

    def workflow_log_content(
        self, *, tenant_id: str, account_id: str, app_id: str, workflow_run_id: str, call_id: str, file_id: str
    ) -> OwnedFileContent:
        """Recheck the published source and, for Chatflow, the turn's exact Agent node attempts."""
        with self._sessions() as session:
            run = find_logged_run(session, tenant_id, app_id, workflow_run_id)
            if run is None:
                raise CallFileError("permission_denied")
            return self._log_delivery_content(
                session,
                tenant_id,
                account_id,
                workflow_run_id,
                call_id,
                file_id,
                AgentCallParentRun.app_id == app_id,
                AgentCallParentRun.workflow_run_id == workflow_run_id,
                AgentCallParentRun.parent_call_id.is_(None),
                AgentCallParentRun.surface == ParentSurface.WORKFLOW,
                *run.delivery_filters(),
            )

    def scoped_log_content(
        self, scope: ParentScope, *, account_id: str, call_id: str, file_id: str
    ) -> OwnedFileContent:
        """Read only a direct delivery from an admitted Console log scope.

        The caller must admit the original node or Native target log before
        resolving its scope. Revalidate that scope and the independent file
        ownership before returning storage metadata to the download adapter.
        """
        with self._sessions() as session:
            return self._log_delivery_content(
                session,
                scope.tenant_id,
                account_id,
                scope.root_run_id,
                call_id,
                file_id,
                *_scope_filters(scope),
            )

    def scoped_log_deliveries(
        self, scope: ParentScope, *, account_id: str, call_id: str, file_ids: frozenset[str]
    ) -> dict[str, OwnedFileContent | None]:
        """Return only authorized deliveries. A missing ToolFile leaves a deletion marker."""
        if not file_ids or scope.principal_kind != PrincipalKind.ACCOUNT or scope.principal_id != account_id:
            return {}
        with self._sessions() as session:
            return self._log_deliveries(
                session, scope.tenant_id, account_id, scope.root_run_id, call_id, file_ids, *_scope_filters(scope)
            )

    @classmethod
    def _log_delivery_content(
        cls,
        session: Session,
        tenant_id: str,
        account_id: str,
        root_run_id: str,
        call_id: str,
        file_id: str,
        *parent_filters: ColumnElement[bool],
    ) -> OwnedFileContent:
        """Recheck the selected file even when a previous log read offered a link."""
        deliveries = cls._log_deliveries(
            session, tenant_id, account_id, root_run_id, call_id, frozenset({file_id}), *parent_filters
        )
        if file_id not in deliveries:
            raise CallFileError("permission_denied")
        content = deliveries[file_id]
        if content is None:
            raise CallFileError("file_deleted")
        return content

    @staticmethod
    def _log_deliveries(
        session: Session,
        tenant_id: str,
        account_id: str,
        root_run_id: str,
        call_id: str,
        file_ids: frozenset[str],
        *parent_filters: ColumnElement[bool],
    ) -> dict[str, OwnedFileContent | None]:
        """Require the original Account and exact file association independently of log access."""
        rows = session.execute(
            select(AgentCallFile, ToolFile.file_key)
            .select_from(AgentCallFile)
            .join(AgentCall, (AgentCall.id == AgentCallFile.call_id) & (AgentCall.tenant_id == AgentCallFile.tenant_id))
            .join(
                AgentCallParentRun,
                (AgentCallParentRun.id == AgentCall.parent_run_id)
                & (AgentCallParentRun.tenant_id == AgentCall.tenant_id),
            )
            .outerjoin(ToolFile, ToolFile.id == AgentCallFile.file_id)
            .where(
                AgentCallFile.tenant_id == tenant_id,
                AgentCallFile.call_id == call_id,
                AgentCallFile.file_id.in_(file_ids),
                AgentCall.root_run_id == root_run_id,
                AgentCallParentRun.root_run_id == root_run_id,
                AgentCallParentRun.principal_kind == PrincipalKind.ACCOUNT,
                AgentCallParentRun.principal_id == account_id,
                ToolFile.id.is_(None) | ((ToolFile.tenant_id == tenant_id) & (ToolFile.user_id == account_id)),
                *parent_filters,
            )
        )
        return {
            delivery.file_id: OwnedFileContent(describe_delivery(delivery), key) if key is not None else None
            for delivery, key in rows
        }

    def workflow_output_tool_ids(
        self, scope: ParentScope, native_run_id: str, candidates: frozenset[str]
    ) -> frozenset[str]:
        """Resolve scoped outputs against the actual Workflow Parent run and its Call deliveries."""
        if not candidates:
            return frozenset()
        with self._sessions() as session:
            parent = _parent(session, scope, lock=False)
            if parent.native_run_id != str(UUID(native_run_id)) or scope.surface != ParentSurface.WORKFLOW:
                raise CallFileError("permission_denied")
            delivered = (
                select(AgentCallFile.file_id)
                .join(
                    AgentCall,
                    (AgentCall.id == AgentCallFile.call_id) & (AgentCall.tenant_id == AgentCallFile.tenant_id),
                )
                .where(
                    AgentCallFile.tenant_id == scope.tenant_id,
                    AgentCall.parent_run_id == scope.parent_run_id,
                    AgentCall.root_run_id == scope.root_run_id,
                )
            )
            return frozenset(
                session.scalars(
                    select(ToolFile.id).where(
                        ToolFile.tenant_id == scope.tenant_id,
                        ToolFile.id.in_(candidates),
                        ToolFile.agent_run_id.is_not(None),
                        (ToolFile.agent_run_id == parent.native_run_id) | ToolFile.id.in_(delivered),
                    )
                )
            )
