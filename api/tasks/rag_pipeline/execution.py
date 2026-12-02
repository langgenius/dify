"""Execute the published version recorded by either RAG pipeline queue."""

import contextvars
from collections.abc import Mapping
from typing import Any

from flask import Flask, g

from core.app.entities.app_invoke_entities import InvokeFrom, RagPipelineGenerateEntity
from core.app.entities.rag_pipeline_invoke_entities import RagPipelineInvokeEntity
from core.db.session_factory import get_session_maker
from extensions.ext_application_services import application_services
from models import Account, Tenant
from models.enums import WorkflowRunTriggeredFrom
from models.workflow import WorkflowNodeExecutionTriggeredFrom
from repositories.knowledge.document_repository import fail_pending_pipeline_document, is_current_pipeline_attempt
from repositories.knowledge.pipeline_query_repository import queued_pipeline_version
from repositories.workflow.factory import WorkflowRepositoryFactory
from services.errors.rag_pipeline import PipelineNotFoundError
from services.knowledge.entities.resource_scope import DatasetRef


def run_single_rag_pipeline_task(payload: Mapping[str, Any], flask_app: Flask, expected_tenant_id: str) -> None:
    job = RagPipelineInvokeEntity.model_validate(payload)
    entity = RagPipelineGenerateEntity.model_validate(job.application_generate_entity)
    if (
        job.tenant_id != expected_tenant_id
        or entity.app_config.tenant_id != job.tenant_id
        or entity.user_id != job.user_id
        or entity.app_config.app_id != job.pipeline_id
        or entity.app_config.workflow_id != job.workflow_id
    ):
        raise ValueError("Queued pipeline identity is invalid")

    with flask_app.app_context():
        sessions = get_session_maker()
        with sessions() as session:
            try:
                account = session.get(Account, job.user_id)
                if account is None:
                    raise ValueError(f"Account {job.user_id} not found")
                tenant = session.get(Tenant, job.tenant_id)
                if tenant is None:
                    raise ValueError(f"Tenant {job.tenant_id} not found")
                account.set_current_tenant_with_session(tenant, session=session)
                if entity.use_account_credentials and account.current_tenant_id != job.tenant_id:
                    raise ValueError("Queued pipeline membership is no longer valid")
                pipeline, workflow = queued_pipeline_version(session, job.tenant_id, job.pipeline_id, job.workflow_id)
            except (PipelineNotFoundError, ValueError):
                session.rollback()
                if entity.document_id:
                    ref = DatasetRef(job.tenant_id, entity.dataset_id).document(entity.document_id)
                    fail_pending_pipeline_document(
                        sessions, ref, job.pipeline_id, job.execution_log_id, entity.batch, job.user_id
                    )
                raise

            if entity.document_id and not is_current_pipeline_attempt(
                session, DatasetRef(job.tenant_id, entity.dataset_id).document(entity.document_id), job.execution_log_id
            ):
                return
            services = application_services()
            runs = WorkflowRepositoryFactory.create_workflow_execution_repository(
                session_factory=sessions,
                tenant_id=job.tenant_id,
                user=account,
                app_id=pipeline.id,
                triggered_from=WorkflowRunTriggeredFrom.RAG_PIPELINE_RUN,
            )
            nodes = WorkflowRepositoryFactory.create_workflow_node_execution_repository(
                session_factory=sessions,
                tenant_id=job.tenant_id,
                user=account,
                app_id=pipeline.id,
                triggered_from=WorkflowNodeExecutionTriggeredFrom.RAG_PIPELINE_RUN,
                files=services.files,
            )
            g._login_user = account
            services.knowledge.pipeline_generator._generate(
                session=session,
                flask_app=flask_app,
                context=contextvars.copy_context(),
                pipeline=pipeline,
                workflow_id=workflow.id,
                user=account,
                application_generate_entity=entity,
                invoke_from=InvokeFrom.PUBLISHED_PIPELINE,
                workflow_execution_repository=runs,
                workflow_node_execution_repository=nodes,
                streaming=job.streaming,
                workflow_thread_pool_id=job.workflow_thread_pool_id,
            )
