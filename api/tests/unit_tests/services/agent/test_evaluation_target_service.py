import pytest
from dify_agent.protocol import CreateExecutionBindingRequest, CreateExecutionBindingResponse
from sqlalchemy.orm import Session

from models.agent import (
    Agent,
    AgentConfigSnapshot,
    AgentConfigVersionKind,
    AgentHomeSnapshot,
    AgentScope,
    AgentSource,
    AgentWorkspace,
    AgentWorkspaceBinding,
    AgentWorkspaceOwnerType,
)
from models.agent_config_entities import AgentSoulConfig
from models.model import AppMode
from services.agent import evaluation_target_service
from services.agent.evaluation_target_service import AgentEvaluationTargetService, ResolvedAgentEvaluationTarget
from tests.helpers.unit.model_factories import make_app


def _agent_soul_snapshot() -> dict[str, object]:
    return {
        "model": {
            "plugin_id": "langgenius/openai",
            "model_provider": "langgenius/openai/openai",
            "model": "gpt-4o-mini",
        }
    }


def test_resolve_active_snapshot_requires_a_published_agent(sqlite_session: Session) -> None:
    """An App-backed Agent without a publish-visible revision cannot start a new evaluation."""
    agent = Agent(
        id="agent-1",
        tenant_id="tenant-1",
        name="Research Agent",
        app_id="app-1",
        active_config_snapshot_id="snapshot-1",
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
    )
    sqlite_session.add(agent)
    sqlite_session.flush()

    with pytest.raises(ValueError, match="published configuration"):
        AgentEvaluationTargetService.resolve_active_snapshot(
            session=sqlite_session,
            tenant_id="tenant-1",
            agent_id="agent-1",
        )


def test_resolve_pinned_snapshot_does_not_follow_a_later_publication(sqlite_session: Session) -> None:
    """A worker retry resolves its pinned snapshot even when the Agent's active ID changed."""
    agent = Agent(
        id="agent-1",
        tenant_id="tenant-1",
        name="Research Agent",
        app_id="app-1",
        active_config_snapshot_id="snapshot-new",
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
    )
    pinned_snapshot = AgentConfigSnapshot(
        id="snapshot-old",
        tenant_id="tenant-1",
        agent_id=agent.id,
        version=1,
        home_snapshot_id="home-old",
        config_snapshot=_agent_soul_snapshot(),
    )
    newer_snapshot = AgentConfigSnapshot(
        id="snapshot-new",
        tenant_id="tenant-1",
        agent_id=agent.id,
        version=2,
        config_snapshot=_agent_soul_snapshot(),
    )
    app = make_app(app_id="app-1", tenant_id="tenant-1", mode=AppMode.AGENT)
    sqlite_session.add_all([agent, pinned_snapshot, newer_snapshot, app])
    sqlite_session.flush()

    resolved = AgentEvaluationTargetService.resolve_active_snapshot(
        session=sqlite_session,
        tenant_id="tenant-1",
        agent_id="agent-1",
        snapshot_id="snapshot-old",
    )

    assert resolved.config_snapshot_id == "snapshot-old"
    assert resolved.home_snapshot_id == "home-old"
    assert resolved.agent_soul.model is not None
    assert resolved.app_id == app.id


@pytest.mark.parametrize("binding_state", ["matching", "wrong_agent", "missing", "new"])
def test_ensure_row_binding_reuses_only_a_matching_active_generation(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch, binding_state: str
) -> None:
    """Reuse a matching participant or stage an owned evaluation Binding after allocation."""
    target = ResolvedAgentEvaluationTarget(
        agent_id="agent-1",
        agent_name="Research Agent",
        app_id="app-1",
        config_snapshot_id="snapshot-1",
        home_snapshot_id="home-1",
        agent_soul=AgentSoulConfig(),
    )
    existing = AgentWorkspaceBinding(
        id="binding-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workspace_id="workspace-1",
        agent_id="agent-1" if binding_state != "wrong_agent" else "other-agent",
        base_home_snapshot_id=target.home_snapshot_id,
        agent_config_version_id="snapshot-1",
        agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
        backend_binding_ref="backend-1",
    )
    if binding_state != "missing":
        workspace = AgentWorkspace(
            id=existing.workspace_id,
            tenant_id=existing.tenant_id,
            app_id=existing.app_id,
            owner_type=AgentWorkspaceOwnerType.EVALUATION_RUN_ITEM,
            owner_id="row-1",
            owner_scope_key="root",
            backend_workspace_ref="workspace-ref-1",
        )
        sqlite_session.add_all([workspace, existing])
    sqlite_session.add(
        AgentHomeSnapshot(id="home-1", tenant_id="tenant-1", agent_id=target.agent_id, snapshot_ref="home-ref-1")
    )
    sqlite_session.flush()
    requests: list[CreateExecutionBindingRequest] = []

    def allocate(request: CreateExecutionBindingRequest) -> CreateExecutionBindingResponse:
        requests.append(request)
        return CreateExecutionBindingResponse(
            binding_ref="backend-2",
            workspace_ref=request.existing_workspace_ref or "workspace-ref-2",
        )

    monkeypatch.setattr(evaluation_target_service, "allocate_execution_binding", allocate)

    result = AgentEvaluationTargetService.ensure_row_binding(
        session=sqlite_session,
        target=target,
        tenant_id="tenant-1",
        run_item_id="row-1",
        binding_id=None if binding_state == "new" else "binding-1",
    )

    if binding_state == "matching":
        assert result is existing
        assert requests == []
    else:
        (request,) = requests
        assert request.binding_id == result.id
        assert result.id != existing.id
        assert result.backend_binding_ref == "backend-2"
        assert request.home_snapshot_ref == "home-ref-1"
        assert request.existing_workspace_ref == (None if binding_state == "missing" else "workspace-ref-1")

        sqlite_session.flush()
        created_binding = sqlite_session.get_one(AgentWorkspaceBinding, result.id)
        created_workspace = sqlite_session.get_one(AgentWorkspace, result.workspace_id)
        assert (created_workspace.tenant_id, created_workspace.app_id) == ("tenant-1", target.app_id)
        assert (created_workspace.owner_type, created_workspace.owner_id) == (
            AgentWorkspaceOwnerType.EVALUATION_RUN_ITEM,
            "row-1",
        )
        assert (created_binding.workspace_id, created_binding.agent_id) == (created_workspace.id, target.agent_id)
        assert created_binding.agent_config_version_id == target.config_snapshot_id
