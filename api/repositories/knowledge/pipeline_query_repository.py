"""SQLAlchemy query helpers for RAG pipeline-owned projections."""

from sqlalchemy import Select, select
from sqlalchemy.orm import Session, scoped_session, sessionmaker

from machinery.context import RequestContext
from models.account import Account
from models.dataset import Dataset, Pipeline, PipelineCustomizedTemplate, PipelineRecommendedPlugin
from models.workflow import Workflow
from services.errors.rag_pipeline import PipelineNotFoundError
from services.knowledge.dataset_access import DatasetAccessDeniedError
from services.rag_pipeline.entity.workflow import PipelineScope


def get_pipeline_template_creator_name(template: PipelineCustomizedTemplate, session: Session) -> str:
    account = session.scalar(select(Account).where(Account.id == template.created_by))
    if account:
        return account.name
    return ""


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
