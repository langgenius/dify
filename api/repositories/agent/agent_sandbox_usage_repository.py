"""Persist sandbox accounting independently from Agent business transactions."""

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any, TypeVar
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from domain.agent.sandbox_usage import (
    collector_checkpoint_is_valid,
    collector_retention_gap_is_valid,
    enrich_usage,
)
from libs.datetime_utils import to_utc_iso
from models.agent import Agent, AgentWorkspace, AgentWorkspaceBinding
from models.agent_sandbox_usage import AgentSandboxExecution, AgentSandboxUsageEvent
from models.model import App
from services.agent.runtime_usage_store import (
    SandboxUsageDiagnostics,
    SandboxUsageEvent,
    SandboxUsageIngestResult,
    SandboxUsageState,
    parse_usage_timestamp,
)
from services.errors.agent_inner import SandboxUsageError, SandboxUsageFailure

_T = TypeVar("_T")
_COLLECTOR_EVENT_TYPES = frozenset({"collector_checkpoint", "collector_retention_gap"})
_TERMINAL_TYPES = {"sandbox.lifecycle.paused", "sandbox.lifecycle.killed"}
_NONTERMINAL_TYPES = {"sandbox.lifecycle.created", "sandbox.lifecycle.resumed", "sandbox.lifecycle.updated"}


def _canonical_hash(payload: Mapping[str, Any]) -> str:
    """Hash JSON facts using the stable encoding stored on existing ledger rows."""
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _mapping(value: object) -> dict[str, Any]:
    """Copy optional JSON object facts, treating other values as absent."""
    return dict(value) if isinstance(value, dict) else {}


def _pick(data: Mapping[str, Any], *names: str) -> Any:
    """Take the first present and non-null value from equivalent provider keys."""
    for name in names:
        if name in data and data[name] is not None:
            return data[name]
    return None


def _positive_int(value: object, *, allow_zero: bool = False) -> int | None:
    """Verify a provider quantity fits the persisted integer range, or preserve absence."""
    if value is None:
        return None
    if type(value) is not int or value < (0 if allow_zero else 1) or value > 2**63 - 1:
        raise SandboxUsageError(SandboxUsageFailure.INVALID_PROVIDER_QUANTITY)
    return value


def _provider_values(event: SandboxUsageEvent, project_id: str) -> dict[str, Any]:
    """Normalize the E2B API and webhook spellings after verifying their project and envelope identity."""
    raw = event.payload
    data = _mapping(_pick(raw, "eventData", "event_data", "data"))
    execution = _mapping(data.get("execution"))
    team = _pick(raw, "sandboxTeamId", "sandbox_team_id")
    if team != project_id:
        raise SandboxUsageError(SandboxUsageFailure.PROVIDER_PROJECT_MISMATCH)
    raw_id = raw.get("id")
    raw_type = raw.get("type")
    sandbox_id = _pick(raw, "sandboxId", "sandbox_id")
    execution_id = _pick(raw, "sandboxExecutionId", "sandbox_execution_id")
    if raw_id != event.id or raw_type != event.type:
        raise SandboxUsageError(SandboxUsageFailure.PROVIDER_ENVELOPE_MISMATCH)
    for declared, actual in ((event.sandbox_id, sandbox_id), (event.execution_id, execution_id)):
        if declared is not None and declared != actual:
            raise SandboxUsageError(SandboxUsageFailure.PROVIDER_ENVELOPE_MISMATCH)
    for identifier in (sandbox_id, execution_id):
        if identifier is not None and (not isinstance(identifier, str) or not identifier or len(identifier) > 128):
            raise SandboxUsageError(SandboxUsageFailure.INVALID_PROVIDER_IDENTIFIER)
    return {
        "id": event.id,
        "version": raw.get("version"),
        "type": event.type,
        "timestamp": to_utc_iso(parse_usage_timestamp(raw.get("timestamp"))),
        "sandbox_id": sandbox_id,
        "execution_id": execution_id,
        "project_id": project_id,
        "template_id": _pick(raw, "sandboxTemplateId", "sandbox_template_id"),
        "template_build_id": _pick(raw, "sandboxBuildId", "sandbox_build_id"),
        "started_at": to_utc_iso(parse_usage_timestamp(_pick(execution, "started_at", "startedAt"))),
        "duration_ms": _positive_int(_pick(execution, "execution_time", "executionTime"), allow_zero=True),
        "vcpu_count": _positive_int(_pick(execution, "vcpu_count", "vcpuCount")),
        "memory_mib": _positive_int(_pick(execution, "memory_mb", "memoryMb")),
        "metadata": _mapping(_pick(data, "sandbox_metadata", "sandboxMetadata")),
    }


def _collector_values(
    event: SandboxUsageEvent, start: datetime, now: datetime
) -> tuple[dict[str, Any], datetime | None] | None:
    """Validate collector evidence within the active window, or exclude earlier events."""
    if event.type not in _COLLECTOR_EVENT_TYPES:
        raise SandboxUsageError(SandboxUsageFailure.UNSUPPORTED_APPLICATION_EVENT)
    occurred = parse_usage_timestamp(event.timestamp)
    if occurred is not None and occurred < start:
        return None
    canonical = event.model_dump(mode="json")
    if event.type == "collector_checkpoint":
        _validate_checkpoint(event.payload, start, now)
    elif event.type == "collector_retention_gap":
        lower = parse_usage_timestamp(event.payload.get("uncovered_start"))
        upper = parse_usage_timestamp(event.payload.get("uncovered_end"))
        if (
            not collector_retention_gap_is_valid(
                activation_start=start,
                uncovered_start=lower,
                uncovered_end=upper,
                reported_at=occurred,
            )
            or _positive_int(event.payload.get("assumed_retention_seconds")) is None
        ):
            raise SandboxUsageError(SandboxUsageFailure.INVALID_COLLECTOR_RETENTION_GAP)
    return canonical, occurred


def _validate_checkpoint(payload: Mapping[str, Any], start: datetime, now: datetime) -> None:
    """Decode checkpoint evidence and reject an unsupported mode or invalid scan."""
    lower = parse_usage_timestamp(payload.get("window_start"))
    upper = parse_usage_timestamp(payload.get("window_end"))
    scan = parse_usage_timestamp(payload.get("scan_started_at"))
    completed = payload.get("completed") is True
    if (completed and payload.get("mode") not in {"incremental", "full"}) or not collector_checkpoint_is_valid(
        completed=completed,
        activation_start=start,
        window_start=lower,
        window_end=upper,
        scan_started_at=scan,
        now=now,
        pages=payload.get("pages"),
        events=payload.get("events"),
    ):
        raise SandboxUsageError(SandboxUsageFailure.INVALID_COLLECTOR_CHECKPOINT)


class AgentSandboxUsageRepository:
    """Keep activation, deduplication and execution projection atomic per E2B project."""

    def __init__(self, *, session_factory: sessionmaker[Session], now: Callable[[], datetime]) -> None:
        """Use fresh sessions and a clock that supplies naive UTC instants."""
        self._sessions = session_factory
        self._now = now

    def get_state(self, *, project_id: str, start: datetime) -> SandboxUsageState:
        """Read a configured project's state, initializing activation on the first lookup."""
        with self._sessions() as session:
            activation = self._event(session, project_id, "application", "metering_activated")
            if activation is not None:
                if parse_usage_timestamp(activation.payload.get("started_at")) != start:
                    raise SandboxUsageError(SandboxUsageFailure.SANDBOX_METERING_START_IS_IMMUTABLE)
                return self._read_state(session, project_id, start)
        # Ordinary polling does not lock a project or delay writes. Only the
        # first lookup enters the activation transaction used by ingestion.
        return self._write(project_id, start, lambda session: self._read_state(session, project_id, start))

    def ingest(
        self, *, project_id: str, start: datetime, events: Sequence[SandboxUsageEvent]
    ) -> SandboxUsageIngestResult:
        """Commit the full batch under the activation lock before returning delivery counts."""

        def ingest_batch(session: Session) -> SandboxUsageIngestResult:
            """Apply events in delivery order within the transaction owned by the caller."""
            counts = {"accepted": 0, "duplicates": 0, "conflicts": 0, "ignored": 0}
            for event in events:
                counts[self._ingest_one(session, project_id, start, event)] += 1
            return SandboxUsageIngestResult(**counts)

        return self._write(project_id, start, ingest_batch)

    def _write(self, project_id: str, start: datetime, action: Callable[[Session], _T]) -> _T:
        """Serialize project writes on the activation row, including initial creation and retry."""
        # The first activation can race. Retrying the whole short transaction
        # also handles concurrent unique-key inserts without losing an event.
        for attempt in range(3):
            try:
                with self._sessions() as session, session.begin():
                    activation = self._event(session, project_id, "application", "metering_activated", lock=True)
                    if activation is None:
                        activation = AgentSandboxUsageEvent(
                            provider="e2b",
                            provider_project_id=project_id,
                            source="application",
                            source_event_id="metering_activated",
                            event_type="metering_activated",
                            occurred_at=start,
                            payload={"started_at": to_utc_iso(start)},
                            canonical_hash=_canonical_hash({"started_at": to_utc_iso(start)}),
                            projection_status="applied",
                        )
                        session.add(activation)
                        session.flush()
                    elif parse_usage_timestamp(activation.payload.get("started_at")) != start:
                        raise SandboxUsageError(SandboxUsageFailure.SANDBOX_METERING_START_IS_IMMUTABLE)
                    result = action(session)
                return result
            except IntegrityError:
                if attempt == 2:
                    raise
        raise AssertionError("unreachable")

    @staticmethod
    def _event(
        session: Session, project_id: str, source: str, event_id: str, *, lock: bool = False
    ) -> AgentSandboxUsageEvent | None:
        """Find an exact ledger key, locking it for the duration of a project write when requested."""
        query = sa.select(AgentSandboxUsageEvent).where(
            AgentSandboxUsageEvent.provider == "e2b",
            AgentSandboxUsageEvent.provider_project_id == project_id,
            AgentSandboxUsageEvent.source == source,
            AgentSandboxUsageEvent.source_event_id == event_id,
        )
        return session.scalar(query.with_for_update() if lock else query)

    @staticmethod
    def _read_state(session: Session, project_id: str, start: datetime) -> SandboxUsageState:
        """Project checkpoint and diagnostic facts for the active project inside the session."""
        checkpoints = session.execute(
            sa.select(AgentSandboxUsageEvent.purpose, sa.func.max(AgentSandboxUsageEvent.occurred_at))
            .where(
                AgentSandboxUsageEvent.provider_project_id == project_id,
                AgentSandboxUsageEvent.source == "application",
                AgentSandboxUsageEvent.event_type == "collector_checkpoint",
                AgentSandboxUsageEvent.projection_status == "applied",
            )
            .group_by(AgentSandboxUsageEvent.purpose)
        ).all()
        ends = [end for _purpose, end in checkpoints if end is not None]
        full = [end for purpose, end in checkpoints if purpose == "full" and end is not None]
        event_scope = sa.and_(
            AgentSandboxUsageEvent.provider == "e2b",
            AgentSandboxUsageEvent.provider_project_id == project_id,
            sa.or_(
                AgentSandboxUsageEvent.source == "provider",
                AgentSandboxUsageEvent.event_type.in_(_COLLECTOR_EVENT_TYPES),
            ),
        )
        execution_scope = AgentSandboxExecution.provider_project_id == project_id
        diagnostics = SandboxUsageDiagnostics(
            unresolved_events=session.scalar(
                sa.select(sa.func.count())
                .select_from(AgentSandboxUsageEvent)
                .where(event_scope, AgentSandboxUsageEvent.projection_status.in_(["pending", "unresolved"]))
            )
            or 0,
            conflict_events=session.scalar(
                sa.select(sa.func.count())
                .select_from(AgentSandboxUsageEvent)
                .where(event_scope, AgentSandboxUsageEvent.projection_status == "conflict")
            )
            or 0,
            open_executions=session.scalar(
                sa.select(sa.func.count())
                .select_from(AgentSandboxExecution)
                .where(execution_scope, AgentSandboxExecution.state == "open")
            )
            or 0,
            unattributed_executions=session.scalar(
                sa.select(sa.func.count())
                .select_from(AgentSandboxExecution)
                .where(execution_scope, AgentSandboxExecution.attribution_status != "resolved")
            )
            or 0,
        )
        return SandboxUsageState(
            enabled=True,
            project_id=project_id,
            started_at=to_utc_iso(start),
            checkpoint_at=to_utc_iso(max(ends, default=None)),
            full_scan_at=to_utc_iso(max(full, default=None)),
            diagnostics=diagnostics,
        )

    def _ingest_one(self, session: Session, project_id: str, start: datetime, event: SandboxUsageEvent) -> str:
        """Record or reconcile one event under the project lock and classify its delivery."""
        if event.source == "provider":
            canonical = _provider_values(event, project_id)
            begun = parse_usage_timestamp(canonical["started_at"])
            occurred = parse_usage_timestamp(canonical["timestamp"])
            if (begun is not None and begun < start) or (begun is None and occurred is not None and occurred < start):
                previous = self._event(session, project_id, "provider", event.id)
                physical = (
                    session.scalar(
                        sa.select(AgentSandboxExecution).where(
                            AgentSandboxExecution.provider_project_id == project_id,
                            AgentSandboxExecution.provider_execution_id == canonical["execution_id"],
                        )
                    )
                    if canonical["execution_id"]
                    else None
                )
                # New old executions are excluded; corrections to known facts
                # must still go through conflict detection and preserve evidence.
                if physical is None and previous is None:
                    return "ignored"
                if physical is None or physical.started_at is None:
                    if physical is not None:
                        session.delete(physical)
                    for pending in session.scalars(
                        sa.select(AgentSandboxUsageEvent).where(
                            AgentSandboxUsageEvent.provider_project_id == project_id,
                            AgentSandboxUsageEvent.source == "provider",
                            AgentSandboxUsageEvent.provider_execution_id == canonical["execution_id"],
                        )
                    ):
                        pending.projection_status = "applied"
                        pending.projection_error_code = "execution_predates_activation"
                    if previous is not None:
                        digest = _canonical_hash(canonical)
                        if not any(version.get("hash") == digest for version in previous.payload_versions):
                            previous.payload_versions = [
                                *previous.payload_versions,
                                {
                                    "hash": digest,
                                    "payload": event.payload,
                                    "received_at": to_utc_iso(self._now()),
                                },
                            ]
                        previous.resolution = {**previous.resolution, "scope": "excluded_before_activation"}
                    return "ignored"
        else:
            collector = _collector_values(event, start, self._now())
            if collector is None:
                return "ignored"
            canonical, occurred = collector
        digest = _canonical_hash(canonical)
        row = self._event(session, project_id, event.source, event.id)
        if row is not None:
            if row.canonical_hash == digest:
                if event.source == "provider" and row.projection_status != "conflict":
                    self._project_provider(session, row, canonical, start)
                return "duplicates"
            versions = list(row.payload_versions or [])
            if not any(version.get("hash") == digest for version in versions):
                versions.append({"hash": digest, "payload": event.payload, "received_at": to_utc_iso(self._now())})
                row.payload_versions = versions
            old = _mapping(row.resolution.get("canonical"))
            # Attribution labels are optional. A bad/changed label must not
            # invalidate otherwise identical provider-measured runtime.
            merged = (
                enrich_usage(
                    {key: value for key, value in old.items() if key != "metadata"},
                    {key: value for key, value in canonical.items() if key != "metadata"},
                )
                if old and event.source == "provider"
                else None
            )
            if merged is not None:
                merged["metadata"] = canonical.get("metadata") or old.get("metadata", {})
            if merged is None or row.projection_status == "conflict":
                self._conflict(session, row, "event_content_conflict")
                return "conflicts"
            if merged == old:
                return "duplicates"
            canonical = merged
            row.resolution = {"canonical": canonical}
            row.canonical_hash = _canonical_hash(canonical)
        else:
            row = AgentSandboxUsageEvent(
                provider="e2b",
                provider_project_id=project_id,
                source=event.source,
                source_event_id=event.id,
                event_type=event.type,
                sandbox_id=event.sandbox_id,
                provider_execution_id=event.execution_id,
                occurred_at=occurred,
                payload=event.payload,
                canonical_hash=digest,
                resolution={"canonical": canonical},
            )
            session.add(row)
            session.flush()
        if event.source == "provider":
            self._project_provider(session, row, canonical, start)
        else:
            row.projection_status = "applied"
            if event.type == "collector_checkpoint":
                row.occurred_at = parse_usage_timestamp(event.payload["window_end"])
                row.purpose = str(event.payload["mode"])
            elif event.type == "collector_retention_gap":
                row.projection_status = "unresolved"
                row.projection_error_code = "provider_retention_gap"
        row.processed_at = self._now()
        session.flush()
        return "conflicts" if row.projection_status == "conflict" else "accepted"

    @staticmethod
    def _verified_owner(session: Session, sandbox_id: str, metadata: dict[str, Any]) -> AgentWorkspaceBinding | None:
        """Resolve optional labels through the existing tenant-owned resource chain.

        Metadata alone is never ownership evidence. Retired rows are still valid
        historical associations until physical collection removes them.
        """
        binding_id = metadata.get("dify.binding_id")
        tenant_id = metadata.get("dify.tenant_id")
        if not isinstance(binding_id, str) or not isinstance(tenant_id, str):
            return None
        try:
            binding_id, tenant_id = str(UUID(binding_id)), str(UUID(tenant_id))
        except ValueError:
            return None
        binding = session.scalar(
            sa.select(AgentWorkspaceBinding)
            .join(
                AgentWorkspace,
                sa.and_(
                    AgentWorkspace.id == AgentWorkspaceBinding.workspace_id,
                    AgentWorkspace.tenant_id == AgentWorkspaceBinding.tenant_id,
                    AgentWorkspace.app_id == AgentWorkspaceBinding.app_id,
                ),
            )
            .join(
                App,
                sa.and_(
                    App.id == AgentWorkspaceBinding.app_id,
                    App.tenant_id == AgentWorkspaceBinding.tenant_id,
                ),
            )
            .join(
                Agent,
                sa.and_(
                    Agent.id == AgentWorkspaceBinding.agent_id,
                    Agent.tenant_id == AgentWorkspaceBinding.tenant_id,
                ),
            )
            .where(
                AgentWorkspaceBinding.id == binding_id,
                AgentWorkspaceBinding.tenant_id == tenant_id,
                AgentWorkspaceBinding.backend_binding_ref == sandbox_id,
                AgentWorkspace.backend_workspace_ref == sandbox_id,
            )
        )
        if binding is None:
            return None
        for key, expected in (
            ("dify.agent_id", binding.agent_id),
            ("dify.workspace_id", binding.workspace_id),
        ):
            supplied = metadata.get(key)
            if supplied is not None and supplied != expected:
                return None
        return binding

    @classmethod
    def _attribute_execution(cls, session: Session, execution: AgentSandboxExecution, metadata: dict[str, Any]) -> None:
        """Snapshot verified ownership once and flag later contradictory assignments."""
        owner = cls._verified_owner(session, execution.sandbox_id, metadata)
        if owner is None or execution.attribution_status == "conflict":
            # Existing snapshots survive missing/deleted business resources or
            # malformed labels. No fallback to unverified allocation metadata.
            return
        expected = (owner.tenant_id, owner.app_id, owner.agent_id, owner.id, owner.workspace_id)
        retained = (
            execution.tenant_id,
            execution.app_id,
            execution.agent_id,
            execution.binding_id,
            execution.workspace_id,
        )
        if execution.binding_id is not None:
            if retained != expected:
                execution.attribution_status = "conflict"
            return
        other_owner = session.scalar(
            sa.select(AgentSandboxExecution.id)
            .where(
                AgentSandboxExecution.provider == execution.provider,
                AgentSandboxExecution.provider_project_id == execution.provider_project_id,
                AgentSandboxExecution.sandbox_id == execution.sandbox_id,
                AgentSandboxExecution.attribution_status == "resolved",
                AgentSandboxExecution.binding_id != owner.id,
            )
            .limit(1)
        )
        if other_owner is not None:
            execution.attribution_status = "conflict"
            return
        execution.tenant_id, execution.app_id, execution.agent_id = owner.tenant_id, owner.app_id, owner.agent_id
        execution.binding_id, execution.workspace_id = owner.id, owner.workspace_id
        execution.attribution_status = "resolved"

    def _project_provider(
        self, session: Session, row: AgentSandboxUsageEvent, data: dict[str, Any], start: datetime
    ) -> None:
        """Apply verified provider facts to the execution ledger without replacing conflicting measurements."""
        row.sandbox_id = data["sandbox_id"]
        row.provider_execution_id = data["execution_id"]
        started_at = parse_usage_timestamp(data["started_at"])
        if data["version"] != "v2" or not row.sandbox_id or not row.provider_execution_id:
            row.projection_status = "unresolved"
            row.projection_error_code = "incomplete_provider_execution"
            return
        if started_at is not None and started_at < start:
            self._conflict(session, row, "execution_start_scope_conflict")
            return
        excluded = session.scalar(
            sa.select(AgentSandboxUsageEvent.id)
            .where(
                AgentSandboxUsageEvent.provider_project_id == row.provider_project_id,
                AgentSandboxUsageEvent.source == "provider",
                AgentSandboxUsageEvent.provider_execution_id == row.provider_execution_id,
                AgentSandboxUsageEvent.projection_error_code == "execution_predates_activation",
            )
            .limit(1)
        )
        if excluded is not None:
            if started_at is not None:
                self._conflict(session, row, "execution_start_scope_conflict")
            else:
                row.projection_status = "applied"
                row.projection_error_code = "execution_predates_activation"
            return
        execution = session.scalar(
            sa.select(AgentSandboxExecution).where(
                AgentSandboxExecution.provider == "e2b",
                AgentSandboxExecution.provider_project_id == row.provider_project_id,
                AgentSandboxExecution.provider_execution_id == row.provider_execution_id,
            )
        )
        if execution is None:
            execution = AgentSandboxExecution(
                provider="e2b",
                provider_project_id=row.provider_project_id,
                sandbox_id=row.sandbox_id,
                provider_execution_id=row.provider_execution_id,
                started_at=started_at,
                started_at_source="provider_execution" if started_at else None,
                started_at_precision_ms=1000 if started_at else None,
                state="open",
                quality="pending",
                attribution_status="unresolved",
            )
            session.add(execution)
            session.flush()
        if execution.sandbox_id != row.sandbox_id or (
            execution.started_at is not None and started_at is not None and execution.started_at != started_at
        ):
            self._conflict(session, row, "execution_identity_conflict", execution)
            return
        if started_at is not None and execution.started_at is None:
            execution.started_at = started_at
            execution.started_at_source = "provider_execution"
            execution.started_at_precision_ms = 1000
        self._attribute_execution(session, execution, _mapping(data["metadata"]))
        for field, previous in (
            ("template_id", execution.template_id),
            ("template_build_id", execution.template_build_id),
            ("vcpu_count", execution.vcpu_count),
            ("memory_mib", execution.memory_mib),
        ):
            value = data[field]
            if previous is not None and value is not None and previous != value:
                self._conflict(session, row, "execution_resources_conflict", execution)
                return
            if value is not None:
                setattr(execution, field, value)
        if row.event_type in _TERMINAL_TYPES:
            duration = data["duration_ms"]
            if (
                execution.metered_duration_ms is not None
                and duration is not None
                and execution.metered_duration_ms != duration
            ):
                self._conflict(session, row, "execution_duration_conflict", execution)
                return
            execution.state = "closed"
            if duration is not None:
                execution.metered_duration_ms = duration
            if execution.quality != "conflict" and all(
                value is not None
                for value in (
                    execution.metered_duration_ms,
                    execution.started_at,
                    execution.vcpu_count,
                    execution.memory_mib,
                )
            ):
                execution.quality = "metered"
                execution.measurement_source = "provider_execution"
            if execution.terminal_event_id is None:
                execution.terminal_event_id = row.id
                execution.terminal_event_at = row.occurred_at
                execution.close_reason = row.event_type.rsplit(".", 1)[-1]
        execution.last_reconciled_at = self._now()
        execution.revision += 1
        if execution.quality == "conflict":
            row.projection_status = "conflict"
            row.projection_error_code = "execution_conflict"
        elif execution.quality == "metered" or row.event_type in _NONTERMINAL_TYPES:
            row.projection_status = "applied"
            row.projection_error_code = None
        else:
            row.projection_status = "unresolved"
            row.projection_error_code = "incomplete_provider_execution"

    @staticmethod
    def _conflict(
        session: Session, row: AgentSandboxUsageEvent, code: str, execution: AgentSandboxExecution | None = None
    ) -> None:
        """Quarantine contradictory evidence while retaining its recorded facts."""
        row.projection_status = "conflict"
        row.projection_error_code = code
        if execution is None and row.provider_execution_id:
            execution = session.scalar(
                sa.select(AgentSandboxExecution).where(
                    AgentSandboxExecution.provider_project_id == row.provider_project_id,
                    AgentSandboxExecution.provider_execution_id == row.provider_execution_id,
                )
            )
        if execution:
            execution.quality = "conflict"
            execution.revision += 1
