"""Celery beat entry point for due workflow schedule polling."""

from celery import shared_task

from extensions.celery_beat import WORKFLOW_SCHEDULE_POLLER_TASK
from extensions.ext_application_services import application_services


@shared_task(name=WORKFLOW_SCHEDULE_POLLER_TASK.name, queue=WORKFLOW_SCHEDULE_POLLER_TASK.queue)
def poll_workflow_schedules() -> None:
    application_services().triggers.schedules.poll()
