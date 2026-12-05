"""Read Agent package resource metadata within the caller's export transaction."""

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from models.agent import Agent
from models.agent_config_entities import AgentSoulConfig
from models.tools import ToolFile
from repositories.file.upload_file_repository import get_upload_files_in_session
from services.agent.dsl_entities import agent_package_metadata
from services.agent.package_export_store import (
    AgentPackageExportSource,
    AgentPackageFiles,
    PackageFile,
    PackageUploadFile,
    package_icon_ids,
)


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
