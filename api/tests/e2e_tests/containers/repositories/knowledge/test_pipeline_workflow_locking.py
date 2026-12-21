"""Exercise the editor and DSL import lock order against database row locks."""

from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from uuid import uuid4

from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from domain.rag_pipeline.dsl import PipelineDsl
from enums.account import TenantAccountRole
from machinery.context import RequestContext
from models.account import Account, Tenant, TenantAccountJoin
from models.dataset import Dataset, Pipeline
from models.workflow import Workflow, WorkflowType
from repositories.knowledge.api_keys.dataset_api_key_repository import DatasetApiKeyRepository
from repositories.knowledge.rag_pipeline.pipeline_query_repository import lock_pipeline_for_write
from repositories.knowledge.rag_pipeline.pipeline_template_repository import WorkspaceTemplateRepository
from repositories.knowledge.rag_pipeline.rag_pipeline_repository import SQLAlchemyPipelineDslRepository
from services.entities.knowledge_entities.rag_pipeline_entities import PublishedTemplateContent
from services.knowledge.datasets.contracts import RagPipelineDatasetSettings
from services.rag_pipeline.dsl.contracts import PipelineImportWrite
from services.rag_pipeline.entity.workflow import PipelineScope
from tests.helpers.db_containers import set_statement_timeout


def test_import_waits_for_dataset_before_mutating_pipeline_or_draft(db_session_with_containers: Session) -> None:
    engine = db_session_with_containers.get_bind().engine
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    with sessions.begin() as seed:
        tenant = Tenant(name="Workflow lock test")
        account = Account(name="Editor", email=f"{uuid4()}@example.com")
        seed.add_all([tenant, account])
        seed.flush()
        seed.add(TenantAccountJoin(tenant_id=tenant.id, account_id=account.id, role=TenantAccountRole.OWNER))
        pipeline = Pipeline(tenant_id=tenant.id, name="Pipeline", created_by=account.id)
        dataset = Dataset(tenant_id=tenant.id, name="Dataset", created_by=account.id, pipeline_id=pipeline.id)
        draft = Workflow(
            tenant_id=tenant.id,
            app_id=pipeline.id,
            type=WorkflowType.RAG_PIPELINE,
            graph="{}",
            _features="{}",
            version=Workflow.VERSION_DRAFT,
            created_by=account.id,
        )
        seed.add_all([dataset, pipeline, draft])
    first_lock: Queue[str] = Queue()

    def import_draft() -> None:
        with engine.begin() as connection:
            set_statement_timeout(connection, seconds=10)

            def record_lock(
                _conn: object, _cursor: object, statement: str, _params: object, _ctx: object, _many: bool
            ) -> None:
                if "FOR UPDATE" in statement:
                    first_lock.put(statement)

            event.listen(connection, "before_cursor_execute", record_lock)
            doc = PipelineDsl.parse({"workflow": {"graph": {"nodes": []}}, "rag_pipeline": {"name": "Imported"}})
            repository = SQLAlchemyPipelineDslRepository(session_factory=sessionmaker(bind=connection))
            repository.save_import(
                PipelineImportWrite(
                    workspace_id=tenant.id,
                    account_id=account.id,
                    target_pipeline_id=pipeline.id,
                    expected_dataset_id=dataset.id,
                    metadata=doc.metadata(),
                    icon=doc.metadata().icon,
                    workflow=doc.require_workflow(),
                    knowledge_index_settings=(
                        RagPipelineDatasetSettings(
                            chunk_structure="text_model",
                            indexing_technique="economy",
                            embedding_model=None,
                            embedding_model_provider=None,
                            keyword_number=10,
                            retrieval_model={},
                        ),
                    ),
                )
            )

    with ThreadPoolExecutor(max_workers=1) as worker:
        with sessions.begin() as editor:
            set_statement_timeout(editor, seconds=10)
            editor.scalar(select(Dataset.id).where(Dataset.id == dataset.id).with_for_update())
            future = worker.submit(import_draft)
            assert "datasets" in first_lock.get(timeout=10)
            lock_pipeline_for_write(editor, tenant.id, pipeline.id, dataset.id)
            editor.scalar(select(Workflow.id).where(Workflow.id == draft.id).with_for_update(nowait=True))
        future.result(timeout=10)

    with sessions() as reader:
        assert reader.get_one(Pipeline, pipeline.id).name == "Imported"
        assert reader.get_one(Workflow, draft.id).graph_dict == {"nodes": []}


def test_template_publication_waits_for_key_creation_before_locking_dataset(
    db_session_with_containers: Session,
) -> None:
    engine = db_session_with_containers.get_bind().engine
    version = str(uuid4())
    with Session(engine, expire_on_commit=False) as seed, seed.begin():
        tenant = Tenant(name="Template lock test")
        actor = Account(name="Editor", email=f"{uuid4()}@example.com")
        seed.add_all([tenant, actor])
        seed.flush()
        pipeline = Pipeline(tenant_id=tenant.id, name="Pipeline", is_published=True, workflow_id=version)
        dataset = Dataset(tenant_id=tenant.id, name="Dataset", created_by=actor.id, pipeline_id=pipeline.id)
        published = Workflow(
            id=version,
            tenant_id=tenant.id,
            app_id=pipeline.id,
            type=WorkflowType.RAG_PIPELINE,
            graph="{}",
            _features="{}",
            version="published",
            created_by=actor.id,
        )
        seed.add_all([dataset, pipeline, published])
    scope = PipelineScope(RequestContext("request", None, actor.id, tenant.id), dataset.id, pipeline.id)
    first_lock: Queue[str] = Queue()

    def publish_template() -> None:
        def record_lock(
            _conn: object, _cursor: object, statement: str, _params: object, _ctx: object, _many: bool
        ) -> None:
            if "FOR UPDATE" in statement:
                first_lock.put(statement)

        with engine.begin() as connection:
            set_statement_timeout(connection, seconds=10)
            event.listen(connection, "before_cursor_execute", record_lock)
            WorkspaceTemplateRepository(sessionmaker(bind=connection)).publish(
                scope, PublishedTemplateContent(version, "text_model", "{}"), name="Template", description="", icon={}
            )

    with ThreadPoolExecutor(max_workers=1) as worker:
        with engine.begin() as creator:
            creator.execute(select(Tenant.id).where(Tenant.id == tenant.id).with_for_update())
            future = worker.submit(publish_template)
            assert "tenants" in first_lock.get(timeout=10)
            keys = DatasetApiKeyRepository(session_factory=sessionmaker(bind=creator))
            keys.create_key(tenant.id, dataset.id, max_keys=1, prefix="ds-")
        future.result(timeout=10)
