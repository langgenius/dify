"""Celery execution and periodic recovery tasks for durable per-application log deletion."""

from __future__ import annotations

import logging
from typing import override

from celery import shared_task

from services.log_deletion.ports import LogDeletionDispatcher

logger = logging.getLogger(__name__)


class CeleryLogDeletionDispatcher(LogDeletionDispatcher):
    """Dispatch log-deletion execution tasks onto the dedicated ``retention`` Celery queue."""

    @override
    def dispatch(self, *, tenant_id: str, app_id: str, task_id: str, countdown: int = 0) -> None:
        """Publish a scoped delivery, passing retry delays in seconds to Celery without blocking a worker."""
        execute_log_deletion_task.apply_async(
            kwargs={"tenant_id": tenant_id, "app_id": app_id, "task_id": task_id},
            countdown=countdown,
        )


@shared_task(
    name="tasks.log_deletion_tasks.execute_log_deletion_task",
    queue="retention",
    acks_late=True,
    reject_on_worker_lost=True,
)
def execute_log_deletion_task(*, tenant_id: str, app_id: str, task_id: str) -> None:
    """Execute one durable log-deletion task through the application service."""
    from extensions.ext_application_services import application_services

    logger.info("Executing log deletion task: tenant=%s app=%s task=%s", tenant_id, app_id, task_id)
    application_services().log_deletion_tasks.execute_task(
        tenant_id=tenant_id,
        app_id=app_id,
        task_id=task_id,
    )


@shared_task(
    name="tasks.log_deletion_tasks.recover_log_deletion_tasks",
    queue="retention",
    ignore_result=True,
)
def recover_log_deletion_tasks() -> int:
    """Scan durable DB rows for undispatched pending or expired-lease processing deletion tasks."""
    from extensions.ext_application_services import application_services

    recovered = application_services().log_deletion_tasks.recover_stalled_tasks()
    if recovered:
        logger.info("Recovered %s stalled log deletion task(s)", recovered)
    return recovered
