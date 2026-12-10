"""Reclaim workflow-owned pause states and execution offloads before history rows are removed."""

import logging

from sqlalchemy import delete, or_, select

from core.db.session_factory import session_factory
from extensions.ext_storage import storage
from models.model import UploadFile
from models.workflow import WorkflowNodeExecutionOffload, WorkflowPause, WorkflowPauseReason, WorkflowRun

logger = logging.getLogger(__name__)
_BATCH_SIZE = 500


def _delete_object(key: str) -> None:
    """Allow redelivery after a storage delete succeeded but the DB commit failed."""
    try:
        storage.delete(key)
    except FileNotFoundError:
        return
    except Exception:
        # Some backends return False from exists() for permission failures too;
        # never use that as evidence that a failed deletion actually succeeded.
        logger.exception("Application storage cleanup failed for key=%s", key)
        raise


def cleanup_workflow_execution_storage(tenant_id: str, app_id: str) -> None:
    """Remove pause state and node offloads for a deleted workflow owner.

    The owner must be closed to new runs. Call before deleting its run and node
    rows so the storage keys can still be rediscovered if a deletion fails.
    """
    _cleanup_pauses(tenant_id, app_id)
    _cleanup_node_offloads(tenant_id, app_id)


def _cleanup_pauses(tenant_id: str, app_id: str) -> None:
    run_ids = select(WorkflowRun.id).where(WorkflowRun.tenant_id == tenant_id, WorkflowRun.app_id == app_id)
    while True:
        with session_factory.create_session() as session:
            rows = session.execute(
                select(WorkflowPause.id, WorkflowPause.state_object_key)
                .where(WorkflowPause.workflow_run_id.in_(run_ids))
                .limit(_BATCH_SIZE)
            ).all()
        if not rows:
            return
        for _, key in rows:
            _delete_object(key)
        ids = [row.id for row in rows]
        with session_factory.create_session() as session, session.begin():
            session.execute(delete(WorkflowPauseReason).where(WorkflowPauseReason.pause_id.in_(ids)))
            session.execute(delete(WorkflowPause).where(WorkflowPause.id.in_(ids)))


def _cleanup_node_offloads(tenant_id: str, app_id: str) -> None:
    while True:
        with session_factory.create_session() as session:
            rows = session.execute(
                select(WorkflowNodeExecutionOffload.id, WorkflowNodeExecutionOffload.file_id, UploadFile.key)
                .outerjoin(
                    UploadFile,
                    (UploadFile.id == WorkflowNodeExecutionOffload.file_id) & (UploadFile.tenant_id == tenant_id),
                )
                .where(
                    WorkflowNodeExecutionOffload.tenant_id == tenant_id,
                    WorkflowNodeExecutionOffload.app_id == app_id,
                )
                .limit(_BATCH_SIZE)
            ).all()
            file_ids = [row.file_id for row in rows]
            shared = set(
                session.scalars(
                    select(WorkflowNodeExecutionOffload.file_id).where(
                        WorkflowNodeExecutionOffload.file_id.in_(file_ids),
                        or_(
                            WorkflowNodeExecutionOffload.tenant_id != tenant_id,
                            WorkflowNodeExecutionOffload.app_id != app_id,
                        ),
                    )
                )
            )
        if not rows:
            return
        for row in rows:
            if row.key is not None and row.file_id not in shared:
                _delete_object(row.key)
        with session_factory.create_session() as session, session.begin():
            session.execute(
                delete(WorkflowNodeExecutionOffload).where(
                    WorkflowNodeExecutionOffload.id.in_([row.id for row in rows]),
                    WorkflowNodeExecutionOffload.tenant_id == tenant_id,
                    WorkflowNodeExecutionOffload.app_id == app_id,
                )
            )
            session.execute(
                delete(UploadFile).where(
                    UploadFile.tenant_id == tenant_id,
                    UploadFile.id.in_(
                        [row.file_id for row in rows if row.key is not None and row.file_id not in shared]
                    ),
                )
            )
