"""Batch reads within the caller's Workflow or Snippet draft transaction."""

from collections.abc import Collection, Mapping

from sqlalchemy import and_, select, tuple_
from sqlalchemy.orm import Session

from core.agent.publish_visibility import workflow_callable_active_snapshot_filter
from models.agent import (
    Agent,
    AgentConfigSnapshot,
    AgentScope,
    AgentStatus,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import AgentSoulConfig
from models.workflow import Workflow


def load_workflow_agent_bindings(
    session: Session, *, workflow: Workflow, node_ids: set[str], refresh: bool
) -> dict[str, WorkflowAgentNodeBinding]:
    """Read only the requested nodes of the admitted Workflow version.

    The caller owns the session. Refresh cached jobs when copying a locked draft.
    Missing bindings are omitted so the caller can report errors in graph order.
    """
    if not node_ids:
        return {}

    bindings = session.scalars(
        select(WorkflowAgentNodeBinding)
        .where(
            WorkflowAgentNodeBinding.tenant_id == workflow.tenant_id,
            WorkflowAgentNodeBinding.app_id == workflow.app_id,
            WorkflowAgentNodeBinding.workflow_id == workflow.id,
            WorkflowAgentNodeBinding.workflow_version == workflow.version,
            WorkflowAgentNodeBinding.node_id.in_(node_ids),
        )
        .execution_options(populate_existing=refresh)
    )
    return {binding.node_id: binding for binding in bindings}


def load_binding_snapshot_ids(
    session: Session, *, tenant_id: str, bindings: Collection[WorkflowAgentNodeBinding]
) -> dict[str, str | None]:
    """Resolve native bindings from one tenant to snapshot IDs by node.

    Omit unavailable Agents, including roster Agents without a callable publication.
    An active inline Agent keeps its bound snapshot, which can be missing (None).
    Read scalar values so a later publish copy observes the current roster selection.
    """
    agent_ids = {binding.agent_id for binding in bindings if binding.agent_id is not None}
    if not agent_ids:
        return {}

    callable_roster = and_(Agent.scope == AgentScope.ROSTER, workflow_callable_active_snapshot_filter())
    agents = {
        agent_id: snapshot_id if is_callable else None
        for agent_id, snapshot_id, is_callable in session.execute(
            select(Agent.id, Agent.active_config_snapshot_id, callable_roster).where(
                Agent.tenant_id == tenant_id, Agent.id.in_(agent_ids), Agent.status == AgentStatus.ACTIVE
            )
        )
    }
    snapshot_ids: dict[str, str | None] = {}
    for binding in bindings:
        if binding.agent_id is not None and binding.agent_id in agents:
            if binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT:
                snapshot_ids[binding.node_id] = binding.current_snapshot_id
            elif (snapshot_id := agents[binding.agent_id]) is not None:
                snapshot_ids[binding.node_id] = snapshot_id
    return snapshot_ids


def load_binding_agent_souls(
    session: Session,
    *,
    tenant_id: str,
    bindings: Mapping[str, WorkflowAgentNodeBinding],
    snapshot_ids: Mapping[str, str | None],
) -> dict[tuple[str, str], AgentSoulConfig]:
    """Read each resolved Agent/snapshot pair once, omitting missing or foreign snapshots."""
    pairs = {
        (bindings[node_id].agent_id, snapshot_id)
        for node_id, snapshot_id in snapshot_ids.items()
        if snapshot_id is not None
    }
    if not pairs:
        return {}

    snapshots = session.scalars(
        select(AgentConfigSnapshot).where(
            AgentConfigSnapshot.tenant_id == tenant_id,
            tuple_(AgentConfigSnapshot.agent_id, AgentConfigSnapshot.id).in_(pairs),
        )
    )
    return {
        (snapshot.agent_id, snapshot.id): AgentSoulConfig.model_validate(snapshot.config_snapshot_dict)
        for snapshot in snapshots
    }
