import logging

from celery import Task, shared_task
from redis.exceptions import RedisError

from extensions.ext_redis import redis_client
from services.knowledge.indexing.adapters.redis_lock import RedisKnowledgeIndexingLock
from services.knowledge.indexing.locks import (
    KnowledgeIndexingLeaseLostError,
    KnowledgeIndexingLockBusyError,
    document_index_lock_name,
)
from tasks.indexing_task_retry import clear_document_indexing_cache, is_terminal_failure

logger = logging.getLogger(__name__)


_RETRYABLE_ERRORS = (KnowledgeIndexingLockBusyError, KnowledgeIndexingLeaseLostError, RedisError)


@shared_task(
    bind=True,
    queue="dataset",
    autoretry_for=_RETRYABLE_ERRORS,
    retry_backoff=True,
    max_retries=10,
)
def add_document_to_index_task(self: Task, dataset_document_id: str):
    """
    Async Add document to index
    :param dataset_document_id:

    Postconditions: every terminal exit clears ``document_{id}_indexing``; an
    attempt that will be retried keeps it. When the task ends without having
    loaded the index (retries exhausted, or a non-retryable error), a document
    that still asks to be indexed is moved to the same disabled ``error`` state
    as a failed load, so the user can retry it instead of seeing an enabled
    document that is missing from the index.

    Usage: add_document_to_index_task.delay(dataset_document_id)
    """
    from extensions.ext_application_services import application_services

    index = application_services().knowledge.segment_index
    try:
        locks = RedisKnowledgeIndexingLock(redis=redis_client)
        with locks.hold(
            document_index_lock_name(dataset_document_id),
            timeout=600,
            blocking_timeout=5,
        ) as lease:
            index.enable(dataset_document_id, lease=lease)
            lease.assert_owned()
    except Exception as error:
        if is_terminal_failure(self, error, retryable=_RETRYABLE_ERRORS, max_retries=self.max_retries):
            logger.exception("Add document to index failed terminally: document_id=%s", dataset_document_id)
            index.fail_document_enable(dataset_document_id, error, terminal=True)
            clear_document_indexing_cache(redis_client, dataset_document_id)
        raise
    clear_document_indexing_cache(redis_client, dataset_document_id)
