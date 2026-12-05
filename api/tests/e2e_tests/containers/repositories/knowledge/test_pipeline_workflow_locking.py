"""Exercise the editor and DSL import lock order against PostgreSQL row locks."""

from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from uuid import uuid4

from sqlalchemy import event, select, text
from sqlalchemy.orm import Session, sessionmaker

from enums.account import TenantAccountRole
from models.account import Account, Tenant, TenantAccountJoin
from models.dataset import Dataset, Pipeline
from models.workflow import Workflow, WorkflowType
from repositories.knowledge.pipeline_query_repository import lock_pipeline_for_write
from services.rag_pipeline.rag_pipeline_dsl_service import RagPipelineDslService


def test_import_waits_for_dataset_before_mutating_pipeline_or_draft(db_session_with_containers: Session) -> None:
    sessions = sessionmaker(bind=db_session_with_containers.get_bind().engine, expire_on_commit=False)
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
        with sessions.begin() as importer:
            importer.execute(text("SET LOCAL statement_timeout = '10s'"))
            actor = importer.get_one(Account, account.id)
            actor.set_tenant_id_with_session(tenant.id, session=importer)
            bound = importer.get_one(Pipeline, pipeline.id)

            def record_lock(
                _conn: object, _cursor: object, statement: str, _params: object, _ctx: object, _many: bool
            ) -> None:
                if "FOR UPDATE" in statement:
                    first_lock.put(statement)

            event.listen(importer.connection(), "before_cursor_execute", record_lock)
            RagPipelineDslService(importer)._create_or_update_pipeline(
                pipeline=bound,
                account=actor,
                data={"workflow": {"graph": {"nodes": []}}, "rag_pipeline": {"name": "Imported"}},
            )

    with ThreadPoolExecutor(max_workers=1) as worker:
        with sessions.begin() as editor:
            editor.execute(text("SET LOCAL statement_timeout = '10s'"))
            editor.scalar(select(Dataset.id).where(Dataset.id == dataset.id).with_for_update())
            future = worker.submit(import_draft)
            assert "datasets" in first_lock.get(timeout=10)
            lock_pipeline_for_write(editor, tenant.id, pipeline.id, dataset.id)
            editor.scalar(select(Workflow.id).where(Workflow.id == draft.id).with_for_update(nowait=True))
        future.result(timeout=10)

    with sessions() as reader:
        assert reader.get_one(Pipeline, pipeline.id).name == "Imported"
        assert reader.get_one(Workflow, draft.id).graph_dict == {"nodes": []}
