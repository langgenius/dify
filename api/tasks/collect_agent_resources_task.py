"""Collect retired Agent data under a two-phase task contract.

Phase one attempts every explicitly identified RETIRED working resource. Phase
two purges the requested archived Agent aggregates only after the whole first
phase succeeds. Any collection failure skips aggregate purge and is included in
the error raised after all explicit resources have been attempted.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import TypedDict

from celery import shared_task
from pydantic import BaseModel, ConfigDict, field_validator

from services.agent.resource_collection_service import AgentResourceCollectionService
from services.agent.resource_collection_store import AgentBuildCollectionIntent

logger = logging.getLogger(__name__)


class _CollectionTaskPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    tenant_id: str
    binding_ids: list[str]
    workspace_ids: list[str]
    home_snapshot_ids: list[str]
    purge_agent_ids: list[str]


class _ReconcileParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    batch_size: int = 20
    retry_interval_seconds: float = 300.0
    max_attempts: int = 100

    @field_validator("batch_size")
    @classmethod
    def _validate_batch_size(cls, value: int) -> int:
        if not 1 <= value <= 100:
            raise ValueError("collection batch size must be between 1 and 100")
        return value

    @field_validator("retry_interval_seconds")
    @classmethod
    def _validate_retry_interval_seconds(cls, value: float) -> float:
        if value < 0:
            raise ValueError("collection retry interval must be non-negative")
        return value

    @field_validator("max_attempts")
    @classmethod
    def _validate_max_attempts(cls, value: int) -> int:
        if value < 1:
            raise ValueError("collection max attempts must be at least 1")
        return value


class _ReconcileOutcome(TypedDict):
    published: int
    failed: int
    exhausted: int


def _collection_service() -> AgentResourceCollectionService:
    # The application services and Agent retirement services import this module's enqueue function.
    from extensions.ext_application_services import application_services

    return application_services().agent_resource_collection


@shared_task(
    queue="retention",
    autoretry_for=(Exception,),
    max_retries=5,
    retry_backoff=30,
    retry_backoff_max=10 * 60,
)
def collect_agent_resources(
    *,
    tenant_id: str,
    binding_ids: list[str],
    workspace_ids: list[str],
    home_snapshot_ids: list[str],
    purge_agent_ids: list[str] | None = None,
) -> None:
    """Collect the explicit RETIRED batch, then purge Agents only on full success.

    Collection is best-effort across the complete explicit batch so one failed
    resource does not hide later failures. If any resource fails, aggregate
    purge is skipped and the summary error retries the batch. The resource
    collectors accept already-removed IDs so redelivering the batch is safe.
    The task stops retrying after five attempts beyond the initial delivery.
    Malformed keyword arguments fail validation before any resource is touched.
    """

    payload = _CollectionTaskPayload(
        tenant_id=tenant_id,
        binding_ids=binding_ids,
        workspace_ids=workspace_ids,
        home_snapshot_ids=home_snapshot_ids,
        purge_agent_ids=purge_agent_ids or [],
    )
    _collection_service().collect_batch(
        tenant_id=payload.tenant_id,
        binding_ids=payload.binding_ids,
        workspace_ids=payload.workspace_ids,
        home_snapshot_ids=payload.home_snapshot_ids,
        purge_agent_ids=payload.purge_agent_ids,
    )


def _publish_collection(
    *,
    payload: _CollectionTaskPayload,
    build_intents: Iterable[AgentBuildCollectionIntent],
    collection: AgentResourceCollectionService | None = None,
) -> None:
    """Publish one batch while retaining every claimed Build intent on failure.

    Publication failure stores its exception type on each matching claim
    generation and re-raises. Successful publication does not acknowledge
    physical cleanup.
    """
    intents = tuple(build_intents)
    try:
        collect_agent_resources.delay(**payload.model_dump())
    except Exception as exc:
        if intents:
            if collection is None:
                raise RuntimeError("Build collection attempts require the application service") from exc
            for intent in intents:
                collection.record_error(intent=intent, error_type=type(exc).__name__)
            logger.exception(
                "Failed to publish Build collection attempt",
                extra={
                    **payload.model_dump(),
                    "build_attempt_counts": [intent.attempt_count for intent in intents],
                },
            )
        else:
            logger.exception("Failed to enqueue retired Agent resource collection", extra=payload.model_dump())
        raise


@shared_task(queue="retention", time_limit=60, soft_time_limit=55, ignore_result=True)
def reconcile_agent_build_collections(
    *,
    batch_size: int = 20,
    retry_interval_seconds: float = 300.0,
    max_attempts: int = 100,
) -> _ReconcileOutcome:
    """Retry bounded Build dispatch claims while retaining exhausted rows.

    A batch claims each binding at most once, even with a zero retry interval.
    Repeated publication is possible; neither exactly-once delivery nor
    physical cleanup is guaranteed. The exhausted count covers only the bounded
    operator-review sample, not a full table count. Invalid batch or retry
    bounds raise ValueError.
    """
    params = _ReconcileParams(
        batch_size=batch_size,
        retry_interval_seconds=retry_interval_seconds,
        max_attempts=max_attempts,
    )
    collection = _collection_service()
    outcome: _ReconcileOutcome = {"published": 0, "failed": 0, "exhausted": 0}
    claimed_binding_ids: set[str] = set()
    while (
        len(claimed_binding_ids) < params.batch_size
        and (
            intent := collection.claim_next(
                excluded_binding_ids=claimed_binding_ids,
                retry_interval_seconds=params.retry_interval_seconds,
                max_attempts=params.max_attempts,
            )
        )
        is not None
    ):
        claimed_binding_ids.add(intent.binding_id)
        try:
            _publish_collection(
                payload=_CollectionTaskPayload(
                    tenant_id=intent.tenant_id,
                    binding_ids=[intent.binding_id],
                    workspace_ids=[],
                    home_snapshot_ids=[],
                    purge_agent_ids=[],
                ),
                build_intents=(intent,),
                collection=collection,
            )
        except Exception:
            outcome["failed"] += 1
        else:
            outcome["published"] += 1
    exhausted = collection.exhausted(max_attempts=params.max_attempts)
    outcome["exhausted"] = len(exhausted)
    if exhausted:
        logger.error(
            "Build collection attempts exhausted; retained for operator review",
            extra={
                "binding_ids": [item.binding_id for item in exhausted],
                "last_error_types": sorted({item.last_error or "unknown" for item in exhausted}),
            },
        )
    return outcome


def enqueue_agent_resource_collection(
    *,
    tenant_id: str,
    binding_ids: Iterable[str] = (),
    workspace_ids: Iterable[str] = (),
    home_snapshot_ids: Iterable[str] = (),
    purge_agent_ids: Iterable[str] = (),
) -> None:
    """Publish retired resources after the caller's database commit.

    Build bindings use durable dispatch claims outside aggregate purge. A purge
    batch must retain all of its explicit prerequisites, even bindings with
    exhausted claims. Broker errors propagate; publication does not settle an
    intent or guarantee cleanup.
    """
    payload = _CollectionTaskPayload(
        tenant_id=tenant_id,
        binding_ids=sorted({resource_id for resource_id in binding_ids if resource_id}),
        workspace_ids=sorted({resource_id for resource_id in workspace_ids if resource_id}),
        home_snapshot_ids=sorted({resource_id for resource_id in home_snapshot_ids if resource_id}),
        purge_agent_ids=sorted({agent_id for agent_id in purge_agent_ids if agent_id}),
    )
    if not (payload.binding_ids or payload.workspace_ids or payload.home_snapshot_ids or payload.purge_agent_ids):
        return
    if payload.purge_agent_ids or not payload.binding_ids:
        _publish_collection(payload=payload, build_intents=())
        return
    collection = _collection_service()
    pending = collection.pending_binding_ids(tenant_id=payload.tenant_id, binding_ids=set(payload.binding_ids))
    claimed: list[AgentBuildCollectionIntent] = []
    for binding_id in sorted(pending):
        intent = collection.claim_next(
            tenant_id=payload.tenant_id,
            binding_id=binding_id,
            retry_interval_seconds=0.0,
        )
        if intent is not None:
            claimed.append(intent)
    claimed_binding_ids = {intent.binding_id for intent in claimed}
    remaining_binding_ids = [
        binding_id
        for binding_id in payload.binding_ids
        if binding_id not in pending or binding_id in claimed_binding_ids
    ]
    if not (remaining_binding_ids or payload.workspace_ids or payload.home_snapshot_ids or payload.purge_agent_ids):
        return
    _publish_collection(
        payload=payload.model_copy(update={"binding_ids": remaining_binding_ids}),
        build_intents=claimed,
        collection=collection,
    )


__all__ = [
    "collect_agent_resources",
    "enqueue_agent_resource_collection",
    "reconcile_agent_build_collections",
]
