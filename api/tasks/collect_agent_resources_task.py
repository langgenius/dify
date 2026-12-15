"""Collect retired Agent data under a two-phase task contract.

Phase one attempts every explicitly identified RETIRED working resource. Phase
two purges the requested archived Agent aggregates only after the whole first
phase succeeds. Any collection failure skips aggregate purge and is included in
the error raised after all explicit resources have been attempted.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

from celery import shared_task

logger = logging.getLogger(__name__)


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
    """

    # The application services and Agent retirement services import this module's enqueue function.
    from extensions.ext_application_services import application_services

    application_services().agent_resource_collection.collect_batch(
        tenant_id=tenant_id,
        binding_ids=binding_ids,
        workspace_ids=workspace_ids,
        home_snapshot_ids=home_snapshot_ids,
        purge_agent_ids=purge_agent_ids or (),
    )


def enqueue_agent_resource_collection(
    *,
    tenant_id: str,
    binding_ids: Iterable[str] = (),
    workspace_ids: Iterable[str] = (),
    home_snapshot_ids: Iterable[str] = (),
    purge_agent_ids: Iterable[str] = (),
    queue: str | None = None,
) -> None:
    """Dispatch committed retirements. Only gray log deletion overrides the normal retention queue."""

    payload = {
        "binding_ids": sorted({resource_id for resource_id in binding_ids if resource_id}),
        "workspace_ids": sorted({resource_id for resource_id in workspace_ids if resource_id}),
        "home_snapshot_ids": sorted({resource_id for resource_id in home_snapshot_ids if resource_id}),
        "purge_agent_ids": sorted({agent_id for agent_id in purge_agent_ids if agent_id}),
    }
    if not any(payload.values()):
        return
    try:
        if queue is None:
            collect_agent_resources.delay(tenant_id=tenant_id, **payload)
        else:
            collect_agent_resources.apply_async(kwargs={"tenant_id": tenant_id, **payload}, queue=queue)
    except Exception:
        logger.exception(
            "Failed to enqueue retired Agent resource collection",
            extra={"tenant_id": tenant_id, **payload},
        )
        raise


__all__ = ["collect_agent_resources", "enqueue_agent_resource_collection"]
