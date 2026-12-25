"""Local CAS lifecycle rules for KnowledgeFS control-spaces.

P1A persists lifecycle intent only. This service deliberately has no
KnowledgeFS client or task dispatcher, so deploying it cannot emit P1B remote
traffic.
"""

from __future__ import annotations

import logging
from datetime import datetime

from domain.knowledge_fs.control_space import (
    KnowledgeFSControlSpaceNotFoundError,
    KnowledgeFSControlSpaceVersionConflictError,
    validate_transition,
)
from models.knowledge_fs import KnowledgeFSControlSpace, KnowledgeFSControlSpaceState
from repositories.knowledge_fs_control_space_repository import (
    KnowledgeFSControlSpaceCASUpdate,
    KnowledgeFSControlSpaceRepository,
    control_space_snapshot,
)
from services.knowledge_fs.observability import (
    KnowledgeFSControlSpaceStateMetric,
    KnowledgeFSOperationalMetricsPort,
    get_knowledge_fs_operational_metrics,
)
from services.knowledge_fs.spaces.intents import ControlSpaceStateChange


def record_transition_metric(metrics: KnowledgeFSOperationalMetricsPort, change: ControlSpaceStateChange) -> None:
    """Report dwell time without identifiers. Telemetry failures cannot undo a transition."""
    try:
        duration = max(0.0, (change.changed_at - change.entered_at).total_seconds())
        metrics.record_control_space_state(
            KnowledgeFSControlSpaceStateMetric(duration, change.previous.value, change.current.value)
        )
    except Exception:
        logging.getLogger(__name__).warning("KnowledgeFS control-space state metric export failed", exc_info=True)


class KnowledgeFSControlSpaceLifecycleService:
    """Validate lifecycle invariants and persist transitions through a CAS."""

    def __init__(
        self,
        repository: KnowledgeFSControlSpaceRepository,
        *,
        metrics: KnowledgeFSOperationalMetricsPort | None = None,
    ) -> None:
        self._repository = repository
        self._metrics = metrics or get_knowledge_fs_operational_metrics()

    def transition(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
        expected_resource_version: int,
        new_state: KnowledgeFSControlSpaceState,
        lifecycle_operation_id: str,
        knowledge_space_id: str | None = None,
        knowledge_space_revision: int | None = None,
        last_error_code: str | None = None,
        last_error_message: str | None = None,
    ) -> KnowledgeFSControlSpace:
        """Validate the transition and report dwell time on a successful CAS.

        The caller owns the transaction. Rejected transitions emit no metric.
        """
        control_space = self._repository.get(tenant_id=tenant_id, control_space_id=control_space_id)
        if control_space is None:
            raise KnowledgeFSControlSpaceNotFoundError("KnowledgeFS control-space was not found in this tenant")
        validate_transition(
            control_space_snapshot(control_space),
            expected_resource_version=expected_resource_version,
            new_state=new_state,
            knowledge_space_id=knowledge_space_id,
            knowledge_space_revision=knowledge_space_revision,
        )
        previous, entered_at = control_space.state, control_space.updated_at
        transitioned = self._repository.compare_and_set_lifecycle(
            KnowledgeFSControlSpaceCASUpdate(
                tenant_id=tenant_id,
                control_space_id=control_space_id,
                expected_resource_version=expected_resource_version,
                expected_state=previous,
                new_state=new_state,
                lifecycle_operation_id=lifecycle_operation_id,
                knowledge_space_id=knowledge_space_id,
                knowledge_space_revision=knowledge_space_revision,
                last_error_code=last_error_code,
                last_error_message=last_error_message,
            )
        )
        if transitioned is None:
            raise KnowledgeFSControlSpaceVersionConflictError("KnowledgeFS control-space changed during transition")
        change = ControlSpaceStateChange(previous, entered_at, transitioned.state, transitioned.updated_at)
        record_transition_metric(self._metrics, change)
        return transitioned

    def mark_deletion_irreversible(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
        lifecycle_operation_id: str,
        irreversible_at: datetime,
    ) -> None:
        """Persist the monotonic point after which product recovery is forbidden."""

        changed = self._repository.mark_deletion_irreversible(
            tenant_id=tenant_id,
            control_space_id=control_space_id,
            lifecycle_operation_id=lifecycle_operation_id,
            irreversible_at=irreversible_at,
        )
        if not changed:
            raise KnowledgeFSControlSpaceVersionConflictError(
                "KnowledgeFS control-space changed before deletion became irreversible"
            )
