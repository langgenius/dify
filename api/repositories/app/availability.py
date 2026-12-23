"""Availability predicates for a resource that has already been identified.

These checks do not grant access, determine publication or change settings. A
Roster Agent owns its quota state even when its runtime App is still normal.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, aliased, scoped_session
from sqlalchemy.sql.elements import ColumnElement

from core.agent.publish_visibility import workflow_callable_active_snapshot_filter
from core.db.session_factory import session_factory
from libs.uuid_utils import canonical_uuid_or_none, canonical_uuid_strings
from models.agent import Agent, AgentKind, AgentScope, AgentStatus
from models.enums import AppStatus
from models.model import App, AppMode
from models.tools import WorkflowToolProvider


def agent_quota_disabled() -> ColumnElement[bool]:
    """For an Agent query, match a disabled Roster Agent or a disabled inline owner."""
    parent = aliased(App)
    parent_disabled = (
        select(parent.id)
        .where(parent.tenant_id == Agent.tenant_id, parent.id == Agent.app_id, parent.status == AppStatus.DISABLED)
        .correlate(Agent)
        .exists()
    )
    return or_(
        and_(
            Agent.scope == AgentScope.ROSTER,
            Agent.agent_kind != AgentKind.EXTERNAL_A2A,
            Agent.status == AgentStatus.DISABLED,
        ),
        and_(Agent.scope == AgentScope.WORKFLOW_ONLY, parent_disabled),
    )


def available_agent_binding() -> ColumnElement[bool]:
    """For an App query, exclude runtime Apps whose owning resource is quota-disabled."""
    blocked = (
        select(Agent.id)
        .where(
            Agent.tenant_id == App.tenant_id,
            or_(Agent.app_id == App.id, Agent.backing_app_id == App.id),
            agent_quota_disabled(),
        )
        .correlate(App)
        .exists()
    )
    return or_(App.mode != AppMode.AGENT, ~blocked)


def available_app() -> ColumnElement[bool]:
    """For an App query, admit only a normal App with an available quota owner."""
    return and_(App.status == AppStatus.NORMAL, available_agent_binding())


def app_quota_disabled() -> ColumnElement[bool]:
    """For an App query, match explicit quota locking without classifying other invisible Apps."""
    return or_(App.status == AppStatus.DISABLED, ~available_agent_binding())


class AppAvailabilityStatus(StrEnum):
    """Availability classification for a persisted App execution target."""

    AVAILABLE = "available"
    DISABLED = "disabled"
    MISSING = "missing"


def classify_app_row_availability_in_session(
    session: Session | scoped_session,
    *,
    tenant_id: str,
    app_id: str,
    status: str | AppStatus,
    mode: str | AppMode,
) -> AppAvailabilityStatus:
    """Classify availability for a freshly read or locked App row in the caller's session.

    Preconditions: ``session`` is an open SQLAlchemy session and ``status`` / ``mode``
    came from the current transaction's read of ``(tenant_id, app_id)``.
    Postconditions: returns ``AppAvailabilityStatus.AVAILABLE`` only when the App is ``normal``
    and any owning Agent is active, ``AppAvailabilityStatus.DISABLED`` when explicitly
    quota-locked, and ``AppAvailabilityStatus.MISSING`` otherwise without mutating state.
    """
    if status == AppStatus.DISABLED:
        return AppAvailabilityStatus.DISABLED
    if status != AppStatus.NORMAL:
        return AppAvailabilityStatus.MISSING
    if mode != AppMode.AGENT:
        return AppAvailabilityStatus.AVAILABLE
    target_id = canonical_uuid_or_none(app_id)
    if target_id is None:
        return AppAvailabilityStatus.MISSING
    is_agent_disabled = (
        session.scalar(
            select(App.id).where(App.tenant_id == tenant_id, App.id == target_id, ~available_agent_binding())
        )
        is not None
    )
    return AppAvailabilityStatus.DISABLED if is_agent_disabled else AppAvailabilityStatus.AVAILABLE


def app_availability_status_in_session(
    session: Session | scoped_session, *, tenant_id: str, app_id: str
) -> AppAvailabilityStatus:
    """Classify a persisted execution target's availability inside the caller's session.

    Preconditions: ``session`` is an open SQLAlchemy session; ``tenant_id`` and ``app_id``
    identify the candidate execution target.
    Postconditions: returns ``AppAvailabilityStatus.AVAILABLE`` only when the App is ``normal``
    and any owning Agent is active, ``AppAvailabilityStatus.DISABLED`` when explicitly
    quota-locked, and ``AppAvailabilityStatus.MISSING`` otherwise without mutating state.
    """
    target_id = canonical_uuid_or_none(app_id)
    if target_id is None:
        return AppAvailabilityStatus.MISSING
    row = session.execute(
        select(App.status, App.mode).where(App.tenant_id == tenant_id, App.id == target_id)
    ).one_or_none()
    if row is None:
        return AppAvailabilityStatus.MISSING
    status, mode = row
    return classify_app_row_availability_in_session(
        session,
        tenant_id=tenant_id,
        app_id=app_id,
        status=status,
        mode=mode,
    )


def app_availability_status(
    tenant_id: str, app_id: str, *, sessions: Callable[[], Session] = session_factory.create_session
) -> AppAvailabilityStatus:
    """Classify a persisted execution target's availability without leaking internal details."""
    target_id = canonical_uuid_or_none(app_id)
    if target_id is None:
        return AppAvailabilityStatus.MISSING
    with sessions() as session:
        return app_availability_status_in_session(session, tenant_id=tenant_id, app_id=target_id)


def is_app_available(
    tenant_id: str, app_id: str, *, sessions: Callable[[], Session] = session_factory.create_session
) -> bool:
    """Recheck a persisted execution target in a short read, even if the caller holds an old ORM row."""
    return app_availability_status(tenant_id, app_id, sessions=sessions) == "available"


def app_allows_use(session: Session | scoped_session, app: App) -> bool:
    """For a freshly loaded App, check its current quota owner without mutating either row."""
    return (
        classify_app_row_availability_in_session(
            session,
            tenant_id=app.tenant_id,
            app_id=app.id,
            status=app.status,
            mode=app.mode,
        )
        == AppAvailabilityStatus.AVAILABLE
    )


def find_disabled_workflow_tool_provider_ids(
    session: Session,
    *,
    tenant_id: str,
    provider_ids: Sequence[str],
) -> set[str]:
    """Only a real provider can be disabled. Leave unresolved references in the draft for tool validation."""
    ids = canonical_uuid_strings(provider_ids)
    if not ids:
        return set()
    return set(
        session.scalars(
            select(WorkflowToolProvider.id)
            .join(App, App.id == WorkflowToolProvider.app_id)
            .where(
                WorkflowToolProvider.tenant_id == tenant_id,
                WorkflowToolProvider.id.in_(ids),
                App.tenant_id == tenant_id,
                app_quota_disabled(),
            )
        ).all()
    )


DependencyAvailabilityStatus = AppAvailabilityStatus


@dataclass(frozen=True, slots=True)
class DependencyAvailabilityRecord:
    """Resolved live availability metadata for one referenced dependency."""

    app_id: str | None
    name: str | None
    status: DependencyAvailabilityStatus


def load_workflow_tool_availability(
    session: Session,
    *,
    tenant_id: str,
    provider_ids: Sequence[str],
) -> dict[str, DependencyAvailabilityRecord]:
    """Batch-load live availability for workflow tool providers in the tenant."""
    ids = canonical_uuid_strings(provider_ids)
    if not ids:
        return {}
    rows = session.execute(
        select(
            WorkflowToolProvider.id,
            WorkflowToolProvider.label,
            WorkflowToolProvider.app_id,
            App.id,
            available_app(),
            app_quota_disabled(),
        )
        .outerjoin(App, and_(App.id == WorkflowToolProvider.app_id, App.tenant_id == tenant_id))
        .where(WorkflowToolProvider.tenant_id == tenant_id, WorkflowToolProvider.id.in_(ids))
    ).all()
    records: dict[str, DependencyAvailabilityRecord] = {}
    for provider_id, label, provider_app_id, existing_app_id, is_available, is_disabled in rows:
        if existing_app_id is None:
            status: DependencyAvailabilityStatus = AppAvailabilityStatus.MISSING
            resolved_app_id: str | None = None
        elif is_available:
            status = AppAvailabilityStatus.AVAILABLE
            resolved_app_id = provider_app_id
        elif is_disabled:
            status = AppAvailabilityStatus.DISABLED
            resolved_app_id = provider_app_id
        else:
            status = AppAvailabilityStatus.MISSING
            resolved_app_id = provider_app_id
        records[provider_id] = DependencyAvailabilityRecord(
            app_id=resolved_app_id,
            name=label,
            status=status,
        )
    return records


def load_roster_agent_availability(
    session: Session,
    *,
    tenant_id: str,
    agent_ids: Sequence[str],
) -> dict[str, DependencyAvailabilityRecord]:
    """Batch-load live availability for Roster Agents in the tenant."""
    ids = canonical_uuid_strings(agent_ids)
    if not ids:
        return {}
    rows = session.execute(
        select(
            Agent.id,
            Agent.name,
            Agent.app_id,
            Agent.status,
            agent_quota_disabled(),
            workflow_callable_active_snapshot_filter(),
        ).where(
            Agent.tenant_id == tenant_id,
            Agent.id.in_(ids),
            Agent.scope == AgentScope.ROSTER,
        )
    ).all()
    records: dict[str, DependencyAvailabilityRecord] = {}
    for agent_id, name, app_id, agent_status, is_disabled, is_callable in rows:
        if is_disabled:
            status: DependencyAvailabilityStatus = AppAvailabilityStatus.DISABLED
        elif agent_status == AgentStatus.ARCHIVED or not is_callable:
            status = AppAvailabilityStatus.MISSING
        else:
            status = AppAvailabilityStatus.AVAILABLE
        records[agent_id] = DependencyAvailabilityRecord(
            app_id=app_id,
            name=name,
            status=status,
        )
    return records
