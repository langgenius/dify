from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import timedelta
from functools import partial

import pytest
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, SessionTransaction, sessionmaker

from extensions.application_services.agent_retirement import WorkflowExecutionRetirement
from extensions.application_services.workflow import build_workflow_debug_recovery_service
from graphon.enums import WorkflowExecutionStatus
from libs.datetime_utils import naive_utc_now
from models.agent import (
    Agent,
    AgentConfigVersionKind,
    AgentHomeSnapshot,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceBinding,
    AgentWorkspaceOwnerType,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.enums import AppStatus, CreatorUserRole, CustomizeTokenStrategy, WorkflowRunTriggeredFrom
from models.model import App, AppMode, Site
from models.workflow import Workflow, WorkflowRun, WorkflowType
from repositories.agent.agent_workspace_repository import AgentResourceCollectionRepository
from repositories.agent.runtime_repository import WorkflowAgentExecutionRepository
from repositories.workflow.debug_reservation_repository import WorkflowDebugReservationRepository
from services.agent.retirement_service import WorkflowAgentRetirementService
from tests.unit_tests.workflow_execution import debug_lease, execution_binding, set_debug_deadline


@dataclass(frozen=True)
class _OrphanAggregateIds:
    agent_id: str
    app_id: str
    site_id: str
    home_id: str
    workspace_id: str
    binding_id: str


def _must_get[RowT](session: Session, model: type[RowT], row_id: str) -> RowT:
    row = session.get(model, row_id)
    assert row is not None, f"expected {model.__name__} row {row_id} to exist"
    return row


def _workflow_only_agent(*, agent_id: str = "agent-1", backing_app_id: str | None = None) -> Agent:
    return Agent(
        id=agent_id,
        tenant_id="tenant-1",
        name="Inline Agent",
        description="",
        role="",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.WORKFLOW_ONLY,
        source=AgentSource.WORKFLOW,
        status=AgentStatus.ACTIVE,
        backing_app_id=backing_app_id,
    )


def _seed_orphan_aggregate(
    session: Session,
    *,
    tenant_id: str = "tenant-1",
    suffix: str = "1",
    app_mode: AppMode = AppMode.AGENT,
    scope: AgentScope = AgentScope.WORKFLOW_ONLY,
) -> _OrphanAggregateIds:
    """Commit one complete unowned aggregate with unused ids in the supplied session.

    Return immutable ids that remain valid after retirement deletes the hidden App.
    """
    agent = Agent(
        id=f"agent-{suffix}",
        tenant_id=tenant_id,
        name=f"Inline Agent {suffix}",
        description="",
        role="",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=scope,
        source=AgentSource.WORKFLOW,
        status=AgentStatus.ACTIVE,
        backing_app_id=f"hidden-app-{suffix}",
    )
    app = App(
        id=f"hidden-app-{suffix}",
        tenant_id=tenant_id,
        name=f"Inline Agent runtime {suffix}",
        mode=app_mode,
        status=AppStatus.NORMAL,
        enable_site=True,
        enable_api=True,
    )
    site = Site(
        id=f"site-{suffix}",
        app_id=app.id,
        title=app.name,
        default_language="en-US",
        customize_token_strategy=CustomizeTokenStrategy.NOT_ALLOW,
    )
    home = AgentHomeSnapshot(
        id=f"home-{suffix}",
        tenant_id=tenant_id,
        agent_id=agent.id,
        snapshot_ref=f"home-ref-{suffix}",
        status=AgentWorkingResourceStatus.ACTIVE,
    )
    workspace = AgentWorkspace(
        id=f"workspace-{suffix}",
        tenant_id=tenant_id,
        app_id=app.id,
        owner_type=AgentWorkspaceOwnerType.CONVERSATION,
        owner_id=f"conversation-{suffix}",
        owner_scope_key="root",
        backend_workspace_ref=f"workspace-ref-{suffix}",
        status=AgentWorkingResourceStatus.ACTIVE,
        active_guard=1,
    )
    binding = AgentWorkspaceBinding(
        id=f"binding-{suffix}",
        tenant_id=tenant_id,
        app_id=app.id,
        workspace_id=workspace.id,
        agent_id=agent.id,
        base_home_snapshot_id=home.id,
        agent_config_version_id=f"config-{suffix}",
        agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
        backend_binding_ref=f"binding-ref-{suffix}",
        status=AgentWorkingResourceStatus.ACTIVE,
    )
    session.add_all([agent, app, site, home, workspace, binding])
    session.commit()
    # Return plain ids: the service commits (and may delete rows) in its own session,
    # so holding ORM instances here would raise on refresh after expire_all().
    return _OrphanAggregateIds(
        agent_id=agent.id,
        app_id=app.id,
        site_id=site.id,
        home_id=home.id,
        workspace_id=workspace.id,
        binding_id=binding.id,
    )


@dataclass(frozen=True)
class _AppCleanup:
    tenant_id: str
    app_id: str


@dataclass(frozen=True)
class _ResourceCollection:
    tenant_id: str
    workspace_ids: tuple[str, ...]
    binding_ids: tuple[str, ...]
    home_snapshot_ids: tuple[str, ...]
    purge_agent_ids: tuple[str, ...]


@dataclass
class _Publications:
    """Record attempts to publish cleanup in order, without running Celery tasks."""

    events: list[_AppCleanup | _ResourceCollection] = field(default_factory=list)
    app_cleanup_failures: dict[str, RuntimeError] = field(default_factory=dict)

    def publish_app_cleanup(self, *, tenant_id: str, app_id: str) -> None:
        """Record the hidden-App cleanup, failing once for a configured App."""
        self.events.append(_AppCleanup(tenant_id, app_id))
        if error := self.app_cleanup_failures.pop(app_id, None):
            raise error

    def collect_resources(
        self,
        *,
        tenant_id: str,
        workspace_ids: Iterable[str],
        binding_ids: Iterable[str],
        home_snapshot_ids: Iterable[str],
        purge_agent_ids: Iterable[str],
    ) -> None:
        """Record the collector payload, skipping empty batches like Celery enqueue."""
        publication = _ResourceCollection(
            tenant_id, tuple(workspace_ids), tuple(binding_ids), tuple(home_snapshot_ids), tuple(purge_agent_ids)
        )
        if any(
            (
                publication.workspace_ids,
                publication.binding_ids,
                publication.home_snapshot_ids,
                publication.purge_agent_ids,
            )
        ):
            self.events.append(publication)


@pytest.fixture
def publications() -> _Publications:
    """Capture post-commit publications from a single retirement service."""
    return _Publications()


@pytest.fixture
def retirement_service(
    sqlite_session_factory: sessionmaker[Session], publications: _Publications
) -> WorkflowAgentRetirementService:
    """Use an independent real SQLite transaction and explicit publisher boundaries."""
    return WorkflowAgentRetirementService(
        store=AgentResourceCollectionRepository(session_factory=sqlite_session_factory),
        publish_app_cleanup=publications.publish_app_cleanup,
        collect_resources=publications.collect_resources,
    )


def _cleanup_events(seeded: _OrphanAggregateIds) -> list[_AppCleanup | _ResourceCollection]:
    """Expect both task publications in order and a complete tenant-scoped collector payload."""
    return [
        _AppCleanup("tenant-1", seeded.app_id),
        _ResourceCollection(
            "tenant-1", (seeded.workspace_id,), (seeded.binding_id,), (seeded.home_id,), (seeded.agent_id,)
        ),
    ]


def _assert_aggregate_untouched(session: Session, seeded: _OrphanAggregateIds) -> None:
    """Given a committed aggregate, reload and assert that all its rows remain active."""
    session.expire_all()
    agent = session.get(Agent, seeded.agent_id)
    assert agent is not None
    assert agent.status is AgentStatus.ACTIVE
    assert agent.archived_by is None
    assert session.get(App, seeded.app_id) is not None
    assert session.get(Site, seeded.site_id) is not None
    assert _must_get(session, AgentWorkspace, seeded.workspace_id).status is AgentWorkingResourceStatus.ACTIVE
    assert _must_get(session, AgentWorkspaceBinding, seeded.binding_id).status is AgentWorkingResourceStatus.ACTIVE
    assert _must_get(session, AgentHomeSnapshot, seeded.home_id).status is AgentWorkingResourceStatus.ACTIVE


def test_db_phase_failure_persists_nothing_and_publishes_nothing(
    retirement_service: WorkflowAgentRetirementService,
    publications: _Publications,
    sqlite_session: Session,
) -> None:
    """C5: an error before commit leaves zero persisted changes and zero publications, and propagates.

    The database rejects the Home Snapshot update after Agent archival and Workspace
    retirement have started. All of those changes must roll back together.
    """
    seeded = _seed_orphan_aggregate(sqlite_session)
    sqlite_session.execute(
        text(
            "CREATE TRIGGER reject_home_snapshot_retirement BEFORE UPDATE ON agent_home_snapshots "
            "BEGIN SELECT RAISE(ABORT, 'home snapshot retirement blocked'); END"
        )
    )
    sqlite_session.commit()

    with pytest.raises(IntegrityError, match="home snapshot retirement blocked"):
        retirement_service.retire_unowned(
            tenant_id="tenant-1",
            agent_ids=[seeded.agent_id],
            account_id="account-1",
        )

    _assert_aggregate_untouched(sqlite_session, seeded)
    assert publications.events == []


@pytest.mark.parametrize(
    ("workflow_version", "pointer_to_owner", "mismatched_key", "expected_status"),
    [
        pytest.param(Workflow.VERSION_DRAFT, False, None, AgentStatus.ACTIVE, id="draft-owner"),
        pytest.param("current-version", True, None, AgentStatus.ACTIVE, id="current-published-owner"),
        pytest.param("historical-version", False, None, AgentStatus.ACTIVE, id="historical-published-owner"),
        pytest.param("v1", True, "tenant_id", AgentStatus.ARCHIVED, id="tenant-mismatch"),
        pytest.param("v1", True, "app_id", AgentStatus.ARCHIVED, id="app-mismatch"),
        pytest.param("v1", True, "workflow_id", AgentStatus.ARCHIVED, id="workflow-mismatch"),
        pytest.param("v1", True, "workflow_version", AgentStatus.ARCHIVED, id="version-mismatch"),
    ],
)
def test_retire_unowned_requires_an_exact_persisted_workflow_owner_key(
    retirement_service: WorkflowAgentRetirementService,
    publications: _Publications,
    sqlite_session: Session,
    workflow_version: str,
    pointer_to_owner: bool,
    mismatched_key: str | None,
    expected_status: AgentStatus,
) -> None:
    agent = _workflow_only_agent()
    app = App(
        id="app-1",
        tenant_id="tenant-1",
        name="Workflow",
        mode=AppMode.WORKFLOW,
        status=AppStatus.NORMAL,
        enable_site=True,
        enable_api=True,
    )
    workflow = Workflow.new(
        tenant_id="workflow-tenant" if mismatched_key == "tenant_id" else "tenant-1",
        app_id=app.id,
        type=WorkflowType.WORKFLOW.value,
        version=workflow_version,
        graph="{}",
        features="{}",
        created_by="account-1",
        environment_variables=[],
        conversation_variables=[],
        rag_pipeline_variables=[],
    )
    app.workflow_id = workflow.id if pointer_to_owner else "another-current-workflow"
    binding_key = {
        "tenant_id": "tenant-1",
        "app_id": workflow.app_id,
        "workflow_id": workflow.id,
        "workflow_version": workflow.version,
    }
    mismatched_values = {
        "app_id": "app-2",
        "workflow_id": "workflow-2",
        "workflow_version": "other-version",
    }
    if mismatched_key is not None and mismatched_key != "tenant_id":
        binding_key[mismatched_key] = mismatched_values[mismatched_key]
    binding = WorkflowAgentNodeBinding(
        tenant_id=binding_key["tenant_id"],
        app_id=binding_key["app_id"],
        workflow_id=binding_key["workflow_id"],
        workflow_version=binding_key["workflow_version"],
        node_id="agent-node",
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
        agent_id=agent.id,
        current_snapshot_id="config-1",
        node_job_config={},
    )
    sqlite_session.add_all([agent, app, workflow, binding])
    sqlite_session.commit()
    retirement_service.retire_unowned(
        tenant_id="tenant-1",
        agent_ids=[agent.id],
        account_id="account-1",
    )

    sqlite_session.expire_all()
    stored_agent = sqlite_session.get(Agent, agent.id)
    assert stored_agent is not None
    assert stored_agent.status is expected_status
    if expected_status is AgentStatus.ACTIVE:
        assert publications.events == []
    else:
        assert publications.events == [_ResourceCollection("tenant-1", (), (), (), (agent.id,))]


def test_retire_unowned_archives_orphan_and_retires_resources(
    retirement_service: WorkflowAgentRetirementService,
    publications: _Publications,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    seeded = _seed_orphan_aggregate(sqlite_session)

    committed: list[bool] = []

    def observe_commit(_session: Session) -> None:
        """Verify no cleanup tasks have been published when the ledger commits."""
        assert publications.events == []
        committed.append(True)

    event.listen(sqlite_session_factory, "after_commit", observe_commit)
    try:
        retirement_service.retire_unowned(
            tenant_id="tenant-1",
            agent_ids=[seeded.agent_id],
            account_id="account-1",
        )
    finally:
        event.remove(sqlite_session_factory, "after_commit", observe_commit)

    assert committed == [True]

    sqlite_session.expire_all()
    assert _must_get(sqlite_session, Agent, seeded.agent_id).status is AgentStatus.ARCHIVED
    assert sqlite_session.get(App, seeded.app_id) is None
    assert sqlite_session.get(Site, seeded.site_id) is None
    assert (
        _must_get(sqlite_session, AgentWorkspaceBinding, seeded.binding_id).status is AgentWorkingResourceStatus.RETIRED
    )
    assert _must_get(sqlite_session, AgentWorkspace, seeded.workspace_id).status is AgentWorkingResourceStatus.RETIRED
    assert _must_get(sqlite_session, AgentHomeSnapshot, seeded.home_id).status is AgentWorkingResourceStatus.RETIRED
    assert publications.events == _cleanup_events(seeded)


def test_retire_unowned_retires_binding_in_parent_workflow_workspace(
    retirement_service: WorkflowAgentRetirementService,
    publications: _Publications,
    sqlite_session: Session,
) -> None:
    """An orphan's binding in a shared Workflow App retires without retiring its active sibling."""
    seeded = _seed_orphan_aggregate(sqlite_session)
    parent_app = App(
        id="parent-workflow-app",
        tenant_id="tenant-1",
        name="Workflow",
        mode=AppMode.WORKFLOW,
        status=AppStatus.NORMAL,
        enable_site=False,
        enable_api=False,
    )
    agent = _must_get(sqlite_session, Agent, seeded.agent_id)
    agent.app_id = parent_app.id
    workspace = _must_get(sqlite_session, AgentWorkspace, seeded.workspace_id)
    workspace.app_id = parent_app.id
    workspace.owner_type = AgentWorkspaceOwnerType.WORKFLOW_RUN
    workspace.owner_id = "workflow-run-1"
    binding = _must_get(sqlite_session, AgentWorkspaceBinding, seeded.binding_id)
    binding.app_id = parent_app.id

    sibling = _workflow_only_agent(agent_id="sibling-agent")
    sibling.app_id = parent_app.id
    sibling_binding = AgentWorkspaceBinding(
        id="sibling-binding",
        tenant_id="tenant-1",
        app_id=parent_app.id,
        workspace_id=workspace.id,
        agent_id=sibling.id,
        agent_config_version_id="sibling-config",
        agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
        backend_binding_ref="sibling-binding-ref",
        status=AgentWorkingResourceStatus.ACTIVE,
    )
    sqlite_session.add_all([parent_app, sibling, sibling_binding])
    sqlite_session.commit()

    retirement_service.retire_unowned(
        tenant_id="tenant-1",
        agent_ids=[seeded.agent_id],
        account_id="account-1",
    )

    sqlite_session.expire_all()
    assert agent.status is AgentStatus.ARCHIVED
    assert binding.status is AgentWorkingResourceStatus.RETIRED
    assert binding.retired_at is not None
    assert workspace.status is AgentWorkingResourceStatus.ACTIVE
    assert workspace.active_guard == 1
    assert sibling.status is AgentStatus.ACTIVE
    assert sibling_binding.status is AgentWorkingResourceStatus.ACTIVE
    assert sibling_binding.retired_at is None
    assert sqlite_session.get(App, parent_app.id) is not None
    assert sqlite_session.get(App, seeded.app_id) is None
    assert sqlite_session.get(Site, seeded.site_id) is None
    assert _must_get(sqlite_session, AgentHomeSnapshot, seeded.home_id).status is AgentWorkingResourceStatus.RETIRED
    assert publications.events == [
        _AppCleanup("tenant-1", seeded.app_id),
        _ResourceCollection("tenant-1", (), (seeded.binding_id,), (seeded.home_id,), (seeded.agent_id,)),
    ]


def test_hidden_app_cleanup_failure_blocks_collector_and_keeps_committed_state(
    retirement_service: WorkflowAgentRetirementService,
    publications: _Publications,
    sqlite_session: Session,
) -> None:
    """C6: given two unowned aggregates, a failed second cleanup blocks collection.

    The broker error propagates while both database retirements remain committed.
    """
    first = _seed_orphan_aggregate(sqlite_session, suffix="1")
    second = _seed_orphan_aggregate(sqlite_session, suffix="2")
    error = RuntimeError("broker unavailable")
    publications.app_cleanup_failures[second.app_id] = error

    with pytest.raises(RuntimeError) as exc_info:
        retirement_service.retire_unowned(
            tenant_id="tenant-1",
            agent_ids=[first.agent_id, second.agent_id],
            account_id="account-1",
        )

    assert exc_info.value is error
    assert publications.events == [
        _AppCleanup("tenant-1", first.app_id),
        _AppCleanup("tenant-1", second.app_id),
    ]
    sqlite_session.expire_all()
    for seeded in (first, second):
        assert _must_get(sqlite_session, Agent, seeded.agent_id).status is AgentStatus.ARCHIVED
        assert sqlite_session.get(App, seeded.app_id) is None


def test_retire_unowned_retry_after_hidden_app_enqueue_failure_preserves_full_collector_payload(
    retirement_service: WorkflowAgentRetirementService,
    publications: _Publications,
    sqlite_session: Session,
) -> None:
    agent = _workflow_only_agent(backing_app_id="hidden-app-1")
    hidden_app = App(
        id="hidden-app-1",
        tenant_id="tenant-1",
        name="Inline Agent runtime",
        mode=AppMode.AGENT,
        status=AppStatus.NORMAL,
        enable_site=False,
        enable_api=False,
    )
    home = AgentHomeSnapshot(
        id="home-1",
        tenant_id="tenant-1",
        agent_id=agent.id,
        snapshot_ref="home-ref",
        status=AgentWorkingResourceStatus.ACTIVE,
    )
    workspace = AgentWorkspace(
        id="workspace-1",
        tenant_id="tenant-1",
        app_id=hidden_app.id,
        owner_type=AgentWorkspaceOwnerType.CONVERSATION,
        owner_id="conversation-1",
        owner_scope_key="root",
        backend_workspace_ref="workspace-ref",
        status=AgentWorkingResourceStatus.ACTIVE,
        active_guard=1,
    )
    binding = AgentWorkspaceBinding(
        id="binding-1",
        tenant_id="tenant-1",
        app_id=hidden_app.id,
        workspace_id=workspace.id,
        agent_id=agent.id,
        base_home_snapshot_id=home.id,
        agent_config_version_id="config-1",
        agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
        backend_binding_ref="binding-ref",
        status=AgentWorkingResourceStatus.ACTIVE,
    )
    sqlite_session.add_all([agent, hidden_app, home, workspace, binding])
    sqlite_session.commit()
    agent_id = agent.id
    hidden_app_id = hidden_app.id
    home_id = home.id
    workspace_id = workspace.id
    binding_id = binding.id
    error = RuntimeError("broker unavailable")
    publications.app_cleanup_failures[hidden_app_id] = error

    with pytest.raises(RuntimeError) as exc_info:
        retirement_service.retire_unowned(
            tenant_id="tenant-1",
            agent_ids=[agent_id],
            account_id="account-1",
        )

    assert exc_info.value is error
    sqlite_session.expire_all()
    stored_agent = sqlite_session.get(Agent, agent_id)
    stored_workspace = sqlite_session.get(AgentWorkspace, workspace_id)
    stored_binding = sqlite_session.get(AgentWorkspaceBinding, binding_id)
    stored_home = sqlite_session.get(AgentHomeSnapshot, home_id)
    assert stored_agent is not None
    assert stored_workspace is not None
    assert stored_binding is not None
    assert stored_home is not None
    assert stored_agent.status is AgentStatus.ARCHIVED
    assert sqlite_session.get(App, hidden_app_id) is None
    assert stored_workspace.status is AgentWorkingResourceStatus.RETIRED
    assert stored_binding.status is AgentWorkingResourceStatus.RETIRED
    assert stored_home.status is AgentWorkingResourceStatus.RETIRED
    assert publications.events == [_AppCleanup("tenant-1", hidden_app_id)]

    retirement_service.retire_unowned(
        tenant_id="tenant-1",
        agent_ids=[agent_id],
        account_id="account-1",
    )

    assert publications.events == [
        _AppCleanup("tenant-1", hidden_app_id),
        _AppCleanup("tenant-1", hidden_app_id),
        _ResourceCollection("tenant-1", (workspace_id,), (binding_id,), (home_id,), (agent_id,)),
    ]


def test_roster_scoped_agent_is_never_touched(
    retirement_service: WorkflowAgentRetirementService,
    publications: _Publications,
    sqlite_session: Session,
) -> None:
    """C3: an agent outside WORKFLOW_ONLY scope is never modified, even when passed in and unowned."""
    seeded = _seed_orphan_aggregate(sqlite_session, scope=AgentScope.ROSTER)

    retirement_service.retire_unowned(
        tenant_id="tenant-1",
        agent_ids=[seeded.agent_id],
        account_id="account-1",
    )

    _assert_aggregate_untouched(sqlite_session, seeded)
    assert publications.events == []


def test_non_agent_mode_backing_app_is_never_deleted(
    retirement_service: WorkflowAgentRetirementService,
    sqlite_session: Session,
) -> None:
    """C3: hidden-App deletion is guarded on mode == AGENT; a backing app of any other mode survives."""
    seeded = _seed_orphan_aggregate(sqlite_session, app_mode=AppMode.CHAT)

    retirement_service.retire_unowned(
        tenant_id="tenant-1",
        agent_ids=[seeded.agent_id],
        account_id="account-1",
    )

    sqlite_session.expire_all()
    assert _must_get(sqlite_session, Agent, seeded.agent_id).status is AgentStatus.ARCHIVED
    stored_app = sqlite_session.get(App, seeded.app_id)
    assert stored_app is not None
    assert stored_app.mode == AppMode.CHAT
    assert sqlite_session.get(Site, seeded.site_id) is not None


def test_tenant_isolation_leaves_other_tenant_rows_untouched(
    retirement_service: WorkflowAgentRetirementService,
    publications: _Publications,
    sqlite_session: Session,
) -> None:
    """C4: retirement for tenant A never touches tenant B rows that share the same
    non-key column values (same app_id on a workspace, same agent_id on a binding
    and a home snapshot), and they never appear in the collector payload."""
    target = _seed_orphan_aggregate(sqlite_session)
    decoy_workspace = AgentWorkspace(
        id="workspace-b",
        tenant_id="tenant-2",
        app_id=target.app_id,
        owner_type=AgentWorkspaceOwnerType.CONVERSATION,
        owner_id="conversation-b",
        owner_scope_key="root",
        backend_workspace_ref="workspace-ref-b",
        status=AgentWorkingResourceStatus.ACTIVE,
        active_guard=1,
    )
    decoy_binding = AgentWorkspaceBinding(
        id="binding-b",
        tenant_id="tenant-2",
        app_id=target.app_id,
        workspace_id=decoy_workspace.id,
        agent_id=target.agent_id,
        base_home_snapshot_id="home-b",
        agent_config_version_id="config-b",
        agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
        backend_binding_ref="binding-ref-b",
        status=AgentWorkingResourceStatus.ACTIVE,
    )
    decoy_home = AgentHomeSnapshot(
        id="home-b",
        tenant_id="tenant-2",
        agent_id=target.agent_id,
        snapshot_ref="home-ref-b",
        status=AgentWorkingResourceStatus.ACTIVE,
    )
    sqlite_session.add_all([decoy_workspace, decoy_binding, decoy_home])
    sqlite_session.commit()

    retirement_service.retire_unowned(
        tenant_id="tenant-1",
        agent_ids=[target.agent_id],
        account_id="account-1",
    )

    sqlite_session.expire_all()
    assert _must_get(sqlite_session, Agent, target.agent_id).status is AgentStatus.ARCHIVED
    assert _must_get(sqlite_session, AgentWorkspace, "workspace-b").status is AgentWorkingResourceStatus.ACTIVE
    assert _must_get(sqlite_session, AgentWorkspaceBinding, "binding-b").status is AgentWorkingResourceStatus.ACTIVE
    assert _must_get(sqlite_session, AgentHomeSnapshot, "home-b").status is AgentWorkingResourceStatus.ACTIVE
    assert publications.events == _cleanup_events(target)


def test_repeat_after_success_republishes_full_payload_and_preserves_audit(
    retirement_service: WorkflowAgentRetirementService,
    publications: _Publications,
    sqlite_session: Session,
) -> None:
    """C7: rerunning after a fully successful run republishes the complete cleanup and
    collector payloads (duplicate delivery is allowed; consumers are idempotent), and the
    first archival's audit fields are not overwritten."""
    seeded = _seed_orphan_aggregate(sqlite_session)

    retirement_service.retire_unowned(
        tenant_id="tenant-1",
        agent_ids=[seeded.agent_id],
        account_id="account-1",
    )
    sqlite_session.expire_all()
    stored_agent = _must_get(sqlite_session, Agent, seeded.agent_id)
    assert stored_agent.status is AgentStatus.ARCHIVED
    assert stored_agent.archived_by == "account-1"
    first_archived_at = stored_agent.archived_at

    retirement_service.retire_unowned(
        tenant_id="tenant-1",
        agent_ids=[seeded.agent_id],
        account_id="account-2",
    )

    assert publications.events == _cleanup_events(seeded) * 2
    sqlite_session.expire_all()
    stored_agent = _must_get(sqlite_session, Agent, seeded.agent_id)
    assert stored_agent.archived_by == "account-1"
    assert stored_agent.archived_at == first_archived_at


@pytest.mark.parametrize("candidates", [[], ["", ""]], ids=["empty", "all-blank"])
def test_blank_candidates_cause_no_side_effects(
    retirement_service: WorkflowAgentRetirementService,
    publications: _Publications,
    candidates: list[str],
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """C8: empty or all-blank candidate lists open no transaction and publish nothing."""

    def unexpected_transaction(_session: Session, _transaction: SessionTransaction) -> None:
        """Fail if an empty candidate list opens a database transaction."""
        pytest.fail("empty candidates must not open a database transaction")

    event.listen(sqlite_session_factory, "after_transaction_create", unexpected_transaction)
    try:
        retirement_service.retire_unowned(
            tenant_id="tenant-1",
            agent_ids=candidates,
            account_id="account-1",
        )
    finally:
        event.remove(sqlite_session_factory, "after_transaction_create", unexpected_transaction)

    assert publications.events == []


def test_duplicate_candidate_ids_are_processed_once(
    retirement_service: WorkflowAgentRetirementService,
    publications: _Publications,
    sqlite_session: Session,
) -> None:
    """C8: duplicate candidate ids collapse to one processing pass and one payload entry each."""
    seeded = _seed_orphan_aggregate(sqlite_session)

    retirement_service.retire_unowned(
        tenant_id="tenant-1",
        agent_ids=[seeded.agent_id, seeded.agent_id, seeded.agent_id],
        account_id="account-1",
    )

    assert publications.events == _cleanup_events(seeded)


def test_non_candidate_same_tenant_aggregate_is_untouched(
    retirement_service: WorkflowAgentRetirementService,
    publications: _Publications,
    sqlite_session: Session,
) -> None:
    """C9: a same-tenant orphan that is not in the candidate list keeps its entire aggregate
    active and stays out of every publication payload."""
    target = _seed_orphan_aggregate(sqlite_session, suffix="1")
    bystander = _seed_orphan_aggregate(sqlite_session, suffix="2")

    retirement_service.retire_unowned(
        tenant_id="tenant-1",
        agent_ids=[target.agent_id],
        account_id="account-1",
    )

    sqlite_session.expire_all()
    assert _must_get(sqlite_session, Agent, target.agent_id).status is AgentStatus.ARCHIVED
    _assert_aggregate_untouched(sqlite_session, bystander)
    assert publications.events == _cleanup_events(target)


@dataclass
class _TaskDelaySpy:
    side_effect: list[object] | None = None
    call_count: int = 0
    last_kwargs: dict[str, object] = field(default_factory=dict)

    def __call__(self, *args: object, **kwargs: object) -> None:
        del args
        self.call_count += 1
        self.last_kwargs = dict(kwargs)
        if self.side_effect:
            effect = self.side_effect.pop(0)
            if isinstance(effect, Exception):
                raise effect

    def assert_called_with(self, **kwargs: object) -> None:
        assert self.last_kwargs == kwargs


@pytest.mark.parametrize("failure_stage", ["hidden-app", "collector"])
@pytest.mark.parametrize("recovery", ["cancel-again", "sweeper"])
def test_cancel_execution_retries_retirement_with_persisted_candidates(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    failure_stage: str,
    recovery: str,
) -> None:
    agent = _workflow_only_agent(backing_app_id="hidden-app-1")
    hidden_app = App(
        id="hidden-app-1",
        tenant_id="tenant-1",
        name="Inline Agent runtime",
        mode=AppMode.AGENT,
        status=AppStatus.NORMAL,
        enable_site=False,
        enable_api=False,
    )
    home = AgentHomeSnapshot(
        id="home-1",
        tenant_id="tenant-1",
        agent_id=agent.id,
        snapshot_ref="home-ref",
        status=AgentWorkingResourceStatus.ACTIVE,
    )
    workspace = AgentWorkspace(
        id="workspace-1",
        tenant_id="tenant-1",
        app_id=hidden_app.id,
        owner_type=AgentWorkspaceOwnerType.CONVERSATION,
        owner_id="conversation-1",
        owner_scope_key="root",
        backend_workspace_ref="workspace-ref",
        status=AgentWorkingResourceStatus.ACTIVE,
        active_guard=1,
    )
    binding = AgentWorkspaceBinding(
        id="binding-1",
        tenant_id="tenant-1",
        app_id=hidden_app.id,
        workspace_id=workspace.id,
        agent_id=agent.id,
        base_home_snapshot_id=home.id,
        agent_config_version_id="config-1",
        agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
        backend_binding_ref="binding-ref",
        status=AgentWorkingResourceStatus.ACTIVE,
    )
    sqlite_session.add_all([agent, hidden_app, home, workspace, binding])
    # The draft binding has already been removed. This unclaimed execution is
    # the Agent's last owner and the only source of IDs for retirement retries.
    run = WorkflowRun(
        id="cancelled-run",
        tenant_id="tenant-1",
        app_id="workflow-app",
        workflow_id="workflow-1",
        type=WorkflowType.WORKFLOW,
        triggered_from=WorkflowRunTriggeredFrom.DEBUGGING,
        version="draft",
        status=WorkflowExecutionStatus.RUNNING,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
    )
    sqlite_session.add(run)
    sqlite_session.flush()
    set_debug_deadline(sqlite_session, run.id, naive_utc_now() + timedelta(hours=1))
    sqlite_session.add_all(
        [
            execution_binding(
                workflow_run_id=run.id,
                tenant_id=run.tenant_id,
                app_id=run.app_id,
                agent_id=agent.id,
            ),
        ]
    )
    sqlite_session.commit()
    agent_id = agent.id
    hidden_app_id = hidden_app.id
    home_id = home.id
    workspace_id = workspace.id
    binding_id = binding.id
    run_id = run.id
    error = RuntimeError("broker unavailable")
    cleanup_app = _TaskDelaySpy([error, None] if failure_stage == "hidden-app" else None)
    enqueue_collection = _TaskDelaySpy([error, None] if failure_stage == "collector" else None)
    monkeypatch.setattr(
        "extensions.application_services.agent_retirement.remove_app_and_related_data_task.delay", cleanup_app
    )
    monkeypatch.setattr(
        "tasks.collect_agent_resources_task.collect_agent_resources.delay",
        enqueue_collection,
    )
    monkeypatch.setattr("core.db.session_factory._session_maker", sessionmaker())
    cancel = partial(
        WorkflowExecutionRetirement.finish_execution,
        sessions=sqlite_session_factory,
        tenant_id="tenant-1",
        app_id="workflow-app",
        workflow_id="workflow-1",
        execution_id=run_id,
        account_id="account-1",
        cancel=True,
    )

    with pytest.raises(RuntimeError) as exc_info:
        cancel()

    assert exc_info.value is error
    sqlite_session.expire_all()
    stored_agent = sqlite_session.get(Agent, agent_id)
    stored_workspace = sqlite_session.get(AgentWorkspace, workspace_id)
    stored_binding = sqlite_session.get(AgentWorkspaceBinding, binding_id)
    stored_home = sqlite_session.get(AgentHomeSnapshot, home_id)
    assert stored_agent is not None
    assert stored_workspace is not None
    assert stored_binding is not None
    assert stored_home is not None
    assert stored_agent.status is AgentStatus.ARCHIVED
    assert sqlite_session.get(App, hidden_app_id) is None
    assert stored_workspace.status is AgentWorkingResourceStatus.RETIRED
    assert stored_binding.status is AgentWorkingResourceStatus.RETIRED
    assert stored_home.status is AgentWorkingResourceStatus.RETIRED
    pending_run = sqlite_session.get(WorkflowRun, run_id)
    pending_reservation = debug_lease(sqlite_session, run_id)
    assert pending_run is not None
    assert pending_run.status == WorkflowExecutionStatus.STOPPED
    assert pending_reservation is not None
    assert pending_reservation.expires_at is not None
    assert pending_reservation.expires_at <= naive_utc_now()
    assert WorkflowAgentExecutionRepository(sqlite_session_factory).finished_agent_ids(
        tenant_id="tenant-1", app_id="workflow-app", workflow_id="workflow-1", execution_id=run_id
    ) == {agent_id}
    assert (
        WorkflowAgentExecutionRepository.retained_execution_agent_ids(sqlite_session, "tenant-1", [agent_id]) == set()
    )
    assert WorkflowDebugReservationRepository.claim(sqlite_session, pending_run, naive_utc_now()) is False
    assert pending_reservation.started_at is None
    sqlite_session.rollback()

    if recovery == "cancel-again":
        cancel()
    else:
        build_workflow_debug_recovery_service(sqlite_session_factory).recover_expired(naive_utc_now())

    assert cleanup_app.call_count == 2
    assert enqueue_collection.call_count == (1 if failure_stage == "hidden-app" else 2)
    enqueue_collection.assert_called_with(
        tenant_id="tenant-1",
        workspace_ids=[workspace_id],
        binding_ids=[binding_id],
        home_snapshot_ids=[home_id],
        purge_agent_ids=[agent_id],
    )
    with sqlite_session_factory() as session:
        assert session.get(WorkflowRun, run_id) is None
        assert debug_lease(session, run_id) is None
        assert (
            WorkflowAgentExecutionRepository(sqlite_session_factory).finished_agent_ids(
                tenant_id="tenant-1", app_id="workflow-app", workflow_id="workflow-1", execution_id=run_id
            )
            == set()
        )
    # A completed cancellation no longer publishes cleanup, even if repeated.
    cancel()
    assert cleanup_app.call_count == 2
    assert enqueue_collection.call_count == (1 if failure_stage == "hidden-app" else 2)
