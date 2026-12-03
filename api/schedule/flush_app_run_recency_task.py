"""Periodic Celery task draining buffered App and Roster Agent start timestamps."""

import logging
from contextlib import suppress

from celery import shared_task
from redis.exceptions import LockError

from configs import dify_config
from extensions.ext_redis import redis_client

logger = logging.getLogger(__name__)

FLUSH_LOCK_NAME = "lock:flush_app_run_recency"


@shared_task(queue="api_token")
def flush_app_run_recency() -> None:
    """Flush bounded pending recency batches to SQL under a non-blocking distributed lock.

    Precondition: Executed by a Celery worker with application context initialized.
    Postcondition: Skips cleanly if another sweep holds the lock. Otherwise persists
    bounded batches and removes committed entries from Redis unless superseded by
    newer starts; failed batches stay buffered and visible to quota ranking.
    """
    from extensions.ext_application_services import application_services

    lock = redis_client.lock(
        FLUSH_LOCK_NAME,
        timeout=max(dify_config.APP_RUN_RECENCY_FLUSH_INTERVAL * 60, 60),
        blocking=False,
    )
    if not lock.acquire(blocking=False):
        logger.info("Skipping flush_app_run_recency because another sweep is running")
        return
    try:
        count = application_services().apps.run_recency.flush()
        logger.info("Flushed %d pending App and Roster Agent starts", count)
    finally:
        with suppress(LockError):
            lock.release()
