"""Admit trusted sandbox usage requests against the configured metering scope."""

from collections.abc import Sequence
from datetime import datetime

from services.agent.runtime_usage_store import (
    SandboxUsageDiagnostics,
    SandboxUsageEvent,
    SandboxUsageIngestResult,
    SandboxUsageState,
    SandboxUsageStore,
    parse_usage_timestamp,
)
from services.errors.agent_inner import SandboxUsageError, SandboxUsageFailure


class SandboxUsageService:
    """Authorize one provider project and delegate atomic accounting to the usage store."""

    def __init__(self, *, store: SandboxUsageStore, enabled: bool, project_id: str, start_at: str) -> None:
        """Retain metering settings and validate them only when metering is requested."""
        self._store = store
        self._enabled = enabled
        self._project_id = project_id.strip()
        self._start_at = start_at

    def get_state(self, *, project_id: str) -> SandboxUsageState:
        """Return disabled state without storage access or report persisted state for the admitted project."""
        if not self._enabled:
            return SandboxUsageState(
                enabled=False,
                project_id=project_id,
                started_at=None,
                checkpoint_at=None,
                full_scan_at=None,
                diagnostics=SandboxUsageDiagnostics(),
            )

        start = self._require_scope(project_id)
        return self._store.get_state(project_id=project_id, start=start)

    def ingest(self, *, project_id: str, events: Sequence[SandboxUsageEvent]) -> SandboxUsageIngestResult:
        """Require a scoped batch of at most 100 deliveries and acknowledge only its committed result."""
        if len(events) > 100:
            raise SandboxUsageError(SandboxUsageFailure.TOO_MANY_USAGE_EVENTS)

        start = self._require_scope(project_id)
        return self._store.ingest(project_id=project_id, start=start, events=events)

    def _require_scope(self, project_id: str) -> datetime:
        """Return the whole-second activation time in naive UTC for the configured project."""
        if not self._enabled:
            raise SandboxUsageError(SandboxUsageFailure.SANDBOX_METERING_DISABLED)
        if not self._project_id or len(self._project_id) > 128:
            raise SandboxUsageError(SandboxUsageFailure.SANDBOX_METERING_PROJECT_NOT_CONFIGURED)
        if project_id != self._project_id:
            raise SandboxUsageError(SandboxUsageFailure.SANDBOX_METERING_PROJECT_NOT_ALLOWED)
        try:
            start = parse_usage_timestamp(self._start_at)
        except SandboxUsageError as exc:
            raise SandboxUsageError(SandboxUsageFailure.SANDBOX_METERING_START_NOT_CONFIGURED) from exc
        if start is None or start.microsecond:
            raise SandboxUsageError(SandboxUsageFailure.SANDBOX_METERING_START_REQUIRES_WHOLE_SECOND)
        return start
