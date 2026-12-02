"""Execute the published version recorded by either RAG pipeline queue."""

import contextvars
from collections.abc import Mapping
from contextlib import ExitStack
from typing import Any

from flask import Flask, g
from sqlalchemy.exc import SQLAlchemyError

from configs import dify_config
from core.app.entities.app_invoke_entities import InvokeFrom, RagPipelineGenerateEntity
from core.app.entities.rag_pipeline_invoke_entities import RagPipelineInvokeEntity
from core.db.session_factory import get_session_maker
from extensions.ext_application_services import application_services
from models import Account, Tenant
from models.enums import IndexingStatus
from repositories.knowledge.document_repository import (
    SQLAlchemyDocumentRepository,
    adopt_pipeline_delivery,
    pending_pipeline_document,
    reject_pipeline_delivery,
)
from repositories.knowledge.pipeline_query_repository import queued_pipeline_version
from services.errors.rag_pipeline import PipelineNotFoundError
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.locks import KnowledgeIndexingLockBusyError, bind_pipeline_lease


def run_single_rag_pipeline_task(payload: Mapping[str, Any], flask_app: Flask, expected_tenant_id: str) -> None:
    job = RagPipelineInvokeEntity.model_validate(payload)
    entity = RagPipelineGenerateEntity.model_validate(job.application_generate_entity)
    if (
        job.tenant_id != expected_tenant_id
        or entity.app_config.tenant_id != job.tenant_id
        or entity.user_id != job.user_id
        or entity.app_config.app_id != job.pipeline_id
        or entity.app_config.workflow_id != job.workflow_id
        or (entity.original_document_id and entity.original_document_id != entity.document_id)
    ):
        raise ValueError("Queued pipeline identity is invalid")

    with flask_app.app_context():
        sessions = get_session_maker()
        with ExitStack() as ownership, sessions() as session:
            doc = None
            if entity.document_id:
                ref = DatasetRef(job.tenant_id, entity.dataset_id).document(entity.document_id)
                if job.execution_log_id is None:
                    job.execution_log_id = adopt_pipeline_delivery(
                        session,
                        ref,
                        job.pipeline_id,
                        job.user_id,
                        entity.batch,
                        replacement=bool(entity.original_document_id),
                        source=entity.datasource_info,
                        datasource_type=entity.datasource_type,
                        node_id=entity.start_node_id,
                        inputs=entity.inputs,
                    )
                    if job.execution_log_id is not None:
                        SQLAlchemyDocumentRepository.stage_delivery(
                            session, job.execution_log_id, job.model_dump(mode="json")
                        )
                    session.commit()
                    if job.execution_log_id is None:
                        return
                if dify_config.ENABLE_PIPELINE_DELIVERY_RECOVERY:
                    current = pending_pipeline_document(
                        session, ref, job.execution_log_id, job.pipeline_id, job.user_id, include_running=True
                    )
                    if current is None:
                        return
                    SQLAlchemyDocumentRepository.ensure_delivery(
                        session, job.execution_log_id, job.model_dump(mode="json")
                    )
                    running = current.indexing_status != IndexingStatus.WAITING
                    session.commit()
                    if running:
                        return
                doc = pending_pipeline_document(session, ref, job.execution_log_id, job.pipeline_id, job.user_id)
                if doc is None:
                    session.commit()
                    return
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
                if doc is not None:
                    reject_pipeline_delivery(
                        session,
                        doc,
                        "Pipeline run could not start. Check the workflow and permissions before retrying.",
                    )
                    session.commit()
                raise
            except SQLAlchemyError:
                session.rollback()
                if (
                    doc is not None
                    and not dify_config.ENABLE_PIPELINE_DELIVERY_RECOVERY
                    and job.execution_log_id
                    and entity.document_id
                ):
                    owned = pending_pipeline_document(
                        session,
                        DatasetRef(job.tenant_id, entity.dataset_id).document(entity.document_id),
                        job.execution_log_id,
                        job.pipeline_id,
                        job.user_id,
                    )
                    if owned is not None:
                        reject_pipeline_delivery(
                            session, owned, "Pipeline worker could not load the workflow. Retry the document."
                        )
                        session.commit()
                raise

            if doc is not None:
                try:
                    lease = ownership.enter_context(application_services().knowledge.pipeline_deliveries.hold(doc.id))
                    lease.assert_owned()
                except Exception as error:
                    if not dify_config.ENABLE_PIPELINE_DELIVERY_RECOVERY:
                        reject_pipeline_delivery(
                            session, doc, "Pipeline worker could not claim the document. Retry the document."
                        )
                    session.commit()
                    if isinstance(error, KnowledgeIndexingLockBusyError):
                        return
                    raise
                ownership.enter_context(bind_pipeline_lease(lease))
                doc.indexing_status = IndexingStatus.PARSING
            session.commit()
            entity.execution_log_id = job.execution_log_id
            entity.retry_started_at = None
            services = application_services()
            g._login_user = account
            services.knowledge.pipeline_generator.execute(
                session=session,
                flask_app=flask_app,
                context=contextvars.copy_context(),
                pipeline=pipeline,
                workflow_id=workflow.id,
                user=account,
                application_generate_entity=entity,
                invoke_from=InvokeFrom.PUBLISHED_PIPELINE,
                streaming=False,
                workflow_thread_pool_id=job.workflow_thread_pool_id,
            )
