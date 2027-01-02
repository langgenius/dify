"""Direct Call agents usage shared by native and External Agent reads."""

import logging
from collections.abc import Sequence, Set
from typing import Any

from pydantic import OnErrorOmit, TypeAdapter, ValidationError
from sqlalchemy import JSON, cast, select, type_coerce
from sqlalchemy.orm import InstrumentedAttribute, Session

from core.agent.publish_visibility import workflow_callable_active_snapshot_filter
from libs.helper import to_timestamp
from models.agent import Agent, AgentConfigDraft, AgentConfigDraftType, AgentConfigSnapshot, AgentKind
from models.agent_config_entities import AgentCallCandidateKind, AgentCallCandidateRef
from models.enums import AppStatus
from models.model import App, AppMode
from repositories.agent.agent_app_queries import active_app_backed_agent_filter
from services.agent.agent_app_contracts import AgentAppReference

logger = logging.getLogger(__name__)
_CALL_AGENTS = TypeAdapter(list[OnErrorOmit[AgentCallCandidateRef]])


def _stored_candidates(value: object) -> list[AgentCallCandidateRef]:
    """Keep valid siblings in a damaged list without logging any snapshot content."""
    if value is None:
        return []
    try:
        candidates = _CALL_AGENTS.validate_python(value)
    except ValidationError:
        logger.warning("Invalid stored Call agents list")
        return []
    if isinstance(value, list) and len(candidates) != len(value):
        logger.warning("Ignored malformed stored Call agents references")
    return candidates


def _candidates(session: Session, column: InstrumentedAttribute[Any]):
    """Project only the candidate array from validated TEXT-backed JSON.

    PostgreSQL needs an explicit JSON operand. SQLite's CAST AS JSON coerces
    nonnumeric text to zero, so use the dialect's JSON extraction instead.
    """
    document = cast(column, JSON) if session.get_bind().dialect.name == "postgresql" else type_coerce(column, JSON)
    return document["call_agents"]


def load_calling_apps(
    session: Session,
    *,
    tenant_id: str,
    agent_ids: Sequence[str],
    kind: AgentCallCandidateKind = AgentCallCandidateKind.DIFY,
    accessible_agent_ids: Set[str] | None = None,
    app_ids: Set[str] | None = None,
) -> dict[str, list[AgentAppReference]]:
    """Read visible public Apps in one batch, independent of the size of the target page.

    Only direct references in the shared draft or active published snapshot
    count. The two one-to-one joins cannot multiply a caller's rows. Neither
    private builds, historical snapshots nor runtime backing Apps participate.
    """
    if (
        not agent_ids
        or (accessible_agent_ids is not None and not accessible_agent_ids)
        or (app_ids is not None and not app_ids)
    ):
        return {}
    targets = set(agent_ids)
    stmt = (
        select(
            Agent.id,
            App.id,
            App.name,
            App.icon_type,
            App.icon,
            App.icon_background,
            App.updated_at,
            _candidates(session, AgentConfigDraft.config_snapshot),
            _candidates(session, AgentConfigSnapshot.config_snapshot),
        )
        .select_from(Agent)
        .join(App, (App.id == Agent.app_id) & (App.tenant_id == Agent.tenant_id))
        .outerjoin(
            AgentConfigDraft,
            (AgentConfigDraft.agent_id == Agent.id)
            & (AgentConfigDraft.tenant_id == Agent.tenant_id)
            & (AgentConfigDraft.draft_type == AgentConfigDraftType.DRAFT)
            & (AgentConfigDraft.draft_owner_key == "")
            & AgentConfigDraft.account_id.is_(None),
        )
        .outerjoin(
            AgentConfigSnapshot,
            (AgentConfigSnapshot.id == Agent.active_config_snapshot_id)
            & (AgentConfigSnapshot.agent_id == Agent.id)
            & (AgentConfigSnapshot.tenant_id == Agent.tenant_id)
            & workflow_callable_active_snapshot_filter(),
        )
        .where(
            active_app_backed_agent_filter(tenant_id),
            Agent.agent_kind == AgentKind.DIFY_AGENT,
            App.mode == AppMode.AGENT,
            App.status == AppStatus.NORMAL,
        )
        .execution_options(yield_per=250)
    )
    if accessible_agent_ids is not None:
        stmt = stmt.where(Agent.id.in_(accessible_agent_ids))
    if app_ids is not None:
        stmt = stmt.where(App.id.in_(app_ids))

    grouped: dict[str, dict[str, AgentAppReference]] = {}
    own_apps: dict[str, str] = {}
    for parent, app_id, name, icon_type, icon, background, updated, draft, published in session.execute(stmt):
        if parent in targets:
            own_apps[parent] = app_id
        matching = {
            item.agent_id
            for refs in (draft, published)
            for item in _stored_candidates(refs)
            if item.kind == kind and item.agent_id in targets
        }
        for target in matching - {parent}:
            callers = grouped.setdefault(target, {})
            if app_id not in callers or parent < callers[app_id]["agent_id"]:
                callers[app_id] = AgentAppReference(
                    agent_id=parent,
                    app_id=app_id,
                    app_name=name,
                    app_icon_type=str(icon_type) if icon_type else None,
                    app_icon=icon,
                    app_icon_background=background,
                    app_updated_at=to_timestamp(updated),
                )
    result: dict[str, list[AgentAppReference]] = {}
    for target, callers in grouped.items():
        if target in own_apps:
            callers.pop(own_apps[target], None)
        if callers:
            result[target] = sorted(callers.values(), key=lambda app: (-(app["app_updated_at"] or 0), app["app_id"]))
    return result
