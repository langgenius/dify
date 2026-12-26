import pytest
from dify_agent.protocol import CreateExecutionBindingRequest, CreateExecutionBindingResponse
from sqlalchemy.orm import Session

from core.agent.workspace import AgentWorkspaceBindingGenerationMismatchError
from models.agent import (
    Agent,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentConfigVersionKind,
    AgentHomeSnapshot,
    AgentScope,
    AgentSource,
    AgentStatus,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceBinding,
    AgentWorkspaceOwnerType,
)
from models.agent_config_entities import AgentSoulConfig
from models.enums import AppStatus
from models.model import AppMode
from repositories.agent.agent_evaluation_target_repository import AgentEvaluationTargetRepository
from services.agent.evaluation_target_service import AgentEvaluationTargetService, ResolvedAgentEvaluationTarget
from services.agent.workspace_binding_store import CreatedWorkspaceBinding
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

    store = AgentEvaluationTargetRepository(session=sqlite_session)
    with pytest.raises(ValueError, match="published configuration"):
        AgentEvaluationTargetService.resolve_active_snapshot(
            store=store,
            tenant_id="tenant-1",
            agent_id="agent-1",
        )


def test_resolve_active_snapshot_accepts_publish_visible_agent_and_rejects_invalid_states(
    sqlite_session: Session,
) -> None:
    """Unpinned resolution succeeds for a publish-visible active Agent and rejects missing prerequisites."""
    store = AgentEvaluationTargetRepository(session=sqlite_session)

    with pytest.raises(ValueError, match="Agent evaluation target not found"):
        AgentEvaluationTargetService.resolve_active_snapshot(
            store=store,
            tenant_id="tenant-1",
            agent_id="missing-agent",
        )

    agent = Agent(
        id="agent-published",
        tenant_id="tenant-1",
        name="Published Agent",
        app_id="app-published",
        active_config_snapshot_id="snapshot-published",
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        status=AgentStatus.ACTIVE,
    )
    revision = AgentConfigRevision(
        id="rev-1",
        tenant_id="tenant-1",
        agent_id=agent.id,
        current_snapshot_id="snapshot-published",
        revision=1,
        operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
    )
    sqlite_session.add_all([agent, revision])
    sqlite_session.flush()

    with pytest.raises(ValueError, match="Pinned Agent configuration snapshot-published no longer exists"):
        AgentEvaluationTargetService.resolve_active_snapshot(
            store=store,
            tenant_id="tenant-1",
            agent_id=agent.id,
        )

    snapshot = AgentConfigSnapshot(
        id="snapshot-published",
        tenant_id="tenant-1",
        agent_id=agent.id,
        version=1,
        home_snapshot_id="home-1",
        config_snapshot={},
    )
    sqlite_session.add(snapshot)
    sqlite_session.flush()

    with pytest.raises(ValueError, match="runtime app is unavailable"):
        AgentEvaluationTargetService.resolve_active_snapshot(
            store=store,
            tenant_id="tenant-1",
            agent_id=agent.id,
        )

    app = make_app(app_id="app-published", tenant_id="tenant-1", mode=AppMode.AGENT)
    app.status = AppStatus.NORMAL
    sqlite_session.add(app)
    sqlite_session.flush()

    with pytest.raises(ValueError, match="must configure a model"):
        AgentEvaluationTargetService.resolve_active_snapshot(
            store=store,
            tenant_id="tenant-1",
            agent_id=agent.id,
        )

    snapshot.config_snapshot = _agent_soul_snapshot()
    sqlite_session.flush()

    resolved = AgentEvaluationTargetService.resolve_active_snapshot(
        store=store,
        tenant_id="tenant-1",
        agent_id=agent.id,
    )
    assert resolved.agent_id == agent.id
    assert resolved.agent_name == "Published Agent"
    assert resolved.app_id == app.id
    assert resolved.config_snapshot_id == snapshot.id
    assert resolved.home_snapshot_id == "home-1"
    assert resolved.agent_soul.model is not None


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
        store=AgentEvaluationTargetRepository(session=sqlite_session),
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
    sqlite_session: Session, binding_state: str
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

    result = AgentEvaluationTargetService.ensure_row_binding(
        store=AgentEvaluationTargetRepository(session=sqlite_session),
        allocate=allocate,
        target=target,
        tenant_id="tenant-1",
        run_item_id="row-1",
        binding_id=None if binding_state == "new" else "binding-1",
    )

    if binding_state == "matching":
        assert result == CreatedWorkspaceBinding(
            id=existing.id,
            workspace_id=existing.workspace_id,
            backend_binding_ref=existing.backend_binding_ref,
        )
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


def test_ensure_row_binding_raises_on_generation_mismatch_without_allocating(sqlite_session: Session) -> None:
    """An active row binding pinned to a different snapshot raises instead of silently reallocating."""
    target = ResolvedAgentEvaluationTarget(
        agent_id="agent-1",
        agent_name="Research Agent",
        app_id="app-1",
        config_snapshot_id="snapshot-2",
        home_snapshot_id="home-1",
        agent_soul=AgentSoulConfig(),
    )
    workspace = AgentWorkspace(
        id="workspace-1",
        tenant_id="tenant-1",
        app_id="app-1",
        owner_type=AgentWorkspaceOwnerType.EVALUATION_RUN_ITEM,
        owner_id="row-1",
        owner_scope_key="root",
        backend_workspace_ref="workspace-ref-1",
    )
    existing = AgentWorkspaceBinding(
        id="binding-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workspace_id=workspace.id,
        agent_id="agent-1",
        base_home_snapshot_id="home-1",
        agent_config_version_id="snapshot-1",
        agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
        backend_binding_ref="backend-1",
    )
    sqlite_session.add_all([workspace, existing])
    sqlite_session.flush()

    def unexpected_allocate(_request: CreateExecutionBindingRequest) -> CreateExecutionBindingResponse:
        pytest.fail("Generation mismatch must not allocate a replacement binding")

    with pytest.raises(AgentWorkspaceBindingGenerationMismatchError):
        AgentEvaluationTargetService.ensure_row_binding(
            store=AgentEvaluationTargetRepository(session=sqlite_session),
            allocate=unexpected_allocate,
            target=target,
            tenant_id="tenant-1",
            run_item_id="row-1",
            binding_id="binding-1",
        )


def test_get_checkpoint_binding_returns_detached_binding_within_tenant(sqlite_session: Session) -> None:
    """Checkpoint lookup returns a detached binding in the same tenant regardless of lifecycle status."""
    binding = AgentWorkspaceBinding(
        id="binding-retired",
        tenant_id="tenant-1",
        app_id="app-1",
        workspace_id="workspace-1",
        agent_id="agent-1",
        agent_config_version_id="snapshot-1",
        agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
        backend_binding_ref="backend-retired",
        status=AgentWorkingResourceStatus.RETIRED,
    )
    sqlite_session.add(binding)
    sqlite_session.flush()

    store = AgentEvaluationTargetRepository(session=sqlite_session)
    assert store.get_checkpoint_binding(tenant_id="tenant-1", binding_id="binding-retired") == CreatedWorkspaceBinding(
        id="binding-retired",
        workspace_id="workspace-1",
        backend_binding_ref="backend-retired",
    )
    assert store.get_checkpoint_binding(tenant_id="tenant-2", binding_id="binding-retired") is None
    assert store.get_checkpoint_binding(tenant_id="tenant-1", binding_id="missing") is None
