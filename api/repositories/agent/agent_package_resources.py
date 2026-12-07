"""Read Agent package configuration and register resource metadata without storage I/O."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from libs.uuid_utils import filter_uuid_strings
from models.agent import Agent, AgentKind
from models.agent_config_entities import AgentSoulConfig
from models.dataset import Dataset
from models.model import App, UploadFile
from models.tools import ToolFile
from repositories.agent.agent_app_queries import get_app_backing_agent
from repositories.agent.agent_drafts import find_agent_snapshot
from repositories.agent.agent_roster_queries import find_roster_package_draft
from repositories.agent.agent_skill_bindings import read_package_workspace_skills
from repositories.agent.agent_version_queries import find_visible_agent_snapshot
from repositories.file.upload_file_repository import get_upload_files_in_session
from services.agent.dsl_entities import agent_package_metadata
from services.agent.package_export_store import (
    AgentPackageExportSource,
    AgentPackageFiles,
    AgentPackageSourceMissingError,
    AgentPackageVersionMissingError,
    PackageFile,
    PackageUploadFile,
    RosterAgentYamlSource,
    package_icon_ids,
)
from services.agent.package_resource_store import PackageImportedToolFile, PackageImportedUploadFile
from services.agent.package_soul import PackageSoulFacts
from services.entities.dsl_entities import make_app_dsl
from services.entities.site_dsl import SiteDsl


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
        soul=AgentSoulConfig.model_validate(snapshot.config_snapshot_dict), snapshot_id=snapshot.id, include_draft=False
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
            for file in files:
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
                        storage_type=self._storage_type,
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
                session.add(row)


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
