"""Compose runtime workflow writers and execution-data uploads."""

from __future__ import annotations

from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from configs import dify_config
from configs.feature import WorkflowStorageBackend
from enums.creator import CreatorUserRole
from models import Account, EndUser
from models.enums import WorkflowRunTriggeredFrom
from models.workflow import WorkflowNodeExecutionTriggeredFrom
from repositories.workflow.celery_execution_writer import CeleryWorkflowExecutionRepository
from repositories.workflow.celery_node_execution_writer import CeleryWorkflowNodeExecutionRepository
from repositories.workflow.execution_writer import SQLAlchemyWorkflowExecutionRepository
from repositories.workflow.logstore.execution_writer import LogstoreWorkflowExecutionWriter
from repositories.workflow.logstore.node_execution_writer import LogstoreWorkflowNodeExecutionWriter
from repositories.workflow.node_execution_writer import SQLAlchemyWorkflowNodeExecutionRepository
from repositories.workflow.offload import WorkflowOffloadUploader
from services.entities.upload_file import FileUploadActor
from services.file_service import UploadFileCreator
from services.workflow.persistence import WorkflowExecutionRepository, WorkflowNodeExecutionWriter


def build_workflow_offload_uploader(
    *, files: UploadFileCreator, tenant_id: str, user: Account | EndUser
) -> WorkflowOffloadUploader:
    """Bind the admitted creator and tenant to every execution payload upload."""
    actor = FileUploadActor(
        id=user.id, creator_role=CreatorUserRole.ACCOUNT if isinstance(user, Account) else CreatorUserRole.END_USER
    )

    def upload(*, filename: str, content: bytes):
        return files.upload_file(
            filename=filename, content=content, mimetype="application/json", actor=actor, tenant_id=tenant_id
        )

    return upload


def create_workflow_execution_repository(
    session_factory: sessionmaker | Engine,
    tenant_id: str,
    user: Account | EndUser,
    app_id: str,
    triggered_from: WorkflowRunTriggeredFrom,
) -> WorkflowExecutionRepository:
    match dify_config.WORKFLOW_RUN_STORAGE_BACKEND:
        case WorkflowStorageBackend.LOGSTORE:
            repository_class = LogstoreWorkflowExecutionWriter
        case WorkflowStorageBackend.CELERY:
            repository_class = CeleryWorkflowExecutionRepository
        case WorkflowStorageBackend.RDBMS:
            repository_class = SQLAlchemyWorkflowExecutionRepository
    return repository_class(
        session_factory=session_factory, tenant_id=tenant_id, user=user, app_id=app_id, triggered_from=triggered_from
    )


def create_workflow_node_execution_repository(
    session_factory: sessionmaker | Engine,
    tenant_id: str,
    user: Account | EndUser,
    app_id: str,
    triggered_from: WorkflowNodeExecutionTriggeredFrom,
    *,
    files: UploadFileCreator,
) -> WorkflowNodeExecutionWriter:
    match dify_config.WORKFLOW_NODE_EXECUTION_STORAGE_BACKEND:
        case WorkflowStorageBackend.LOGSTORE:
            repository_class = LogstoreWorkflowNodeExecutionWriter
        case WorkflowStorageBackend.CELERY:
            repository_class = CeleryWorkflowNodeExecutionRepository
        case WorkflowStorageBackend.RDBMS:
            repository_class = SQLAlchemyWorkflowNodeExecutionRepository
    return repository_class(
        session_factory=session_factory,
        tenant_id=tenant_id,
        user=user,
        app_id=app_id,
        triggered_from=triggered_from,
        upload_file=build_workflow_offload_uploader(files=files, tenant_id=tenant_id, user=user),
    )
