"""Notify clients about interrupted Builder sessions.

A session with an expired advance lease is already interrupted when read.
The sweeper emits an invalidation for stale working sessions so SSE clients
refresh their durable state. Retry remains a client action.
"""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from celery import shared_task
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.db.session_factory import session_factory
from core.dify_builder.state import PcState, is_working
from extensions.celery_beat import DIFY_BUILDER_RECONCILE_TASK
from libs.datetime_utils import naive_utc_now
from models.dify_builder import DifyBuilderSession
from services.dify_builder import progress_bus, session_lock

logger = logging.getLogger(__name__)

__all__ = ["reconcile_interrupted_sessions", "sweep_interrupted_sessions"]

_WORKING_STATES = [str(s) for s in PcState if is_working(s)]


def sweep_interrupted_sessions(
    session_maker: sessionmaker[Session],
    *,
    now: datetime | None = None,
    lock_exists: Callable[[str], bool] = session_lock.exists,
    publish_event: Callable[[str, dict[str, str]], None] = progress_bus.publish,
) -> int:
    """Find stale working sessions without a live lock and publish an interrupted signal."""
    current_time = now if now is not None else naive_utc_now()
    stale_before = current_time - timedelta(seconds=dify_config.DIFY_BUILDER_MAX_ADVANCE_SECONDS)
    with session_maker() as db_session:
        rows = db_session.execute(
            select(DifyBuilderSession.id, DifyBuilderSession.current_state, DifyBuilderSession.version)
            .where(DifyBuilderSession.current_state.in_(_WORKING_STATES))
            .where(DifyBuilderSession.updated_at < stale_before)
        ).all()

    flagged = 0
    for sid, state, _version in rows:
        if lock_exists(sid):
            continue  # a live advance holds the lock
        publish_event(sid, {"kind": "error", "error": "interrupted"})
        logger.warning("Dify Builder session %s interrupted (state=%s, no live lock)", sid, state)
        flagged += 1
    return flagged


@shared_task(name=DIFY_BUILDER_RECONCILE_TASK.name, queue=DIFY_BUILDER_RECONCILE_TASK.queue)
def reconcile_interrupted_sessions() -> int:
    """Beat sweeper: sessions stuck in a working state with no live advance
    lock past the staleness threshold are interrupted (the advancing task died
    before releasing the lock). Publish an interrupted signal to the progress
    bus so any live SSE re-syncs, and log. Does NOT mutate committed state
    (resume-from-committed) or re-enqueue (non-idempotent steps need explicit
    user retry). Returns the number of sessions flagged."""
    return sweep_interrupted_sessions(session_factory.get_session_maker())
