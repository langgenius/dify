"""Read Agent package configuration and register resource metadata without storage I/O."""

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final
from uuid import UUID

from sqlalchemy import Connection, event, select
from sqlalchemy.orm import Session, SessionTransaction

from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from libs.uuid_utils import filter_uuid_strings
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigRevisionOperation,
    AgentIconType,
    AgentKind,
    AgentSource,
)
from models.agent_config_entities import AgentSoulConfig
from models.dataset import Dataset
from models.model import App, AppModelConfig, UploadFile
from models.tools import ToolFile
from repositories.agent.agent_app_queries import get_app_backing_agent
from repositories.agent.agent_drafts import find_agent_snapshot
from repositories.agent.agent_roster_queries import find_roster_package_draft, unique_roster_name
from repositories.agent.agent_runtime_app import create_backing_agent_for_app
from repositories.agent.agent_skill_bindings import (
    read_package_workspace_skills,
    restore_package_workspace_skill_bindings,
)
from repositories.agent.agent_version_queries import find_visible_agent_snapshot
from repositories.file.upload_file_repository import get_upload_files_in_session
from services.agent.dsl_entities import (
    AgentPackageMetadata,
    AgentPackageWorkspaceSkill,
    agent_package_metadata,
)
from services.agent.package_store import (
    AgentPackageExportSource,
    AgentPackageFiles,
    AgentPackageSourceMissingError,
    AgentPackageVersionMissingError,
    PackageFile,
    PackageImportedToolFile,
    PackageImportedUploadFile,
    PackageSoulFacts,
    PackageUploadFile,
    RosterAgentYamlSource,
    package_icon_ids,
)
from services.entities.dsl_entities import make_app_dsl
from services.entities.site_dsl import SiteDsl

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class AgentPackageConfiguration:
    """Selected Soul and its version context for workspace Skill exports.

    The snapshot ID may be absent for a shared draft without an active version.
    """

    soul: AgentSoulConfig
    snapshot_id: str | None
    include_draft: bool


def read_agent_package_configuration(
    session: Session, *, agent: Agent, version_id: UUID | None
) -> AgentPackageConfiguration:
    """Resolve an admitted Agent's visible version or shared draft and active fallback.

    With no explicit version, prefer the shared draft. Return detached configuration
    and its Skill selection context, raising when the selected snapshot is absent.
    The caller owns the read session; this operation never mutates any records.
    """
    if version_id is not None:
        snapshot = find_visible_agent_snapshot(
            session, tenant_id=agent.tenant_id, agent=agent, version_id=str(version_id)
        )
    else:
        draft = find_roster_package_draft(session, tenant_id=agent.tenant_id, agent_id=agent.id)
        if draft is not None:
            return AgentPackageConfiguration(
                soul=AgentSoulConfig.model_validate(draft.config_snapshot_dict),
                snapshot_id=agent.active_config_snapshot_id,
                include_draft=True,
            )
        snapshot = find_agent_snapshot(
            session=session, tenant_id=agent.tenant_id, agent_id=agent.id, version_id=agent.active_config_snapshot_id
        )
    if snapshot is None:
        raise AgentPackageVersionMissingError()
    return AgentPackageConfiguration(
        soul=AgentSoulConfig.model_validate(snapshot.config_snapshot_dict),
        snapshot_id=snapshot.id,
        include_draft=version_id is None,
    )


def read_agent_yaml_source(
    session: Session, *, app: App, agent: Agent, version_id: UUID | None
) -> RosterAgentYamlSource:
    """Read detached YAML input from an already admitted Agent and its owning App.

    Explicit version exports require a native Agent; the shared draft/active
    fallback retains the ordinary App YAML admission rules. Sources and versions
    fail before any file or plugin access, and no session or ORM row escapes.
    """
    # Explicit versions previously went through the native-only roster history lookup.
    # Keep that restriction without changing the ordinary App draft/fallback path;
    # external Roster assets are not app-backed export sources.
    if version_id is not None and agent.agent_kind != AgentKind.DIFY_AGENT:
        raise AgentPackageSourceMissingError()
    configuration = read_agent_package_configuration(session, agent=agent, version_id=version_id)
    workspace_skills = read_package_workspace_skills(
        session,
        tenant_id=agent.tenant_id,
        agent_id=agent.id,
        snapshot_id=configuration.snapshot_id,
        include_draft=configuration.include_draft,
    )
    site = app.site_with_session(session=session)
    return RosterAgentYamlSource(
        app_data=make_app_dsl(app),
        site=SiteDsl.from_site(site) if site is not None else None,
        metadata=agent_package_metadata(agent),
        soul=configuration.soul,
        workspace_skills=workspace_skills,
    )


def read_agent_app_yaml_source(session: Session, *, app: App, version_id: UUID | None) -> RosterAgentYamlSource | None:
    """Resolve the already admitted App's active roster Agent and YAML source.

    Preserve the ordinary App lookup predicates, including the caller's App
    visibility policy. Return None only when no active backing Agent exists.
    Version resolution failures propagate; the caller owns the transaction.
    """
    agent = get_app_backing_agent(session, tenant_id=app.tenant_id, app_id=app.id)
    if agent is None:
        return None
    return read_agent_yaml_source(session, app=app, agent=agent, version_id=version_id)


def read_package_upload_files(
    session: Session, *, tenant_id: str, file_ids: Sequence[str]
) -> dict[str, PackageUploadFile]:
    """Project requested tenant-owned uploads to detached metadata in the caller's session."""
    return {
        file_id: PackageUploadFile(storage_key=file.key, mime_type=file.mime_type, extension=file.extension)
        for file_id, file in get_upload_files_in_session(session, tenant_id=tenant_id, upload_file_ids=file_ids).items()
    }


def _read_package_tool_files(session: Session, *, tenant_id: str, file_ids: Sequence[str]) -> dict[str, PackageFile]:
    """Project requested tenant-owned tool files to detached metadata in the caller's session."""
    if not file_ids:
        return {}
    rows = session.scalars(select(ToolFile).where(ToolFile.tenant_id == tenant_id, ToolFile.id.in_(set(file_ids))))
    return {file.id: PackageFile(storage_key=file.file_key, mime_type=file.mimetype) for file in rows}


def read_agent_package_source(
    session: Session,
    *,
    agent: Agent,
    soul: AgentSoulConfig,
    snapshot_id: str | None,
    include_draft: bool = False,
    additional_icon_ids: Sequence[str] = (),
) -> AgentPackageExportSource:
    """Read the admitted Agent's live asset references and selected metadata in one session.

    The caller supplies its already scoped Agent and loaded configuration, and
    owns the transaction. Missing or foreign files stay absent in the result so
    the exporter applies its existing errors in resource order. No storage is read.
    """
    metadata = agent_package_metadata(agent)
    tool_file_ids = [item.file_id for item in soul.config_skills if not item.is_missing]
    tool_file_ids.extend(
        item.file_id for item in soul.config_files if not item.is_missing and item.file_kind == "tool_file"
    )
    upload_file_ids = [
        item.file_id for item in soul.config_files if not item.is_missing and item.file_kind == "upload_file"
    ]
    upload_file_ids.extend(package_icon_ids([metadata.model_dump()]))
    upload_file_ids.extend(additional_icon_ids)
    files = AgentPackageFiles(
        tool_files=_read_package_tool_files(session, tenant_id=agent.tenant_id, file_ids=tool_file_ids),
        upload_files=read_package_upload_files(session, tenant_id=agent.tenant_id, file_ids=upload_file_ids),
    )
    return AgentPackageExportSource(
        tenant_id=agent.tenant_id,
        agent_id=agent.id,
        snapshot_id=snapshot_id,
        include_draft=include_draft,
        metadata=metadata,
        soul=soul,
        files=files,
    )


class SQLAlchemyAgentPackageResourceRepository:
    """Own metadata batch transactions for already stored package members."""

    def __init__(self, session_factory: Callable[[], Session], *, storage_type: StorageType) -> None:
        """Keep the session factory and destination storage configuration without opening a session."""
        self._session_factory = session_factory
        self._storage_type = storage_type

    def persist_resources(
        self,
        *,
        tenant_id: str,
        account_id: str,
        files: Sequence[PackageImportedToolFile | PackageImportedUploadFile],
    ) -> None:
        """Register all supplied file IDs under the destination tenant/account in a single transaction.

        All payloads must already be saved. Failure rolls back metadata only, preserving
        the existing lifecycle for unreferenced storage objects. No session escapes.
        """
        with self._session_factory() as session, session.begin():
            session.add_all(
                _resource_row(file, tenant_id=tenant_id, account_id=account_id, storage_type=self._storage_type)
                for file in files
            )


class SessionAgentPackageResourceRecords:
    """Register stored package files in the caller's transaction, so they commit with what references them.

    Invariant: a blob whose record this adds outlives its transaction only if that transaction commits as part of
    the outermost commit. A rolled-back savepoint deletes the blobs added inside it; a rolled-back or closed outermost
    transaction deletes every blob still pending. When the commit was sent and its answer never came, the records may
    exist, so the blobs are kept and their keys logged.
    """

    def __init__(self, session: Session, *, storage_type: StorageType, delete_blob: Callable[[str], None]) -> None:
        """Keep the caller's Session; nothing is added until files are registered."""
        self._session = session
        self._storage_type = storage_type
        self._delete_blob = delete_blob

    def persist_resources(
        self,
        *,
        tenant_id: str,
        account_id: str,
        files: Sequence[PackageImportedToolFile | PackageImportedUploadFile],
    ) -> None:
        """Add a record for each already saved file to the caller's Session without flushing or committing.

        Postconditions: the records are pending in the Session's innermost transaction; each blob is kept when the
        outermost transaction commits or may have, and deleted when the transaction holding its record ends any
        other way or when this raises.
        """
        try:
            self._session.add_all(
                _resource_row(file, tenant_id=tenant_id, account_id=account_id, storage_type=self._storage_type)
                for file in files
            )
            # add_all begins a transaction, so there is always one to own the blobs.
            transaction = self._session.get_nested_transaction() or self._session.get_transaction()
            if transaction is None:
                raise RuntimeError("Package file records were added outside a transaction")
            pending = _pending_blobs(self._session)
        except Exception:
            _delete_blobs({file.storage_key: self._delete_blob for file in files})
            raise
        pending.blobs.extend(_PendingBlob(file.storage_key, self._delete_blob, transaction) for file in files)


_PENDING_BLOBS: Final = "agent_package_pending_blobs"


@dataclass(frozen=True)
class _PendingBlob:
    key: str
    delete: Callable[[str], None]
    transaction: SessionTransaction

    def within(self, ended: SessionTransaction) -> bool:
        """Whether this blob's record was added in ``ended`` or in a savepoint inside it."""
        transaction: SessionTransaction | None = self.transaction
        while transaction is not None and transaction is not ended:
            transaction = transaction.parent
        return transaction is not None


@dataclass
class _PendingBlobs:
    """The blobs one outermost transaction still owes a decision."""

    blobs: list[_PendingBlob] = field(default_factory=list)
    commit_sent: bool = False

    def note_commit(self, _connection: Connection) -> None:
        self.commit_sent = True


def _pending_blobs(session: Session) -> _PendingBlobs:
    """The blobs of the Session's running transaction. The first call in a transaction starts watching how it ends."""
    pending = session.info.get(_PENDING_BLOBS)
    if isinstance(pending, _PendingBlobs):
        return pending
    pending = session.info[_PENDING_BLOBS] = _PendingBlobs()
    event.listen(session.connection(), "commit", pending.note_commit)
    if not event.contains(session, "after_commit", _keep_committed_blobs):
        # First in line: another after_commit listener that raises must not leave committed blobs pending.
        event.listen(session, "after_commit", _keep_committed_blobs, insert=True)
        event.listen(session, "after_soft_rollback", _delete_rolled_back_blobs)
        event.listen(session, "after_transaction_end", _settle_pending_blobs)
    return pending


def _keep_committed_blobs(session: Session) -> None:
    """Forget the pending blobs once the outermost transaction commits their records."""
    # A released savepoint also emits after_commit; only the outermost commit makes the records durable.
    if not session.in_nested_transaction():
        session.info.pop(_PENDING_BLOBS, None)


def _delete_rolled_back_blobs(session: Session, rolled_back: SessionTransaction) -> None:
    """Delete the blobs whose records a savepoint discarded; blobs of outer transactions stay pending."""
    pending = session.info.get(_PENDING_BLOBS)
    if rolled_back.parent is None or not isinstance(pending, _PendingBlobs):
        return
    _delete_blobs({blob.key: blob.delete for blob in pending.blobs if blob.within(rolled_back)})
    pending.blobs = [blob for blob in pending.blobs if not blob.within(rolled_back)]


def _settle_pending_blobs(session: Session, transaction: SessionTransaction) -> None:
    """Decide on the blobs still pending when the outermost transaction ends without a confirmed commit.

    A Session closed without a commit or rollback ends here too.
    """
    if transaction.parent is not None:
        return
    pending = session.info.pop(_PENDING_BLOBS, None)
    if not isinstance(pending, _PendingBlobs):
        return
    if pending.commit_sent:
        keys = [blob.key for blob in pending.blobs]
        logger.error("A commit ended without an answer; its package files are kept, keys=%s", keys)
        return
    _delete_blobs({blob.key: blob.delete for blob in pending.blobs})


def _delete_blobs(blobs: Mapping[str, Callable[[str], None]]) -> None:
    """Delete each blob by its key. A storage failure is logged: an unreferenced blob is safe to leave for the
    orphan-storage maintenance command."""
    for key, delete in blobs.items():
        try:
            delete(key)
        except Exception:
            logger.exception("An uncommitted package file left an orphaned blob, key=%s", key)


def _resource_row(
    file: PackageImportedToolFile | PackageImportedUploadFile,
    *,
    tenant_id: str,
    account_id: str,
    storage_type: StorageType,
) -> ToolFile | UploadFile:
    """The destination record of one stored package file, keeping the file's id."""
    row: ToolFile | UploadFile
    if isinstance(file, PackageImportedToolFile):
        row = ToolFile(
            user_id=account_id,
            tenant_id=tenant_id,
            conversation_id=None,
            file_key=file.storage_key,
            mimetype=file.mime_type,
            name=file.name,
            size=file.size,
            original_url=None,
        )
    else:
        row = UploadFile(
            tenant_id=tenant_id,
            storage_type=storage_type,
            key=file.storage_key,
            name=file.name,
            size=file.size,
            extension=file.extension,
            mime_type=file.mime_type,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=account_id,
            created_at=file.created_at,
            used=False,
            hash=file.content_hash,
        )
    row.id = file.id
    return row


def load_package_soul_facts(session: Session, *, tenant_id: str, soul: AgentSoulConfig) -> PackageSoulFacts:
    """Identify existing tenant-owned Soul references without loading ORM entities.

    The caller owns the session, and has already materialized package resources
    when importing an archive. Invalid UUIDs and foreign or missing resources
    stay absent from the detached result. The caller decides how to localize
    these references.
    """
    dataset_ids = set(
        filter_uuid_strings(
            dataset.id for knowledge_set in soul.knowledge.sets for dataset in knowledge_set.datasets if dataset.id
        )
    )
    tool_ids = {
        str(UUID(file_id))
        for file_id in filter_uuid_strings(
            item.file_id
            for item in (*soul.config_skills, *soul.config_files)
            if not item.is_missing and item.file_kind == "tool_file"
        )
    }
    upload_ids = {
        str(UUID(file_id))
        for file_id in filter_uuid_strings(
            item.file_id for item in soul.config_files if not item.is_missing and item.file_kind == "upload_file"
        )
    }
    return PackageSoulFacts(
        dataset_ids=(
            frozenset(
                session.scalars(select(Dataset.id).where(Dataset.tenant_id == tenant_id, Dataset.id.in_(dataset_ids)))
            )
            if dataset_ids
            else frozenset()
        ),
        tool_file_ids=(
            frozenset(
                session.scalars(select(ToolFile.id).where(ToolFile.tenant_id == tenant_id, ToolFile.id.in_(tool_ids)))
            )
            if tool_ids
            else frozenset()
        ),
        upload_file_ids=(
            frozenset(
                session.scalars(
                    select(UploadFile.id).where(UploadFile.tenant_id == tenant_id, UploadFile.id.in_(upload_ids))
                )
            )
            if upload_ids
            else frozenset()
        ),
    )


class SQLAlchemyAgentAppYamlImportStore:
    """Participate in the caller's App DSL transaction to stage an imported YAML Agent App."""

    def __init__(self, *, session: Session, app: App, account_id: str) -> None:
        """Bind YAML Agent App import persistence to the caller's ``session``, ``app``, and ``account_id``.

        Preconditions: ``session`` is an open caller-owned transaction and ``app`` is attached to it.
        Postconditions: performs no database I/O during construction.
        """
        self._session = session
        self._app = app
        self._account_id = account_id

    def load_package_soul_facts(self, *, tenant_id: str, soul: AgentSoulConfig) -> PackageSoulFacts:
        """Read existing tenant-owned Soul references inside ``self._session``.

        Preconditions: ``tenant_id`` identifies the destination workspace.
        Postconditions: returns detached ``PackageSoulFacts`` without mutating rows.
        """
        return load_package_soul_facts(self._session, tenant_id=tenant_id, soul=soul)

    def stage_imported_agent_app(
        self,
        *,
        metadata: AgentPackageMetadata,
        soul: AgentSoulConfig,
        workspace_skills: Sequence[AgentPackageWorkspaceSkill],
    ) -> tuple[str, str, tuple[str, ...]]:
        """Stage the backing Agent, initial unpublished draft, and workspace skill bindings.

        Preconditions: ``soul`` has already been localized against destination workspace facts.
        Postconditions: flushes ``AppModelConfig`` (when missing), backing ``Agent``, initial
        ``AgentConfigSnapshot``, unpublished ``AgentConfigDraft``, and resolved workspace skill
        bindings inside ``self._session`` without committing; populates missing fallback fields
        on ``self._app`` and returns ``(agent_id, snapshot_id, missing_workspace_skill_names)``.
        """
        if self._app.app_model_config_with_session(session=self._session) is None:
            model_config = AppModelConfig(
                app_id=self._app.id,
                created_by=self._account_id,
                updated_by=self._account_id,
            )
            self._session.add(model_config)
            self._session.flush()
            self._app.app_model_config_id = model_config.id

        icon_type = AgentIconType(self._app.icon_type) if self._app.icon_type else None
        agent = create_backing_agent_for_app(
            self._session,
            tenant_id=self._app.tenant_id,
            account_id=self._account_id,
            app_id=self._app.id,
            name=unique_roster_name(
                self._session,
                tenant_id=self._app.tenant_id,
                requested=self._app.name or metadata.name,
            ),
            description=self._app.description or metadata.description,
            role=metadata.role,
            icon_type=icon_type,
            icon=self._app.icon,
            icon_background=self._app.icon_background,
            source=AgentSource.IMPORTED,
            initial_soul=soul,
            revision_operation=AgentConfigRevisionOperation.IMPORT_PACKAGE,
        )
        snapshot = (
            find_agent_snapshot(
                session=self._session,
                tenant_id=self._app.tenant_id,
                agent_id=agent.id,
                version_id=agent.active_config_snapshot_id,
            )
            if agent.active_config_snapshot_id
            else None
        )
        if snapshot is None:
            raise ValueError("Agent package source snapshot is unavailable.")
        missing_skills = restore_package_workspace_skill_bindings(
            self._session,
            tenant_id=self._app.tenant_id,
            agent_id=agent.id,
            snapshot_id=snapshot.id,
            workspace_skills=workspace_skills,
            account_id=self._account_id,
        )
        self._session.add(
            AgentConfigDraft(
                tenant_id=self._app.tenant_id,
                agent_id=agent.id,
                draft_type=AgentConfigDraftType.DRAFT,
                account_id=None,
                draft_owner_key="",
                base_snapshot_id=snapshot.id,
                home_snapshot_id=snapshot.home_snapshot_id,
                config_snapshot=soul,
                created_by=self._account_id,
                updated_by=self._account_id,
            )
        )
        agent.active_config_is_published = False
        self._app.name = self._app.name or metadata.name
        if not self._app.description:
            self._app.description = metadata.description
        self._session.flush()
        return agent.id, snapshot.id, missing_skills
