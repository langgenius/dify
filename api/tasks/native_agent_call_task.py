"""Deliver Native Call work using short, idempotent Celery tasks."""

import logging

from celery import shared_task

from extensions.ext_application_services import application_services
from services.agent_calls.contracts import TargetKind
from services.agent_calls.native_execution import NativePoll

logger = logging.getLogger(__name__)
_QUEUE = "conversation"


def enqueue_native_call(kind: TargetKind, call_id: str) -> None:
    """Publish after admission commits, keeping the broker payload free of authority."""
    if kind != TargetKind.DIFY:
        return
    try:
        start_native_agent_call.apply_async(args=(call_id,), queue=_QUEUE)
    except Exception:
        # A keyed admission replay can enqueue the same durable Call.
        logger.warning("Could not enqueue admitted Native Agent Call %s", call_id)


@shared_task(
    acks_late=True,
    reject_on_worker_lost=True,
    ignore_result=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def start_native_agent_call(call_id: str) -> None:
    """Use the stored unique dispatch claim to submit once and begin nonblocking observation."""
    worker = application_services().native_agent_calls
    if worker is not None:
        _schedule_poll(worker.start(call_id))


@shared_task(
    acks_late=True,
    reject_on_worker_lost=True,
    ignore_result=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=4,
)
def observe_native_agent_call(call_id: str, cursor: str, stop_sent: bool) -> None:
    """Observe one known run page and relinquish the worker between checks."""
    worker = application_services().native_agent_calls
    if worker is not None:
        _schedule_poll(worker.observe(NativePoll(call_id, cursor, stop_sent)))


def _schedule_poll(poll: NativePoll | None) -> None:
    if poll is not None:
        observe_native_agent_call.apply_async(
            args=(poll.call_id, poll.cursor, poll.stop_sent), countdown=1, queue=_QUEUE
        )
