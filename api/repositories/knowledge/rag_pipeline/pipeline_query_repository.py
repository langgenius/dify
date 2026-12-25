"""SQLAlchemy query helpers for RAG pipeline-owned projections."""

from pydantic import BaseModel
from sqlalchemy import Select, select
from sqlalchemy.orm import Session, scoped_session, sessionmaker

from machinery.context import RequestContext
from models.account import Account
from models.dataset import Dataset, Pipeline, PipelineRecommendedPlugin
from models.workflow import Workflow
from repositories.knowledge.datasets.dataset_read_repository import get_dataset_for_tenant
from repositories.knowledge.documents.document_query_repository import _get_document, latest_document_execution_log
from services.errors.rag_pipeline import (
    PipelineNotFoundError,
    RagPipelineResourceNotFoundError,
)
from services.knowledge.dataset_access import DatasetAccessDeniedError
from services.knowledge.entities.resource_scope import DocumentRef
from services.rag_pipeline.entity.workflow import PipelineRetryInputs, PipelineScope


def get_pipeline_dataset(
    pipeline: Pipeline, session: Session | scoped_session, *, dataset_id: str | None = None
) -> Dataset | None:
    """Read only the named dataset when executing a job whose dataset identity is already known."""
    query = pipeline_dataset_query(pipeline.tenant_id, pipeline.id)
    return session.scalar(query.where(Dataset.id == dataset_id) if dataset_id is not None else query)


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


def require_pipeline_dataset(session: Session, scope: PipelineScope) -> tuple[Dataset, Pipeline]:
    """Load the exact dataset and its bound pipeline together for execution or export."""
    bound = session.execute(
        pipeline_dataset_query(scope.dataset.tenant_id, scope.pipeline_id)
        .where(Dataset.id == scope.dataset_id)
        .join(Pipeline, (Pipeline.id == Dataset.pipeline_id) & (Pipeline.tenant_id == Dataset.tenant_id))
        .add_columns(Pipeline)
    ).one_or_none()
    if bound is None:
        raise PipelineNotFoundError()
    return bound[0], bound[1]


class _RetryDatasource(BaseModel, extra="allow"):
    """Keep plugin fields verbatim and validate the routing values consumed by the generator."""

    credential_id: str | None = None
    type: str | None = None
    name: str | None = None
    title: str | None = None
    source_url: str | None = None
    page: dict[str, object] | None = None


def read_pipeline_retry(
    ref: DocumentRef, account_id: str, *, sessions: sessionmaker[Session]
) -> tuple[Dataset, Pipeline, Workflow, Account, PipelineRetryInputs]:
    """Materialize a retry only when the saved run still belongs to the document's published pipeline."""
    with sessions() as session:
        tenant_id = ref.dataset.tenant_id
        dataset = get_dataset_for_tenant(session, tenant_id=tenant_id, dataset_id=ref.dataset.dataset_id)
        if dataset is None or _get_document(session, ref) is None:
            raise RagPipelineResourceNotFoundError("Document not found")
        log = latest_document_execution_log(session, ref.document_id)
        if not log or log.pipeline_id != dataset.pipeline_id:
            raise RagPipelineResourceNotFoundError("Document pipeline execution log not found")
        pipeline = session.get(Pipeline, log.pipeline_id)
        if not pipeline or pipeline.tenant_id != tenant_id:
            raise PipelineNotFoundError("Pipeline not found")
        workflow = get_pipeline_workflow(pipeline, session, published=True)
        if not workflow:
            raise RagPipelineResourceNotFoundError("Workflow not found")
        user = session.get(Account, account_id)
        if not user:
            raise DatasetAccessDeniedError()
        user.set_tenant_id_with_session(tenant_id, session=session)
        if user.current_tenant_id != tenant_id:
            raise DatasetAccessDeniedError()
        source = _RetryDatasource.model_validate_json(log.datasource_info)
        return (
            dataset,
            pipeline,
            workflow,
            user,
            {
                "inputs": log.input_data,
                "start_node_id": log.datasource_node_id,
                "datasource_type": log.datasource_type,
                "datasource_info_list": [source.model_dump(exclude_unset=True)],
                "original_document_id": ref.document_id,
            },
        )


def read_pipeline_export(
    scope: PipelineScope, *, published: bool, sessions: sessionmaker[Session]
) -> tuple[Dataset, Workflow, str]:
    """Load the exact admitted binding and detach its inputs before contacting plugin providers."""
    with sessions() as session:
        dataset, pipeline = require_pipeline_dataset(session, scope)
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
