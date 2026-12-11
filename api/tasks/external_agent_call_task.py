"""Wake durable Agent Call work on the existing BYOA queue."""

import logging

from celery import shared_task

from configs import dify_config
from extensions.ext_application_services import application_services

logger = logging.getLogger(__name__)


def enqueue_external_call(call_id: str, *, countdown: int = 0) -> None:
    """Publish only an identifier. SQL claims and periodic recovery own authority."""
    try:
        execute_external_agent_call.apply_async(
            args=(call_id,), queue=dify_config.EXTERNAL_AGENTS_QUEUE, countdown=countdown
        )
    except Exception:
        logger.warning("Could not wake durable External Agent Call %s", call_id)


@shared_task(ignore_result=True)
def recover_external_agent_calls() -> None:
    """Recover queued and running external work from the Call database."""
    worker = application_services().external_agent_calls
    if worker is not None:
        for call_id in worker.due_recovery():
            enqueue_external_call(call_id)


@shared_task(
    ignore_result=True,
    acks_late=True,
    reject_on_worker_lost=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def execute_external_agent_call(call_id: str) -> None:
    """Perform one fenced submit or observation turn, without occupying a worker between polls."""
    worker = application_services().external_agent_calls
    if worker is not None and worker.run_once(call_id):
        enqueue_external_call(call_id, countdown=dify_config.AGENT_CALL_RECOVERY_INTERVAL_SECONDS)
