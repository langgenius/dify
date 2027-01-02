"""Bridge scoped Agent Call files to the existing storage and signed file data plane."""

import hashlib
import hmac
import logging
from collections.abc import Iterator
from pathlib import PurePosixPath
from typing import IO
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from pydantic import BaseModel, Field, ValidationError

from adapters.agent_call_launch import AgentCallLaunchGateway
from configs import dify_config
from core.tools.signature import bind_file_uri
from extensions.ext_storage import storage
from graphon.file import FileTransferMethod, get_file_type_by_mime_type
from models.enums import MessageFileBelongsTo
from repositories.agent_calls.files import AgentCallFileRepository, OwnedFileContent, record_id
from repositories.agent_calls.runtime_registration import AgentCallRuntimeRegistration, agent_app_call_root_id
from services.agent_calls.contracts import AgentCallError, DispatchInput, ParentScope, PrincipalKind
from services.agent_calls.files import (
    Attachment,
    CallFile,
    CallFileError,
    CallFileSlot,
    CallLogFileAvailability,
    FileAuthority,
    RunFileOwner,
)
from services.agent_calls.ports import ParentExecutionAccess
from services.entities.message_entities import MessageAccount, MessageActor, MessageFileRecord
from services.errors.file import FileTooLargeError
from services.file_upload_policy import configured_file_upload_policy

logger = logging.getLogger(__name__)


class _Ticket(BaseModel):
    message_id: str | None = None
    parent_run_id: str
    run_id: str
    child_call_id: str | None = None
    file_id: str
    local_file: bool = False
    name: str = ""
    mime_type: str = ""
    max_size: int = Field(default=0, ge=0)


class AgentCallFiles:
    """Mint purpose-bound file transfers while reauthorizing every use."""

    def __init__(
        self,
        *,
        repository: AgentCallFileRepository,
        registrations: AgentCallRuntimeRegistration,
        launch: AgentCallLaunchGateway,
        access: ParentExecutionAccess,
        secret: str,
        link_seconds: int,
    ) -> None:
        self._repository = repository
        self._registrations = registrations
        self._launch = launch
        self._access = access
        self._signer = URLSafeTimedSerializer(secret)
        self._link_seconds = link_seconds

    def open(self, authority: FileAuthority) -> RunFileOwner:
        """Resolve a Parent launch or a child already bound to the supplied native runner."""
        try:
            run_id = str(UUID(authority.run_id))
            if authority.call_id is None and authority.capability is not None and authority.dispatch_token is None:
                scope = self._launch.open(authority.capability, run_id)
                owner = RunFileOwner(scope, run_id)
            elif authority.call_id is not None and authority.dispatch_token is not None:
                call_id = str(UUID(authority.call_id))
                work = self._registrations.get_native_work(call_id)
                if (
                    work is None
                    or not work.dispatch_token
                    or not work.execution_ref
                    or not hmac.compare_digest(work.dispatch_token, str(UUID(authority.dispatch_token)))
                    or UUID(work.execution_ref) != UUID(run_id)
                ):
                    raise CallFileError("permission_denied")
                if authority.capability is not None:
                    self._launch.open(authority.capability, run_id)
                owner = RunFileOwner(work.scope, run_id, call_id)
            else:
                raise CallFileError("permission_denied")
        except (ValueError, AgentCallError) as exc:
            raise CallFileError("permission_denied") from exc
        self._require_access(owner.scope)
        return owner

    def _require_access(self, scope: ParentScope) -> None:
        """Revalidate the original actor rather than inheriting a file creator's privileges."""
        try:
            allowed = self._access.can_run_parent(scope)
        except AgentCallError as exc:
            raise CallFileError("permission_denied") from exc
        if not allowed:
            raise CallFileError("permission_denied")

    @staticmethod
    def _ticket(owner: RunFileOwner, file_id: str, **claims: str | int | bool) -> _Ticket:
        return _Ticket.model_validate(
            {
                "parent_run_id": owner.scope.parent_run_id,
                "run_id": owner.run_id,
                "child_call_id": owner.child_call_id,
                "file_id": file_id,
                **claims,
            }
        )

    def _read_ticket(self, ticket: str, *, purpose: str) -> tuple[_Ticket, RunFileOwner]:
        """Decode an expiring transport ticket and reconstruct current durable grants."""
        try:
            claims = _Ticket.model_validate(
                self._signer.loads(ticket, salt=f"agent-call-files:{purpose}", max_age=self._link_seconds)
            )
        except SignatureExpired as exc:
            raise CallFileError("link_expired") from exc
        except (BadSignature, ValidationError) as exc:
            raise CallFileError("permission_denied") from exc
        owner = self._repository.resolve_owner(claims.parent_run_id, claims.run_id, claims.child_call_id)
        self._require_access(owner.scope)
        return claims, owner

    def upload_uri(self, owner: RunFileOwner, name: str, mime_type: str, max_size: int) -> str:
        """Issue one upload receipt for the exact live producer."""
        self._repository.require_live(owner)
        if not name or len(name) > 255 or PurePosixPath(name).name != name or "\\" in name:
            raise CallFileError("invalid_filename")
        claims = self._ticket(owner, str(uuid4()), name=name, mime_type=mime_type, max_size=max_size)
        ticket = self._signer.dumps(claims.model_dump(), salt="agent-call-files:upload")
        return f"/files/agent-call/upload?ticket={ticket}"

    def upload(self, ticket: str, file: IO[bytes], *, name: str, mime_type: str) -> CallFile:
        """Commit a bounded byte transfer against its signed receipt and live producer.

        A filename is not evidence of an image. Reject mislabeled model media
        before persisting the upload or granting any child access to its bytes.
        """
        claims, owner = self._read_ticket(ticket, purpose="upload")
        if claims.name != name or claims.mime_type != mime_type:
            raise CallFileError("permission_denied")
        self._repository.require_live(owner)
        content = file.read(claims.max_size + 1)
        if len(content) > claims.max_size:
            raise CallFileError("material_size_exceeded")
        self._validate_metadata(name, len(content))
        self._validate_image_signature(mime_type, content)
        key = self._save(owner.scope.tenant_id, claims.file_id, content)
        try:
            return self._repository.owned_upload(
                owner, claims.file_id, key=key, name=name, mime_type=mime_type, size=len(content)
            )
        finally:
            self._discard_uncommitted(owner.scope.tenant_id, key)

    def uses_scoped_download(self, owner: RunFileOwner, reference: str, *, local_file: bool) -> bool:
        """Keep the ordinary file read path for unrestricted files on the top-level Parent."""
        return (
            owner.child_call_id is not None
            or local_file
            or self._repository.is_managed_tool(owner.scope.tenant_id, record_id(reference))
        )

    def can_use_model_media(self, owner: RunFileOwner, reference: str, *, local_file: bool) -> bool:
        """Allow ordinary model-media relay only for a top-level Parent's own authorized files."""
        if owner.child_call_id is not None:
            return False
        if local_file:
            return True
        return self._repository.is_own_run_tool(owner, record_id(reference))

    def download_uri(self, owner: RunFileOwner, reference: str, *, local_file: bool) -> tuple[CallFile, str]:
        """Authorize this reference and mint a fresh link without storing a transport token."""
        file_id = record_id(reference)
        content = self._repository.content(owner, file_id, local_file=local_file)
        self._require_stored(content.storage_key)
        claims = self._ticket(owner, file_id, local_file=local_file)
        ticket = self._signer.dumps(claims.model_dump(), salt="agent-call-files:download")
        return content.description, f"/files/agent-call/download?ticket={ticket}"

    def download(self, ticket: str) -> tuple[CallFile, Iterator[bytes]]:
        """Recheck revocation and existence after authenticating an expiring link."""
        if ticket.startswith("reply."):
            return self._download_reply(ticket.removeprefix("reply."))
        claims, owner = self._read_ticket(ticket, purpose="download")
        content = self._repository.content(owner, claims.file_id, local_file=claims.local_file)
        return self._download_content(content)

    def reply_files(
        self, *, tenant_id: str, app_id: str, conversation_id: str, actor: MessageActor, message_ids: tuple[str, ...]
    ) -> dict[str, list[MessageFileRecord]]:
        """Project fresh owner-bound cards for admitted turns without copying blobs or persisting URLs."""
        if isinstance(actor, MessageAccount):
            principal, actor_id = PrincipalKind.ACCOUNT, actor.account_id
        elif actor.is_web_app:
            principal, actor_id = PrincipalKind.END_USER, actor.end_user_id
        else:
            return {}
        deliveries = self._repository.reply_deliveries(
            tenant_id=tenant_id,
            app_id=app_id,
            conversation_id=conversation_id,
            principal=principal,
            actor_id=actor_id,
            message_ids=message_ids,
        )
        cards: dict[str, list[MessageFileRecord]] = {}
        seen: set[tuple[str, str]] = set()
        allowed: dict[str, bool] = {}
        for mid, owner, content in deliveries:
            if mid not in allowed:
                try:
                    self._require_access(owner.scope)
                    allowed[mid] = True
                except AgentCallError:
                    allowed[mid] = False
            file = content.description
            if (
                allowed[mid]
                and (mid, file.id) not in seen
                and self._storage_status(content.storage_key) == CallLogFileAvailability.AVAILABLE
            ):
                seen.add((mid, file.id))
                claims = self._ticket(owner, file.id, message_id=mid)
                ticket = self._signer.dumps(claims.model_dump(), salt="agent-call-files:reply")
                uri = f"/files/agent-call/download?ticket=reply.{ticket}"
                cards.setdefault(mid, []).append(
                    MessageFileRecord(
                        id=file.id,
                        filename=file.name,
                        mime_type=file.mime_type,
                        size=file.size,
                        type=get_file_type_by_mime_type(file.mime_type).value,
                        url=bind_file_uri(uri, dify_config.FILES_URL),
                        transfer_method=FileTransferMethod.TOOL_FILE.value,
                        belongs_to=MessageFileBelongsTo.ASSISTANT.value,
                        upload_file_id=None,
                    )
                )
        return cards

    def _download_reply(self, ticket: str) -> tuple[CallFile, Iterator[bytes]]:
        """Recheck the message and direct delivery on each read. A card never grants runtime access."""
        claims, owner = self._read_ticket(ticket, purpose="reply")
        scope = owner.scope
        if not claims.message_id or not scope.conversation_id or owner.child_call_id is not None:
            raise CallFileError("permission_denied")
        deliveries = self._repository.reply_deliveries(
            tenant_id=scope.tenant_id,
            app_id=scope.app_id,
            conversation_id=scope.conversation_id,
            principal=scope.principal_kind,
            actor_id=scope.principal_id,
            message_ids=(claims.message_id,),
        )
        for _, recorded, content in deliveries:
            if recorded == owner and content.description.id == claims.file_id:
                return self._download_content(content)
        raise CallFileError("permission_denied")

    def supplement_materials(self, owner: RunFileOwner, references: tuple[str, ...]) -> tuple[list[Attachment], bool]:
        """Return only canonical, live attachments and report any unavailable members."""
        self._require_access(owner.scope)
        members = self._repository.supplement_materials(owner, references)
        available: list[Attachment] = [
            {"transfer_method": kind, "reference": member.description.reference}
            for kind, member in members
            if self._storage_status(member.storage_key) == CallLogFileAvailability.AVAILABLE
        ]
        return available, len(available) != len({record_id(reference) for reference in references})

    def publish_child(self, owner: RunFileOwner, reference: str, *, slot: CallFileSlot | None = None) -> CallFile:
        """Publish a live child's stored file at its optional output position after authorization."""
        if not reference.startswith("dify-file-ref:"):
            raise CallFileError("invalid_material_reference")
        self._require_access(owner.scope)
        file_id = record_id(reference)
        content = self._repository.content(owner, file_id, local_file=False)
        self._require_stored(content.storage_key)
        return self._repository.publish_child(owner, file_id, slot=slot)

    def list_delivered(self, scope: ParentScope, call_id: str) -> tuple[CallFile, ...]:
        """Recover file metadata for an exact historical or active Call."""
        return self._repository.list_delivered(scope, call_id)

    def deliver_external_file(
        self,
        attempt: DispatchInput,
        *,
        delivery_key: str,
        name: str,
        mime_type: str,
        content: bytes,
        source_url: str | None,
        slot: CallFileSlot | None = None,
    ) -> CallFile:
        """Persist a verified original Invocation's file with safe source provenance."""
        self._require_access(attempt.scope)
        self._validate_metadata(name, len(content))
        call_id = attempt.permit.call_id
        file_id = str(uuid5(NAMESPACE_URL, f"dify:agent-call:{call_id}:{delivery_key}"))
        key = self._save(attempt.scope.tenant_id, file_id, content)
        try:
            return self._repository.publish_external(
                attempt,
                file_id,
                key=key,
                name=name,
                mime_type=mime_type,
                size=len(content),
                source_url=source_url,
                slot=slot,
            )
        finally:
            self._discard_uncommitted(attempt.scope.tenant_id, key)

    @staticmethod
    def _validate_image_signature(mime_type: str, content: bytes) -> None:
        """Reject invalid signatures for model image formats without decoding untrusted pixels.

        Older sandboxes may re-upload a login page under the requested image
        name. Other media continue through the existing upload policy.
        """
        match mime_type.partition(";")[0].strip().lower():
            case "image/png":
                valid = content.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
            case "image/jpeg" | "image/jpg":
                valid = content.startswith(b"\xff\xd8\xff")
            case "image/gif":
                valid = content.startswith((b"GIF87a", b"GIF89a"))
            case "image/webp":
                valid = content.startswith(b"RIFF") and content[8:12] == b"WEBP"
            case _:
                return
        if not valid:
            raise CallFileError("material_type_not_supported")

    @staticmethod
    def _validate_metadata(name: str, size: int) -> None:
        try:
            configured_file_upload_policy().prepare_upload(
                filename=name, size=size, allowed_extensions=None, default_file_size_limit=None
            )
        except FileTooLargeError as exc:
            raise CallFileError("material_size_exceeded") from exc
        except ValueError as exc:
            raise CallFileError("material_type_not_supported") from exc

    @staticmethod
    def _save(tenant_id: str, file_id: str, content: bytes) -> str:
        """Stage one attempt at an isolated storage key for safe compensation."""
        digest = hashlib.sha256(content).hexdigest()
        key = f"agent-call/{tenant_id}/{file_id}/{digest}/{uuid4().hex}"
        try:
            storage.save(key, content)
        except Exception as exc:
            try:
                storage.delete(key)
            except Exception:
                logger.warning("Could not compensate staged Agent Call file %s", file_id)
            raise CallFileError("file_storage_unavailable") from exc
        return key

    def _discard_uncommitted(self, tenant_id: str, key: str) -> None:
        """Compensate only this attempt's storage object after a confirmed metadata outcome."""
        try:
            if not self._repository.has_storage_reference(tenant_id, key):
                storage.delete(key)
        except Exception:
            logger.warning("Could not compensate unreferenced Agent Call file creation")

    def cleanup_retired_children(self) -> None:
        """Remove only abandoned staging owned by an already settled child."""
        for tenant_id, file_id, key in self._repository.retired_child_files():
            try:
                storage.delete(key)
                self._repository.forget_retired_file(tenant_id, file_id, key)
            except Exception:
                logger.warning("Could not retire staged Agent Call file %s", file_id)

    def download_agent_log_file(
        self,
        *,
        tenant_id: str,
        account_id: str,
        app_id: str,
        agent_id: str,
        conversation_id: str,
        message_id: str,
        call_id: str,
        file_id: str,
    ) -> tuple[CallFile, Iterator[bytes]]:
        """Stream one result file after resource admission on the Agent log."""
        content = self._repository.agent_log_content(
            tenant_id=tenant_id,
            account_id=account_id,
            app_id=app_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            message_id=message_id,
            root_run_id=agent_app_call_root_id(app_id, message_id),
            call_id=call_id,
            file_id=file_id,
        )
        return self._download_content(content)

    def download_workflow_log_file(
        self, *, tenant_id: str, account_id: str, app_id: str, workflow_run_id: str, call_id: str, file_id: str
    ) -> tuple[CallFile, Iterator[bytes]]:
        """Stream one result file after resource admission on the Workflow log."""
        content = self._repository.workflow_log_content(
            tenant_id=tenant_id,
            account_id=account_id,
            app_id=app_id,
            workflow_run_id=workflow_run_id,
            call_id=call_id,
            file_id=file_id,
        )
        return self._download_content(content)

    def download_scoped_log_file(
        self, scope: ParentScope, *, account_id: str, call_id: str, file_id: str
    ) -> tuple[CallFile, Iterator[bytes]]:
        """Stream a direct delivery after Console log admission and independent file authorization."""
        return self._download_content(
            self._repository.scoped_log_content(scope, account_id=account_id, call_id=call_id, file_id=file_id)
        )

    def log_file_availability(
        self, scope: ParentScope, *, account_id: str, call_id: str, file_ids: frozenset[str]
    ) -> dict[str, CallLogFileAvailability]:
        """Check storage once per authorized object, after releasing the database session."""
        deliveries = self._repository.scoped_log_deliveries(
            scope, account_id=account_id, call_id=call_id, file_ids=file_ids
        )
        checked: dict[str, CallLogFileAvailability] = {}
        result = dict.fromkeys(file_ids, CallLogFileAvailability.PERMISSION_DENIED)
        for file_id, content in deliveries.items():
            if content is None:
                result[file_id] = CallLogFileAvailability.DELETED
            else:
                key = content.storage_key
                if key not in checked:
                    checked[key] = self._storage_status(key)
                result[file_id] = checked[key]
        return result

    @staticmethod
    def _storage_status(key: str) -> CallLogFileAvailability:
        """An indeterminate storage failure must not imply deletion or disclose the object key."""
        try:
            return (
                CallLogFileAvailability.AVAILABLE if storage.exists_for_read(key) else CallLogFileAvailability.DELETED
            )
        except FileNotFoundError:
            return CallLogFileAvailability.DELETED
        except Exception:
            logger.warning("Could not check Agent Call file availability")
            return CallLogFileAvailability.PERMISSION_DENIED

    @classmethod
    def _require_stored(cls, key: str) -> None:
        """Reject absent or inaccessible objects after validating the caller's ownership."""
        status = cls._storage_status(key)
        if status == CallLogFileAvailability.DELETED:
            raise CallFileError("file_deleted")
        if status != CallLogFileAvailability.AVAILABLE:
            raise CallFileError("permission_denied")

    @classmethod
    def _download_content(cls, content: OwnedFileContent) -> tuple[CallFile, Iterator[bytes]]:
        """Stream freshly authorized content only after rechecking its current storage status."""
        cls._require_stored(content.storage_key)
        try:
            return content.description, storage.load(content.storage_key, stream=True)
        except FileNotFoundError as exc:
            raise CallFileError("file_deleted") from exc

    def workflow_output_download_uri(self, owner: RunFileOwner, file_id: str) -> str:
        """Authorize a new transport ticket for a verified Workflow output reference."""
        self._require_access(owner.scope)
        _, uri = self.download_uri(owner, file_id, local_file=False)
        return uri

    def workflow_output_tool_ids(
        self, scope: ParentScope, native_run_id: str, candidates: frozenset[str]
    ) -> frozenset[str]:
        """Return protected files that this verified Workflow Parent may publish."""
        try:
            self._require_access(scope)
            return self._repository.workflow_output_tool_ids(scope, native_run_id, candidates)
        except (AgentCallError, ValueError):
            return frozenset()
