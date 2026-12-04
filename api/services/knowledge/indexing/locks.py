"""Contracts and stable lock names for knowledge-index mutations."""

from collections.abc import Generator, Mapping
from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar
from typing import Protocol, runtime_checkable


class KnowledgeIndexingLockBusyError(RuntimeError):
    """Another owner currently holds the requested indexing lease."""


class KnowledgeIndexingLeaseLostError(RuntimeError):
    """The caller no longer owns its indexing lease."""


@runtime_checkable
class KnowledgeIndexingLease(Protocol):
    @property
    def token(self) -> str: ...

    def assert_owned(self) -> None: ...

    def renew(self) -> bool: ...

    def release(self) -> bool: ...


PIPELINE_INDEX_LEASE = "pipeline_index_lease"
current_pipeline_lease: ContextVar[KnowledgeIndexingLease | None] = ContextVar(PIPELINE_INDEX_LEASE, default=None)


def pipeline_lease_from_context(context: Mapping[str, object]) -> KnowledgeIndexingLease | None:
    """Return the optional lease from a run context. Reject an invalid lease before indexing."""
    lease = context.get(PIPELINE_INDEX_LEASE)
    if lease is not None and not isinstance(lease, KnowledgeIndexingLease):
        raise TypeError("Invalid pipeline indexing lease")
    return lease


@contextmanager
def bind_pipeline_lease(lease: KnowledgeIndexingLease) -> Generator[None]:
    token = current_pipeline_lease.set(lease)
    try:
        yield
    finally:
        current_pipeline_lease.reset(token)


class KnowledgeIndexingLock(Protocol):
    def try_acquire(self, name: str, *, timeout: int) -> KnowledgeIndexingLease | None: ...

    def try_acquire_handoff(
        self,
        name: str,
        *,
        timeout: int,
        owner_id: str,
    ) -> KnowledgeIndexingLease | None: ...

    def hold(
        self,
        name: str,
        *,
        timeout: int,
        expected_token: str | None = None,
        blocking_timeout: float = 0,
    ) -> AbstractContextManager[KnowledgeIndexingLease]: ...

    def hold_handoff(
        self,
        name: str,
        *,
        timeout: int,
        owner_id: str,
        blocking_timeout: float = 0,
    ) -> AbstractContextManager[KnowledgeIndexingLease]: ...


def dataset_index_lock_name(dataset_id: str) -> str:
    return f"knowledge:indexing:dataset:{dataset_id}"


def document_index_lock_name(document_id: str) -> str:
    return f"document_{document_id}_is_retried"


def segment_status_lock_name(document_id: str) -> str:
    return f"knowledge:indexing:segment-status:{document_id}"
