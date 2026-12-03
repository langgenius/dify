"""SQLAlchemy query helpers for RAG pipeline-owned projections."""

from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, scoped_session, sessionmaker

from machinery.context import RequestContext
from models.account import Account, Tenant
from models.dataset import Dataset, Pipeline, PipelineCustomizedTemplate, PipelineRecommendedPlugin
from models.workflow import Workflow
from repositories.file.upload_file_repository import lock_and_validate_owned_upload_files_in_session
from services.entities.knowledge_entities.rag_pipeline_entities import PublishedTemplateContent
from services.errors.rag_pipeline import (
    PipelineNotFoundError,
    PipelineTemplateNameConflictError,
    RagPipelineResourceNotFoundError,
)
from services.file_reference_parser import trusted_upload_file_ids
from services.knowledge.dataset_access import DatasetAccessDeniedError
from services.knowledge.datasets.contracts import DatasetConcurrentUpdateError
from services.rag_pipeline.entity.workflow import PipelineScope


def read_customized_template(session: Session, tenant_id: str, template_id: str) -> dict[str, Any] | None:
    template = PipelineCustomizedTemplate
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
            .where(template.tenant_id == tenant_id, template.id == template_id)
        )
        .mappings()
        .one_or_none()
    )
    return dict(row) if row is not None else None


def get_pipeline_dataset(pipeline: Pipeline, session: Session | scoped_session) -> Dataset | None:
    return session.scalar(pipeline_dataset_query(pipeline.tenant_id, pipeline.id))


def pipeline_dataset_query(workspace_id: str, pipeline_id: str) -> Select[tuple[Dataset]]:
    return select(Dataset).where(Dataset.pipeline_id == pipeline_id, Dataset.tenant_id == workspace_id)


def lock_pipeline_for_write(
    session: Session, tenant_id: str, pipeline_id: str, dataset_id: str | None = None
) -> Pipeline:
    """Serialize binding, pipeline and draft writes in the same order, including both DSL import phases."""
    dataset = pipeline_dataset_query(tenant_id, pipeline_id).with_only_columns(Dataset.id)
    if dataset_id is not None:
        dataset = dataset.where(Dataset.id == dataset_id)
    bound = session.scalars(dataset.order_by(Dataset.id).with_for_update()).all()
    if dataset_id is not None and not bound:
        raise PipelineNotFoundError()
    pipeline = session.scalar(
        select(Pipeline)
        .where(Pipeline.id == pipeline_id, Pipeline.tenant_id == tenant_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if pipeline is None:
        raise PipelineNotFoundError()
    return pipeline


def require_pipeline_actor(session: Session, context: RequestContext) -> Account:
    """Resolve a runtime account only while its admitted workspace membership still exists."""
    account = session.get(Account, context.account_id)
    if account is not None:
        account.set_tenant_id_with_session(context.active_workspace_id, session=session)
        if account.current_tenant_id == context.active_workspace_id:
            return account
    raise DatasetAccessDeniedError()


def require_pipeline(session: Session, scope: PipelineScope, *, lock: bool = False) -> Pipeline:
    """Require the admitted dataset binding in the same query used to load the pipeline."""
    if lock:
        return lock_pipeline_for_write(session, scope.dataset.tenant_id, scope.pipeline_id, scope.dataset_id)
    dataset = pipeline_dataset_query(scope.dataset.tenant_id, scope.pipeline_id).where(Dataset.id == scope.dataset_id)
    pipeline = session.scalar(
        select(Pipeline).where(
            Pipeline.tenant_id == scope.dataset.tenant_id, Pipeline.id == scope.pipeline_id, dataset.exists()
        )
    )
    if pipeline is None:
        raise PipelineNotFoundError()
    return pipeline


def queued_pipeline_version(
    session: Session, tenant_id: str, pipeline_id: str, workflow_id: str
) -> tuple[Pipeline, Workflow]:
    """Validate a queued version against its original owner even if a new version was published meanwhile."""
    row = session.execute(
        select(Pipeline, Workflow)
        .join(Workflow, (Workflow.app_id == Pipeline.id) & (Workflow.tenant_id == Pipeline.tenant_id))
        .where(
            Pipeline.tenant_id == tenant_id,
            Pipeline.id == pipeline_id,
            Workflow.id == workflow_id,
            Workflow.version != Workflow.VERSION_DRAFT,
        )
    ).one_or_none()
    if row is None:
        raise PipelineNotFoundError()
    return row[0], row[1]


def read_pipeline_export(
    scope: PipelineScope, *, published: bool, sessions: sessionmaker[Session]
) -> tuple[Dataset, Workflow, str]:
    """Load the exact admitted binding and detach its inputs before contacting plugin providers."""
    with sessions() as session:
        bound = session.execute(
            pipeline_dataset_query(scope.dataset.tenant_id, scope.pipeline_id)
            .where(Dataset.id == scope.dataset_id)
            .join(Pipeline, (Pipeline.id == Dataset.pipeline_id) & (Pipeline.tenant_id == Dataset.tenant_id))
            .add_columns(Pipeline)
        ).one_or_none()
        if bound is None:
            raise PipelineNotFoundError()
        dataset, pipeline = bound
        workflow = get_pipeline_workflow(pipeline, session, published=published)
        if workflow is None:
            raise RagPipelineResourceNotFoundError(
                "Published workflow not found" if published else "Draft workflow not found"
            )
        return dataset, workflow, (dataset.description or "") if published else pipeline.description


def get_pipeline_workflow(
    pipeline: Pipeline, session: Session, *, published: bool, for_update: bool = False
) -> Workflow | None:
    """Resolve a draft or the active published version within the pipeline's workspace."""
    query = select(Workflow).where(Workflow.tenant_id == pipeline.tenant_id, Workflow.app_id == pipeline.id)
    if published:
        if not pipeline.is_published or not pipeline.workflow_id:
            return None
        query = query.where(Workflow.id == pipeline.workflow_id, Workflow.version != Workflow.VERSION_DRAFT)
    else:
        query = query.where(Workflow.version == Workflow.VERSION_DRAFT)
    return session.scalar(query.with_for_update() if for_update else query)


def recommended_plugin_ids(category: str, *, sessions: sessionmaker[Session]) -> list[str]:
    """Read active recommendations in display order, releasing the session before marketplace access."""
    with sessions() as session:
        query = select(PipelineRecommendedPlugin.plugin_id).where(PipelineRecommendedPlugin.active.is_(True))
        if category and category != "all":
            query = query.where(PipelineRecommendedPlugin.type == category)
        return list(session.scalars(query.order_by(PipelineRecommendedPlugin.position, PipelineRecommendedPlugin.id)))


def require_available_template_name(
    session: Session, workspace_id: str, name: str, *, excluding: str | None = None
) -> None:
    """Serialize publication and rename in the workspace until their caller commits."""
    if session.scalar(select(Tenant.id).where(Tenant.id == workspace_id).with_for_update()) is None:
        raise RagPipelineResourceNotFoundError("Workspace not found")
    query = select(PipelineCustomizedTemplate.id).where(
        PipelineCustomizedTemplate.tenant_id == workspace_id, PipelineCustomizedTemplate.name == name
    )
    if excluding is not None:
        query = query.where(PipelineCustomizedTemplate.id != excluding)
    if session.scalar(query.limit(1).with_for_update()):
        raise PipelineTemplateNameConflictError("Template name already exists")


def store_pipeline_template(
    scope: PipelineScope,
    source: PublishedTemplateContent,
    *,
    name: str,
    description: str,
    icon: dict,
    sessions: sessionmaker[Session],
) -> None:
    workspace_id = scope.context.active_workspace_id
    with sessions.begin() as session:
        pipeline = require_pipeline(session, scope, lock=True)
        if not pipeline.is_published or pipeline.workflow_id != source.version_id:
            raise DatasetConcurrentUpdateError()
        require_available_template_name(session, workspace_id, name)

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
