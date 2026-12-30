import logging
import time
import uuid
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from itertools import islice
from typing import Any, Protocol

import click
from celery import shared_task
from flask import current_app
from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.app.entities.app_invoke_entities import InvokeFrom, RagPipelineGenerateEntity
from core.app.entities.rag_pipeline_invoke_entities import RagPipelineInvokeEntity
from core.db.session_factory import session_factory
from core.rag.pipeline.queue import TenantIsolatedTaskQueue
from extensions.ext_application_services import application_services
from models import Account, Tenant
from models.dataset import Pipeline
from models.workflow import Workflow

logger = logging.getLogger(__name__)

# Each entry is validated into RagPipelineInvokeEntity inside the worker.
_INVOKE_ENTITIES_ADAPTER = TypeAdapter(list[dict[str, Any]])


class _RagPipelineRunner(Protocol):
    def __call__(
        self,
        *,
        session: Session,
        pipeline: Pipeline,
        workflow_id: str,
        user: Account,
        application_generate_entity: RagPipelineGenerateEntity,
        invoke_from: InvokeFrom,
        streaming: bool = True,
    ) -> None: ...


def chunked(iterable: Sequence, size: int):
    it = iter(iterable)
    return iter(lambda: list(islice(it, size)), [])


@shared_task(queue="pipeline")
def rag_pipeline_run_task(
    rag_pipeline_invoke_entities_file_id: str,
    tenant_id: str,
):
    """
    Async Run rag pipeline task using regular priority queue.

    :param rag_pipeline_invoke_entities_file_id: File ID containing serialized RAG pipeline invoke entities
    :param tenant_id: Tenant ID for the pipeline execution
    """
    # run with threading, thread pool size is 10

    try:
        start_at = time.perf_counter()
        file_service = application_services().files
        rag_pipeline_invoke_entities_content = file_service.get_file_content(
            tenant_id=tenant_id,
            file_id=rag_pipeline_invoke_entities_file_id,
        )
        rag_pipeline_invoke_entities = _INVOKE_ENTITIES_ADAPTER.validate_json(rag_pipeline_invoke_entities_content)

        logger.info("tenant %s received %d rag pipeline invoke entities", tenant_id, len(rag_pipeline_invoke_entities))

        # Get Flask app object for thread context
        flask_app = current_app._get_current_object()  # type: ignore

        with ThreadPoolExecutor(max_workers=10) as executor:
            futures = []
            for rag_pipeline_invoke_entity in rag_pipeline_invoke_entities:
                # Submit task to thread pool with Flask app
                future = executor.submit(run_single_rag_pipeline_task, rag_pipeline_invoke_entity, flask_app)
                futures.append(future)

            # Wait for all tasks to complete
            for future in futures:
                try:
                    future.result()  # This will raise any exceptions that occurred in the thread
                except Exception:
                    logging.exception("Error in pipeline task")
        end_at = time.perf_counter()
        logging.info(
            click.style(
                f"tenant_id: {tenant_id}, Rag pipeline run completed. Latency: {end_at - start_at}s", fg="green"
            )
        )
    except Exception:
        logging.exception(click.style(f"Error running rag pipeline, tenant_id: {tenant_id}", fg="red"))
        raise
    finally:
        tenant_isolated_task_queue = TenantIsolatedTaskQueue(tenant_id, "pipeline")

        # Check if there are waiting tasks in the queue
        # Use rpop to get the next task from the queue (FIFO order)
        next_file_ids = tenant_isolated_task_queue.pull_tasks(count=dify_config.TENANT_ISOLATED_TASK_CONCURRENCY)
        logger.info("rag pipeline tenant isolation queue %s next files: %s", tenant_id, next_file_ids)

        if next_file_ids:
            for batch in chunked(next_file_ids, 100):
                jobs = []
                for next_file_id in batch:
                    tenant_isolated_task_queue.set_task_waiting_time()

                    file_id = (
                        next_file_id.decode("utf-8") if isinstance(next_file_id, (bytes, bytearray)) else next_file_id
                    )

                    jobs.append(
                        rag_pipeline_run_task.s(
                            rag_pipeline_invoke_entities_file_id=file_id,
                            tenant_id=tenant_id,
                        )
                    )

                for job in jobs:
                    job.apply_async()
        else:
            # No more waiting tasks, clear the flag
            tenant_isolated_task_queue.delete_task_key()
        file_service = application_services().files
        try:
            file_service.delete_file(tenant_id=tenant_id, file_id=rag_pipeline_invoke_entities_file_id)
        except Exception:
            # Best-effort: the run has already finished. Reference-check lock
            # contention (or any storage error) must not fail the task;
            # the retained file is reclaimed by a later pass.
            logger.exception(
                "Failed to delete rag pipeline invoke entities file, tenant_id=%s, file_id=%s",
                tenant_id,
                rag_pipeline_invoke_entities_file_id,
            )


def _execute_single_rag_pipeline(
    rag_pipeline_invoke_entity_model: RagPipelineInvokeEntity,
    *,
    session_maker: sessionmaker[Session],
    pipeline_runner: _RagPipelineRunner | None = None,
) -> None:
    """Revalidate a queued delivery against its current pipeline before submitting it to Runner."""
    user_id = rag_pipeline_invoke_entity_model.user_id
    tenant_id = rag_pipeline_invoke_entity_model.tenant_id
    pipeline_id = rag_pipeline_invoke_entity_model.pipeline_id
    workflow_id = rag_pipeline_invoke_entity_model.workflow_id
    workflow_execution_id = rag_pipeline_invoke_entity_model.workflow_execution_id
    application_generate_entity = rag_pipeline_invoke_entity_model.application_generate_entity

    with session_maker(expire_on_commit=False) as session, session.begin():
        # Load required entities
        account = session.scalar(select(Account).where(Account.id == user_id).limit(1))
        if not account:
            raise ValueError(f"Account {user_id} not found")

        tenant = session.scalar(select(Tenant).where(Tenant.id == tenant_id).limit(1))
        if not tenant:
            raise ValueError(f"Tenant {tenant_id} not found")
        account.set_current_tenant_with_session(tenant, session=session)

        pipeline = session.scalar(select(Pipeline).where(Pipeline.id == pipeline_id).limit(1))
        if not pipeline:
            raise ValueError(f"Pipeline {pipeline_id} not found")

        workflow = session.scalar(select(Workflow).where(Workflow.id == pipeline.workflow_id).limit(1))
        if not workflow:
            raise ValueError(f"Workflow {pipeline.workflow_id} not found")

        if workflow_execution_id is None:
            workflow_execution_id = str(uuid.uuid4())

        # Create application generate entity from dict
        entity = RagPipelineGenerateEntity.model_validate(application_generate_entity)

        if pipeline.tenant_id != tenant_id or workflow.id != workflow_id or entity.user_id != user_id:
            raise ValueError("Invalid pipeline delivery scope")
        entity.workflow_execution_id = workflow_execution_id

    # Both queues submit one blocking request per document. Release the
    # authorization transaction before the Runtime Host starts writing.
    submit = pipeline_runner or application_services().knowledge.pipeline_generator.execute
    with session_maker(expire_on_commit=False) as session:
        submit(
            session=session,
            pipeline=pipeline,
            workflow_id=workflow_id,
            user=account,
            application_generate_entity=entity,
            invoke_from=InvokeFrom.PUBLISHED_PIPELINE,
            streaming=False,
        )


def run_single_rag_pipeline_task(rag_pipeline_invoke_entity: Mapping[str, Any], flask_app):
    """Run a single RAG pipeline task within Flask app context."""
    # Create Flask application context for this thread
    with flask_app.app_context():
        try:
            rag_pipeline_invoke_entity_model = RagPipelineInvokeEntity.model_validate(rag_pipeline_invoke_entity)
            _execute_single_rag_pipeline(
                rag_pipeline_invoke_entity_model,
                session_maker=session_factory.get_session_maker(),
            )
        except Exception:
            logging.exception("Error in pipeline task")
            raise
