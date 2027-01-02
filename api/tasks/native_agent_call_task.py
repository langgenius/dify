"""Deliver Native Call work using short, idempotent Celery tasks."""

import logging

from celery import Task, shared_task

from extensions.ext_application_services import application_services
from services.agent_calls.contracts import TargetKind
from services.agent_calls.native_execution import NativeBindingPendingError, NativePoll
from services.agent_calls.scheduling import LOCAL_TARGETS

logger = logging.getLogger(__name__)
_QUEUE = "conversation"


def enqueue_native_call(kind: TargetKind, call_id: str) -> None:
    """Publish after admission commits, keeping the broker payload free of authority."""
    if kind not in LOCAL_TARGETS:
        return
    _wake(call_id)


def _wake(call_id: str) -> None:
    try:
        start_native_agent_call.apply_async(args=(call_id,), queue=_QUEUE)
    except Exception:
        # The database scan recovers the same authority on a later tick.
        logger.warning("Could not enqueue admitted Native Agent Call %s", call_id)


@shared_task(ignore_result=True)
def recover_native_agent_calls() -> None:
    """Wake a bounded batch whose previous worker delivery is no longer live."""
    worker = application_services().native_agent_calls
    if worker is not None:
        for call_id in worker.due_recovery():
            _wake(call_id)


@shared_task(ignore_result=True)
def cleanup_retired_agent_call_files() -> None:
    """Retire unclaimed child uploads after their Call has an authoritative terminal."""
    application_services().agent_call_files.cleanup_retired_children()


@shared_task(
    bind=True,
    acks_late=True,
    reject_on_worker_lost=True,
    ignore_result=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def start_native_agent_call(task: Task, call_id: str, execution_ref: str | None = None) -> None:
    """Use the stored unique dispatch claim to submit once and begin nonblocking observation."""
    worker = application_services().native_agent_calls
    if worker is not None:
        try:
            poll = worker.bind_started(call_id, execution_ref) if execution_ref is not None else worker.start(call_id)
        except NativeBindingPendingError as exc:
            # The retry retains the accepted run and never submits it again.
            raise task.retry(args=(call_id, exc.execution_ref), kwargs={}, exc=exc, countdown=1) from exc
        _schedule_poll(poll)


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
