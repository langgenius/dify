"""Serialize Call dispatch under one workspace mutex and recover missed worker wakeups."""

from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, and_, func, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from libs.uuid_utils import uuidv7
from models.account import Tenant, TenantStatus
from models.agent_call import AgentCall, AgentCallParentRun
from services.agent_calls.contracts import CallStatus, TargetKind
from services.agent_calls.scheduling import (
    LOCAL_TARGETS,
    RECOVERY_GRACE,
    ROOT_CALL_LIMIT,
    TERMINAL_GRACE,
    DispatchLimits,
    ObservationLease,
)

_LIVE = (CallStatus.DISPATCHING.value, CallStatus.RUNNING.value)
_UNCERTAIN = (CallStatus.OUTCOME_UNKNOWN.value, CallStatus.STOP_UNCONFIRMED.value)
_OBSERVABLE = (CallStatus.RUNNING.value, *_UNCERTAIN)
_RECOVERY_BATCH = 64
_POLL_LEASE = timedelta(seconds=30)
_POLL_INTERVAL = timedelta(seconds=1)


def lock_workspace_dispatch(session: Session, tenant_id: str) -> bool:
    """Lock an existing workspace before every production admission and permit claim.

    The caller owns the transaction and keeps this lock through its capacity
    read and update. No network or policy work takes place under this lock.
    """
    workspace = session.scalar(
        select(Tenant.id).where(Tenant.id == tenant_id, Tenant.status == TenantStatus.NORMAL).with_for_update()
    )
    return workspace is not None


def root_can_admit(session: Session, parent: AgentCallParentRun) -> bool:
    """Apply the internal root attempt ceiling after acquiring the workspace mutex.

    Count completed Calls as attempts too, so successive descendants cannot
    avoid the ceiling by finishing their ancestors' earlier work.
    """
    count = session.scalar(
        select(func.count())
        .select_from(AgentCall)
        .where(AgentCall.tenant_id == parent.tenant_id, AgentCall.root_run_id == parent.root_run_id)
    )
    return count is not None and count < ROOT_CALL_LIMIT


def _parent_join() -> ColumnElement[bool]:
    return and_(
        AgentCallParentRun.id == AgentCall.parent_run_id,
        AgentCallParentRun.tenant_id == AgentCall.tenant_id,
        AgentCallParentRun.root_run_id == AgentCall.root_run_id,
    )


def _deadline() -> ColumnElement[datetime]:
    return func.coalesce(AgentCall.deadline_at, AgentCallParentRun.deadline_at)


def _occupied(now: datetime) -> tuple[ColumnElement[bool], ...]:
    # An ambiguous submission remains a potential execution through its budget
    # and stop grace. Only an authoritative terminal releases the slot sooner.
    return (
        AgentCall.dispatch_token.is_not(None),
        AgentCall.terminal_at.is_(None),
        AgentCall.status.in_((*_LIVE, *_UNCERTAIN)),
        _deadline() > now - TERMINAL_GRACE,
    )


def _older(call: AgentCall) -> ColumnElement[bool]:
    return or_(
        AgentCall.created_at < call.created_at,
        and_(AgentCall.created_at == call.created_at, AgentCall.id < call.id),
    )


def _earlier_queued_count(
    session: Session,
    call: AgentCall,
    limits: DispatchLimits,
    now: datetime,
    lane: ColumnElement[bool],
) -> int:
    count = session.scalar(
        select(func.count())
        .select_from(AgentCall)
        .join(AgentCallParentRun, _parent_join())
        .where(
            AgentCall.tenant_id == call.tenant_id,
            AgentCall.target_kind.in_(tuple(kind.value for kind in limits.runnable_kinds)),
            AgentCall.status == CallStatus.QUEUED.value,
            AgentCall.stop_requested_at.is_(None),
            AgentCallParentRun.closed_at.is_(None),
            AgentCallParentRun.output_sealed_at.is_(None),
            AgentCallParentRun.deadline_at > now,
            _deadline() > now,
            _older(call),
            lane,
        )
    )
    return int(count or 0)


def _has_earlier_queued(
    session: Session,
    call: AgentCall,
    limits: DispatchLimits,
    now: datetime,
    lane: ColumnElement[bool],
) -> bool:
    return _earlier_queued_count(session, call, limits, now, lane) > 0


def _can_borrow(
    session: Session, parent: AgentCallParentRun, call: AgentCall, limits: DispatchLimits, now: datetime
) -> bool:
    # Only the already-validated direct owning Call can sponsor a descendant.
    # A different worker cannot allocate a second sponsored slot to siblings.
    owner_id = parent.parent_call_id
    if owner_id is None or limits.concurrent_slots < 1:
        return False
    owner = session.scalar(
        select(AgentCall.id)
        .join(AgentCallParentRun, _parent_join())
        .where(
            AgentCall.id == owner_id,
            AgentCall.tenant_id == call.tenant_id,
            AgentCall.root_run_id == call.root_run_id,
            AgentCall.stop_requested_at.is_(None),
            AgentCall.status.in_(_LIVE),
            *_occupied(now),
        )
    )
    if owner is None:
        return False
    existing = session.scalar(
        select(AgentCall.id)
        .join(AgentCallParentRun, _parent_join())
        .where(
            AgentCall.tenant_id == call.tenant_id,
            AgentCall.root_run_id == call.root_run_id,
            AgentCall.capacity_parent_call_id == owner_id,
            *_occupied(now),
        )
        .limit(1)
    )
    return existing is None and not _has_earlier_queued(
        session, call, limits, now, AgentCallParentRun.parent_call_id == owner_id
    )


def acquire_dispatch_capacity(
    session: Session,
    parent: AgentCallParentRun,
    call: AgentCall,
    limits: DispatchLimits,
    now: datetime,
    *,
    submission_lease: timedelta,
    retry_interval: timedelta,
) -> bool:
    """Choose exactly one eligible lane before issuing the original durable permit.

    The workspace mutex and owning rows are already locked. Free slots follow
    durable admission order. At full capacity one direct descendant may borrow
    from its active owning Call, keeping nested waits from blocking unrelated
    roots or requiring a second primary slot. A busy Call remains queued.
    """
    occupied = session.scalar(
        select(func.count())
        .select_from(AgentCall)
        .join(AgentCallParentRun, _parent_join())
        .where(AgentCall.tenant_id == call.tenant_id, AgentCall.capacity_parent_call_id.is_(None), *_occupied(now))
    )
    primary = occupied is not None and occupied < limits.concurrent_slots
    if primary:
        assert occupied is not None
        available_slots = limits.concurrent_slots - occupied
        same_lane = (
            AgentCall.target_kind.in_(tuple(kind.value for kind in LOCAL_TARGETS))
            if call.target_kind in (TargetKind.DIFY.value, TargetKind.TEMPORARY.value)
            else AgentCall.target_kind == call.target_kind
        )
        granted = _earlier_queued_count(session, call, limits, now, same_lane) < available_slots
    else:
        granted = _can_borrow(session, parent, call, limits, now)
    if not granted:
        call.next_poll_at = now + retry_interval
        return False
    call.capacity_parent_call_id = None if primary else parent.parent_call_id
    call.dispatch_lease_until = now + submission_lease
    call.next_poll_at = None
    return True


class SqlAlchemyNativeCallScheduling:
    """Persist bounded database wakeup, lookup and observation timing for native Calls."""

    def __init__(
        self,
        sessions: sessionmaker[Session],
        *,
        submission_lease: timedelta,
        retry_interval: timedelta,
        target_kinds: frozenset[TargetKind] = LOCAL_TARGETS,
        observation_lease: timedelta = _POLL_LEASE,
        poll_interval: timedelta = _POLL_INTERVAL,
    ) -> None:
        self._sessions = sessions
        self._target_kinds = tuple(kind.value for kind in target_kinds)
        self._observation_lease = observation_lease
        self._poll_interval = poll_interval
        self._submission_lease = submission_lease
        self._retry_interval = retry_interval

    def due(self, now: datetime) -> tuple[str, ...]:
        """Find due work by durable attempt identity. The broker is only a wakeup mechanism."""
        with self._sessions() as session:
            rows = session.scalars(
                select(AgentCall.id)
                .join(AgentCallParentRun, _parent_join())
                .where(
                    AgentCall.target_kind.in_(self._target_kinds),
                    AgentCall.terminal_at.is_(None),
                    or_(AgentCall.next_poll_at.is_(None), AgentCall.next_poll_at <= now),
                    or_(
                        AgentCall.status == CallStatus.QUEUED.value,
                        and_(
                            AgentCall.status.in_(_OBSERVABLE),
                            AgentCall.execution_ref.is_not(None),
                            or_(AgentCall.status == CallStatus.RUNNING.value, _deadline() >= now - RECOVERY_GRACE),
                        ),
                        and_(
                            AgentCall.execution_ref.is_(None),
                            AgentCall.status.in_((CallStatus.DISPATCHING.value, *_UNCERTAIN)),
                            self._submission_due(now),
                            or_(
                                AgentCall.status == CallStatus.DISPATCHING.value,
                                _deadline() >= now - RECOVERY_GRACE,
                                and_(
                                    AgentCall.status == CallStatus.OUTCOME_UNKNOWN.value,
                                    AgentCall.stop_requested_at.is_(None),
                                    _deadline() <= now,
                                ),
                            ),
                        ),
                    ),
                )
                .order_by(
                    func.coalesce(AgentCall.next_poll_at, AgentCall.created_at), AgentCall.created_at, AgentCall.id
                )
                .limit(_RECOVERY_BATCH)
            ).all()
            return tuple(rows)

    def _submission_due(self, now: datetime) -> ColumnElement[bool]:
        return or_(
            AgentCall.dispatch_lease_until <= now,
            and_(AgentCall.dispatch_lease_until.is_(None), AgentCall.created_at <= now - self._submission_lease),
            AgentCall.status.in_(_UNCERTAIN),
        )

    def reserve_submission_lookup(self, call_id: str, now: datetime) -> bool:
        """Pace read-only lookup after lease expiry or explicit submission uncertainty."""
        with self._sessions.begin() as session:
            call = self._ready_call(
                session,
                call_id,
                now,
                AgentCall.execution_ref.is_(None),
                AgentCall.status.in_((CallStatus.DISPATCHING.value, *_UNCERTAIN)),
                self._submission_due(now),
            )
            if call is None:
                return False
            needs_deadline_stop = call.status == CallStatus.OUTCOME_UNKNOWN and call.stop_requested_at is None
            if (
                call.status != CallStatus.DISPATCHING
                and not needs_deadline_stop
                and self._recovery_has_ended(session, call, now)
            ):
                return False
            call.next_poll_at = now + self._retry_interval
            return True

    def claim_observation(self, call_id: str, now: datetime) -> ObservationLease | None:
        """Recover one known Run page even after a worker dies with a broker delivery."""
        with self._sessions.begin() as session:
            call = self._ready_call(
                session,
                call_id,
                now,
                AgentCall.status.in_(_OBSERVABLE),
                AgentCall.execution_ref.is_not(None),
            )
            if call is None:
                return None
            if call.status != CallStatus.RUNNING and self._recovery_has_ended(session, call, now):
                return None
            token = str(uuidv7())
            call.poll_token = token
            call.next_poll_at = now + self._observation_lease
            return ObservationLease(call.id, token, call.event_cursor or "0-0", call.cancel_dispatched_at is not None)

    def finish_observation(
        self, lease: ObservationLease, now: datetime, *, cursor: str, retry_immediately: bool
    ) -> None:
        """Advance only the current observer's cursor and release its short reservation."""
        delay = self._poll_interval if retry_immediately else self._retry_interval
        with self._sessions.begin() as session:
            session.execute(
                update(AgentCall)
                .where(AgentCall.id == lease.call_id, AgentCall.poll_token == lease.token)
                .values(poll_token=None, event_cursor=cursor, next_poll_at=now + delay)
            )

    def _ready_call(
        self, session: Session, call_id: str, now: datetime, *states: ColumnElement[bool]
    ) -> AgentCall | None:
        return session.scalar(
            select(AgentCall)
            .where(
                AgentCall.id == call_id,
                AgentCall.target_kind.in_(self._target_kinds),
                AgentCall.dispatch_token.is_not(None),
                AgentCall.terminal_at.is_(None),
                or_(AgentCall.next_poll_at.is_(None), AgentCall.next_poll_at <= now),
                *states,
            )
            .with_for_update()
        )

    @staticmethod
    def _recovery_has_ended(session: Session, call: AgentCall, now: datetime) -> bool:
        deadline = call.deadline_at or session.scalar(
            select(AgentCallParentRun.deadline_at).where(
                AgentCallParentRun.id == call.parent_run_id, AgentCallParentRun.tenant_id == call.tenant_id
            )
        )
        return deadline is None or deadline < now - RECOVERY_GRACE
