"""Persist built-in and workspace pipeline templates in short-lived sessions."""

from typing import Any

import yaml
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from models.account import Account, Tenant
from models.dataset import PipelineBuiltInTemplate, PipelineCustomizedTemplate
from repositories.file.upload_file_repository import lock_and_validate_owned_upload_files_in_session
from repositories.knowledge.rag_pipeline.pipeline_query_repository import require_pipeline
from services.entities.knowledge_entities.rag_pipeline_entities import IconInfo, PublishedTemplateContent
from services.errors.rag_pipeline import PipelineTemplateNameConflictError, RagPipelineResourceNotFoundError
from services.file_reference_parser import added_trusted_upload_file_ids, trusted_upload_file_ids
from services.knowledge.datasets.contracts import DatasetConcurrentUpdateError
from services.rag_pipeline.entity.workflow import PipelineScope


def _lock_template_workspace(session: Session, workspace_id: str) -> None:
    """Serialize template publication and rename in this workspace until commit."""
    if session.scalar(select(Tenant.id).where(Tenant.id == workspace_id).with_for_update()) is None:
        raise RagPipelineResourceNotFoundError("Workspace not found")


def _require_available_template_name(
    session: Session, workspace_id: str, name: str, *, excluding: str | None = None
) -> None:
    query = select(PipelineCustomizedTemplate.id).where(
        PipelineCustomizedTemplate.tenant_id == workspace_id, PipelineCustomizedTemplate.name == name
    )
    if excluding is not None:
        query = query.where(PipelineCustomizedTemplate.id != excluding)
    if session.scalar(query.limit(1).with_for_update()):
        raise PipelineTemplateNameConflictError("Template name already exists")


class BuiltInTemplateRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def get_pipeline_templates(self, language: str, workspace_id: str) -> dict[str, Any]:
        """Project public catalog metadata without loading the template DSL."""
        del workspace_id
        template = PipelineBuiltInTemplate
        with self._sessions() as session:
            rows = session.execute(
                select(
                    template.id,
                    template.name,
                    template.description,
                    template.icon,
                    template.copyright,
                    template.privacy_policy,
                    template.position,
                    template.chunk_structure,
                ).where(template.language == language)
            ).mappings()
            return {"pipeline_templates": [dict(row) for row in rows]}

    def get_pipeline_template_detail(self, template_id: str, workspace_id: str) -> dict[str, Any] | None:
        """Read one public template and release its session before parsing the DSL."""
        del workspace_id
        template = PipelineBuiltInTemplate
        with self._sessions() as session:
            row = session.execute(
                select(
                    template.id,
                    template.name,
                    template.icon.label("icon_info"),
                    template.description,
                    template.chunk_structure,
                    template.yaml_content.label("export_data"),
                ).where(template.id == template_id)
            ).one_or_none()
        if row is None:
            return None
        return {**row._asdict(), "graph": yaml.safe_load(row.export_data).get("workflow", {}).get("graph", {})}


class WorkspaceTemplateRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def get_pipeline_templates(self, language: str, workspace_id: str) -> dict[str, Any]:
        """List display metadata in the workspace's configured order for the requested language."""
        template = PipelineCustomizedTemplate
        with self._sessions() as session:
            rows = session.execute(
                select(
                    template.id,
                    template.name,
                    template.description,
                    template.icon,
                    template.position,
                    template.chunk_structure,
                )
                .where(template.tenant_id == workspace_id, template.language == language)
                .order_by(template.position.asc(), template.created_at.desc())
            ).mappings()
            return {"pipeline_templates": [dict(row) for row in rows]}

    def get_pipeline_template_detail(self, template_id: str, workspace_id: str) -> dict[str, Any] | None:
        """Read the owned template with its optional creator in a single query."""
        template = PipelineCustomizedTemplate
        with self._sessions() as session:
            row = (
                session.execute(
                    select(
                        template.id,
                        template.name,
                        template.icon.label("icon_info"),
                        template.description,
                        template.chunk_structure,
                        template.yaml_content,
                        func.coalesce(Account.name, "").label("created_by"),
                    )
                    .outerjoin(Account, Account.id == template.created_by)
                    .where(template.tenant_id == workspace_id, template.id == template_id)
                )
                .mappings()
                .one_or_none()
            )
            return dict(row) if row is not None else None

    def update(
        self, workspace_id: str, template_id: str, *, actor_id: str, name: str, description: str, icon: IconInfo
    ) -> None:
        """Serialize names with publication and validate newly attached icons before committing the owned row."""
        with self._sessions.begin() as session:
            _lock_template_workspace(session, workspace_id)
            row = session.scalar(
                select(PipelineCustomizedTemplate)
                .where(
                    PipelineCustomizedTemplate.id == template_id, PipelineCustomizedTemplate.tenant_id == workspace_id
                )
                .with_for_update()
            )
            if row is None:
                raise RagPipelineResourceNotFoundError("Customized pipeline template not found.")
            _require_available_template_name(session, workspace_id, name, excluding=template_id)
            icon_info = icon.model_dump()
            lock_and_validate_owned_upload_files_in_session(
                session,
                tenant_id=workspace_id,
                upload_file_ids=tuple(sorted(added_trusted_upload_file_ids(previous=row.icon, current=icon_info))),
            )
            row.name = name
            row.description = description
            row.icon = icon_info
            row.updated_by = actor_id

    def delete(self, workspace_id: str, template_id: str) -> None:
        """Delete the owned row atomically and report a missing or foreign template identically."""
        with self._sessions.begin() as session:
            result = session.connection().execute(
                delete(PipelineCustomizedTemplate).where(
                    PipelineCustomizedTemplate.id == template_id, PipelineCustomizedTemplate.tenant_id == workspace_id
                )
            )
            if result.rowcount == 0:
                raise RagPipelineResourceNotFoundError("Customized pipeline template not found.")

    def publish(
        self, scope: PipelineScope, source: PublishedTemplateContent, *, name: str, description: str, icon: dict
    ) -> None:
        """Insert the shared snapshot only while its published version and workspace name are still valid."""
        workspace_id = scope.context.active_workspace_id
        with self._sessions.begin() as session:
            # Dataset API key writes acquire the same tenant and dataset rows in this order.
            _lock_template_workspace(session, workspace_id)
            pipeline = require_pipeline(session, scope, lock=True)
            if not pipeline.is_published or pipeline.workflow_id != source.version_id:
                raise DatasetConcurrentUpdateError()
            _require_available_template_name(session, workspace_id, name)

            max_position = session.scalar(
                select(func.max(PipelineCustomizedTemplate.position)).where(
                    PipelineCustomizedTemplate.tenant_id == workspace_id
                )
            )

            lock_and_validate_owned_upload_files_in_session(
                session,
                tenant_id=workspace_id,
                upload_file_ids=tuple(sorted(trusted_upload_file_ids(icon))),
            )
            pipeline_customized_template = PipelineCustomizedTemplate(
                name=name,
                description=description,
                icon=icon,
                tenant_id=workspace_id,
                yaml_content=source.yaml_content,
                install_count=0,
                position=max_position + 1 if max_position else 1,
                chunk_structure=source.chunk_structure,
                language="en-US",
                created_by=scope.context.account_id,
            )
            session.add(pipeline_customized_template)
