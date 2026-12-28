from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from typing import Literal

import pytest
from dify_agent.protocol.snapshot import SessionSnapshot
from sqlalchemy import Table, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.sql.dml import Delete

from core.agent.workspace import WorkspaceOwnerScope
from core.workflow.file_reference import build_file_reference
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentConfigVersionKind,
    AgentDebugConversation,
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
from models.agent_call import AgentCallContext
from models.agent_config_entities import AgentSoulConfig
from models.enums import AppStatus, ConversationFromSource, ConversationStatus
from models.model import App, AppMode, Conversation, Message
from models.tools import ToolFile
from repositories.agent.agent_workspace_repository import AgentResourceCollectionRepository, AgentWorkspaceRepository
from services.agent.resource_collection_store import AgentDeletionInvariantError
from services.agent_calls.contracts import ParentSurface, TargetKind
from services.errors.file import UploadFileReferenceNotFoundError

_SCOPE = WorkspaceOwnerScope(
    tenant_id="tenant-1",
    app_id="app-1",
    owner_type=AgentWorkspaceOwnerType.CONVERSATION,
    owner_id="conversation-1",
)
_RETIRED_AT = datetime(2026, 9, 1)


def _workspace(workspace_id: str, scope: WorkspaceOwnerScope) -> AgentWorkspace:
    return AgentWorkspace(
        id=workspace_id,
        tenant_id=scope.tenant_id,
        app_id=scope.app_id,
        owner_type=scope.owner_type,
        owner_id=scope.owner_id,
        owner_scope_key=scope.owner_scope_key,
        backend_workspace_ref=f"{workspace_id}-ref",
        status=AgentWorkingResourceStatus.ACTIVE,
        active_guard=1,
    )


def _binding(binding_id: str, workspace: AgentWorkspace) -> AgentWorkspaceBinding:
    return AgentWorkspaceBinding(
        id=binding_id,
        tenant_id=workspace.tenant_id,
        app_id=workspace.app_id,
        workspace_id=workspace.id,
        agent_id="agent-1",
        agent_config_version_id="config-1",
        agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
        backend_binding_ref=f"{binding_id}-ref",
        status=AgentWorkingResourceStatus.ACTIVE,
    )


@pytest.fixture
def workspace_binding(sqlite_session: Session) -> tuple[AgentWorkspace, AgentWorkspaceBinding]:
    workspace = _workspace("workspace-1", _SCOPE)
    binding = _binding("binding-1", workspace)
    sqlite_session.add_all([workspace, binding])
    sqlite_session.commit()
    return workspace, binding


@pytest.mark.parametrize(
    "scope",
    [
        _SCOPE,
        replace(_SCOPE, tenant_id="other-tenant"),
        replace(_SCOPE, app_id="other-app"),
        replace(_SCOPE, owner_type=AgentWorkspaceOwnerType.BUILD_DRAFT),
        replace(_SCOPE, owner_id="other-conversation"),
        replace(_SCOPE, owner_scope_key="node-1:binding-1"),
    ],
    ids=["matching", "tenant", "app", "owner-type", "owner-id", "owner-scope-key"],
)
def test_get_active_binding_requires_complete_owner_scope(
    sqlite_session: Session,
    workspace_binding: tuple[AgentWorkspace, AgentWorkspaceBinding],
    scope: WorkspaceOwnerScope,
) -> None:
    _workspace_row, binding = workspace_binding
    resolved = AgentWorkspaceRepository(session=sqlite_session).get_active_binding(
        tenant_id=_SCOPE.tenant_id,
        binding_id=binding.id,
        expected_owner_scope=scope,
    )

    assert resolved is (binding if scope == _SCOPE else None)


@pytest.mark.parametrize(
    ("tenant_id", "binding_id"),
    [("other-tenant", "binding-1"), ("tenant-1", "missing-binding")],
)
@pytest.mark.usefixtures("workspace_binding")
def test_get_active_binding_requires_requested_tenant_and_binding(
    sqlite_session: Session,
    tenant_id: str,
    binding_id: str,
) -> None:
    assert (
        AgentWorkspaceRepository(session=sqlite_session).get_active_binding(
            tenant_id=tenant_id,
            binding_id=binding_id,
            expected_owner_scope=_SCOPE,
        )
        is None
    )


@pytest.mark.parametrize("mismatch", ["binding-tenant", "workspace-id", "retired-binding", "retired-workspace"])
def test_get_active_binding_requires_active_binding_joined_to_its_active_workspace(
    sqlite_session: Session,
    workspace_binding: tuple[AgentWorkspace, AgentWorkspaceBinding],
    mismatch: str,
) -> None:
    workspace, binding = workspace_binding
    if mismatch == "binding-tenant":
        binding.tenant_id = "other-tenant"
    elif mismatch == "workspace-id":
        binding.workspace_id = "missing-workspace"
    elif mismatch == "retired-binding":
        binding.status = AgentWorkingResourceStatus.RETIRED
    else:
        workspace.status = AgentWorkingResourceStatus.RETIRED
    sqlite_session.commit()

    assert (
        AgentWorkspaceRepository(session=sqlite_session).get_active_binding(
            tenant_id=binding.tenant_id,
            binding_id=binding.id,
            expected_owner_scope=_SCOPE,
        )
        is None
    )


def test_retire_all_for_conversation_scopes_workspaces_and_active_bindings(sqlite_session: Session) -> None:
    matching = [
        _workspace("root", _SCOPE),
        _workspace("node", replace(_SCOPE, owner_scope_key="node-1:binding-1")),
    ]
    excluded = [
        _workspace("other-tenant", replace(_SCOPE, tenant_id="other-tenant")),
        _workspace("other-app", replace(_SCOPE, app_id="other-app", owner_scope_key="other-app")),
        _workspace("other-conversation", replace(_SCOPE, owner_id="other-conversation")),
        _workspace("workflow-run", replace(_SCOPE, owner_type=AgentWorkspaceOwnerType.WORKFLOW_RUN)),
        _workspace("already-retired", replace(_SCOPE, owner_scope_key="already-retired")),
    ]
    active_bindings = [_binding(f"{workspace.id}-binding", workspace) for workspace in matching]
    active_bindings.append(_binding("second-root-binding", matching[0]))
    excluded_bindings = [_binding(f"{workspace.id}-binding", workspace) for workspace in excluded]
    foreign_binding = _binding("foreign-binding", matching[0])
    foreign_binding.tenant_id = "other-tenant"
    retired_binding = _binding("retired-root-binding", matching[0])
    sqlite_session.add_all(
        [*matching, *excluded, *active_bindings, *excluded_bindings, foreign_binding, retired_binding]
    )
    sqlite_session.flush()
    excluded[-1].status = AgentWorkingResourceStatus.RETIRED
    excluded[-1].active_guard = None
    excluded[-1].retired_at = _RETIRED_AT
    retired_binding.status = AgentWorkingResourceStatus.RETIRED
    retired_binding.retired_at = _RETIRED_AT
    sqlite_session.commit()
    repository = AgentWorkspaceRepository(session=sqlite_session)

    retired_ids = repository.retire_all_for_conversation(
        tenant_id=_SCOPE.tenant_id,
        app_id=_SCOPE.app_id,
        conversation_id=_SCOPE.owner_id,
    )
    sqlite_session.commit()
    sqlite_session.expire_all()

    assert set(retired_ids) == {workspace.id for workspace in matching}
    for workspace in matching:
        assert workspace.status is AgentWorkingResourceStatus.RETIRED
        assert workspace.active_guard is None
        assert workspace.retired_at is not None
    for binding in active_bindings:
        assert binding.status is AgentWorkingResourceStatus.RETIRED
        workspace = next(workspace for workspace in matching if workspace.id == binding.workspace_id)
        assert binding.retired_at == workspace.retired_at
    for workspace in excluded[:-1]:
        assert workspace.status is AgentWorkingResourceStatus.ACTIVE
        assert workspace.active_guard == 1
        assert workspace.retired_at is None
    for binding in [*excluded_bindings, foreign_binding]:
        assert binding.status is AgentWorkingResourceStatus.ACTIVE
        assert binding.retired_at is None
    assert excluded[-1].retired_at == _RETIRED_AT
    assert retired_binding.retired_at == _RETIRED_AT
    assert (
        repository.retire_all_for_conversation(
            tenant_id=_SCOPE.tenant_id,
            app_id=_SCOPE.app_id,
            conversation_id=_SCOPE.owner_id,
        )
        == []
    )


def test_retire_all_for_conversations_retires_only_requested_conversations(sqlite_session: Session) -> None:
    conversation_a = "conversation-a"
    conversation_b = "conversation-b"
    matching = [
        _workspace("a-root", replace(_SCOPE, owner_id=conversation_a)),
        _workspace("a-node", replace(_SCOPE, owner_id=conversation_a, owner_scope_key="node-1:binding-1")),
        _workspace("b-root", replace(_SCOPE, owner_id=conversation_b)),
    ]
    excluded = [
        _workspace("other-conversation", replace(_SCOPE, owner_id="conversation-c")),
        _workspace(
            "other-app",
            replace(_SCOPE, app_id="other-app", owner_id=conversation_a, owner_scope_key="other-app"),
        ),
        _workspace(
            "workflow-run",
            replace(
                _SCOPE,
                owner_type=AgentWorkspaceOwnerType.WORKFLOW_RUN,
                owner_id=conversation_a,
                owner_scope_key="workflow-run",
            ),
        ),
    ]
    already_retired = _workspace("a-retired", replace(_SCOPE, owner_id=conversation_a, owner_scope_key="a-retired"))
    already_retired.status = AgentWorkingResourceStatus.RETIRED
    already_retired.active_guard = None
    already_retired.retired_at = _RETIRED_AT
    active_bindings = [_binding(f"{workspace.id}-binding", workspace) for workspace in matching]
    sqlite_session.add_all([*matching, *excluded, already_retired, *active_bindings])
    sqlite_session.commit()
    repository = AgentWorkspaceRepository(session=sqlite_session)

    retired_ids = repository.retire_all_for_conversations(
        tenant_id=_SCOPE.tenant_id,
        app_id=_SCOPE.app_id,
        conversation_ids=(conversation_a, conversation_b),
    )
    sqlite_session.commit()
    sqlite_session.expire_all()

    assert set(retired_ids) == {workspace.id for workspace in matching}
    for workspace in matching:
        assert workspace.status is AgentWorkingResourceStatus.RETIRED
        assert workspace.active_guard is None
        assert workspace.retired_at is not None
    for binding in active_bindings:
        assert binding.status is AgentWorkingResourceStatus.RETIRED
        assert binding.retired_at is not None
    for workspace in excluded:
        assert workspace.status is AgentWorkingResourceStatus.ACTIVE
        assert workspace.active_guard == 1
        assert workspace.retired_at is None
    assert already_retired.status is AgentWorkingResourceStatus.RETIRED
    assert already_retired.retired_at == _RETIRED_AT
    assert (
        repository.retire_all_for_conversations(
            tenant_id=_SCOPE.tenant_id,
            app_id=_SCOPE.app_id,
            conversation_ids=(conversation_a, conversation_b),
        )
        == []
    )


def test_retire_all_for_conversations_with_empty_ids_retires_nothing(sqlite_session: Session) -> None:
    workspace = _workspace("workspace-1", _SCOPE)
    binding = _binding("binding-1", workspace)
    sqlite_session.add_all([workspace, binding])
    sqlite_session.commit()
    repository = AgentWorkspaceRepository(session=sqlite_session)

    assert (
        repository.retire_all_for_conversations(tenant_id=_SCOPE.tenant_id, app_id=_SCOPE.app_id, conversation_ids=())
        == []
    )
    sqlite_session.commit()
    sqlite_session.expire_all()

    assert workspace.status is AgentWorkingResourceStatus.ACTIVE
    assert workspace.active_guard == 1
    assert binding.status is AgentWorkingResourceStatus.ACTIVE


def _call_context(context_id: str, owner_id: str, surface: ParentSurface) -> AgentCallContext:
    return AgentCallContext(
        id=context_id,
        tenant_id=_SCOPE.tenant_id,
        app_id=_SCOPE.app_id,
        parent_agent_id="parent-agent",
        principal_kind="account",
        principal_id="account-1",
        surface=surface.value,
        target_kind=TargetKind.TEMPORARY.value,
        target_id=f"temporary-{context_id}",
        conversation_id=owner_id if surface == ParentSurface.AGENT_APP else None,
        workflow_run_id=owner_id if surface == ParentSurface.WORKFLOW else None,
        parent_node_execution_id=f"node-{context_id}" if surface == ParentSurface.WORKFLOW else None,
    )


def _context_workspace(context_id: str) -> AgentWorkspace:
    return _workspace(
        f"workspace-{context_id}",
        replace(_SCOPE, owner_type=AgentWorkspaceOwnerType.AGENT_CALL_CONTEXT, owner_id=context_id),
    )


@pytest.mark.parametrize("surface", list(ParentSurface))
def test_retirement_correlates_private_temporary_context_to_exact_parent_owner(
    sqlite_session: Session, surface: ParentSurface
) -> None:
    owner_id = "parent-owner"
    opposite = ParentSurface.WORKFLOW if surface == ParentSurface.AGENT_APP else ParentSurface.AGENT_APP
    matching_contexts = [
        _call_context("first-turn", owner_id, surface),
        _call_context("continued-turn", owner_id, surface),
    ]
    excluded_contexts = [
        _call_context("other-owner", "other-parent", surface),
        replace(_call_context("foreign-tenant", owner_id, surface), tenant_id="other-tenant"),
        replace(_call_context("foreign-app", owner_id, surface), app_id="other-app"),
        _call_context("wrong-surface", owner_id, opposite),
        replace(_call_context("native-context", owner_id, surface), target_kind=TargetKind.DIFY.value),
    ]
    normal_type = (
        AgentWorkspaceOwnerType.CONVERSATION
        if surface == ParentSurface.AGENT_APP
        else AgentWorkspaceOwnerType.WORKFLOW_RUN
    )
    matching = [
        _workspace("normal-parent", replace(_SCOPE, owner_type=normal_type, owner_id=owner_id)),
        *[_context_workspace(context.id) for context in matching_contexts],
    ]
    excluded = [
        *[_context_workspace(context.id) for context in excluded_contexts],
        _context_workspace("no-context"),
        _workspace(
            "wrong-workspace-app",
            replace(
                _SCOPE,
                app_id="other-app",
                owner_type=AgentWorkspaceOwnerType.AGENT_CALL_CONTEXT,
                owner_id="first-turn",
                owner_scope_key="other-app",
            ),
        ),
        _workspace(
            "wrong-workspace-tenant",
            replace(
                _SCOPE,
                tenant_id="other-tenant",
                owner_type=AgentWorkspaceOwnerType.AGENT_CALL_CONTEXT,
                owner_id="first-turn",
            ),
        ),
    ]
    bindings = [_binding(f"{workspace.id}-binding", workspace) for workspace in [*matching, *excluded]]
    sqlite_session.add_all([*matching_contexts, *excluded_contexts, *matching, *excluded, *bindings])
    sqlite_session.commit()
    repository = AgentWorkspaceRepository(session=sqlite_session)

    def retire() -> list[str]:
        if surface == ParentSurface.AGENT_APP:
            return repository.retire_all_for_conversation(
                tenant_id=_SCOPE.tenant_id, app_id=_SCOPE.app_id, conversation_id=owner_id
            )
        return repository.retire_workflow_run(
            tenant_id=_SCOPE.tenant_id, app_id=_SCOPE.app_id, workflow_run_id=owner_id
        )

    # Ending an App round is not conversation deletion and must preserve child continuation workspaces.
    if surface == ParentSurface.AGENT_APP:
        assert (
            repository.retire_workflow_run(
                tenant_id=_SCOPE.tenant_id, app_id=_SCOPE.app_id, workflow_run_id="unrelated-round-run"
            )
            == []
        )
        assert all(workspace.status == AgentWorkingResourceStatus.ACTIVE for workspace in matching)

    retired = retire()
    sqlite_session.commit()
    sqlite_session.expire_all()

    assert set(retired) == {workspace.id for workspace in matching}
    for workspace in matching:
        assert workspace.status == AgentWorkingResourceStatus.RETIRED
        assert workspace.active_guard is None
        assert workspace.retired_at is not None
    for workspace in excluded:
        assert workspace.status == AgentWorkingResourceStatus.ACTIVE
        assert workspace.retired_at is None
    for binding in bindings:
        assert binding.status == (
            AgentWorkingResourceStatus.RETIRED if binding.workspace_id in retired else AgentWorkingResourceStatus.ACTIVE
        )
    # Existing cleanup callers need retired run IDs for collection retries, while conversation deletion returns new IDs.
    assert set(retire()) == (set(retired) if surface == ParentSurface.WORKFLOW else set())


@pytest.mark.parametrize("surface", list(ParentSurface))
def test_temporary_context_retirement_is_rolled_back_with_the_owner_transaction(
    sqlite_session: Session, surface: ParentSurface
) -> None:
    context = _call_context("rollback-context", "parent-owner", surface)
    workspace = _context_workspace(context.id)
    binding = _binding("rollback-binding", workspace)
    sqlite_session.add_all([context, workspace, binding])
    sqlite_session.commit()
    repository = AgentWorkspaceRepository(session=sqlite_session)

    with sqlite_session.begin() as transaction:
        if surface == ParentSurface.AGENT_APP:
            retired = repository.retire_all_for_conversation(
                tenant_id=_SCOPE.tenant_id, app_id=_SCOPE.app_id, conversation_id="parent-owner"
            )
        else:
            retired = repository.retire_workflow_run(
                tenant_id=_SCOPE.tenant_id, app_id=_SCOPE.app_id, workflow_run_id="parent-owner"
            )
        assert retired == ["workspace-rollback-context"]
        sqlite_session.flush()
        assert workspace.status == AgentWorkingResourceStatus.RETIRED
        assert binding.status == AgentWorkingResourceStatus.RETIRED
        transaction.rollback()

    assert workspace.status == AgentWorkingResourceStatus.ACTIVE
    assert workspace.active_guard == 1
    assert binding.status == AgentWorkingResourceStatus.ACTIVE


@pytest.mark.parametrize("operation", ["workspace", "conversation"])
def test_caller_rollback_restores_workspace_and_bindings(
    sqlite_session: Session,
    workspace_binding: tuple[AgentWorkspace, AgentWorkspaceBinding],
    operation: Literal["workspace", "conversation"],
) -> None:
    workspace, binding = workspace_binding
    workspace_id, binding_id = workspace.id, binding.id
    repository = AgentWorkspaceRepository(session=sqlite_session)
    with sqlite_session.begin() as transaction:
        if operation == "workspace":
            assert repository.retire_workspace(tenant_id=_SCOPE.tenant_id, workspace_id=workspace.id) == workspace.id
        else:
            assert repository.retire_all_for_conversation(
                tenant_id=_SCOPE.tenant_id,
                app_id=_SCOPE.app_id,
                conversation_id=_SCOPE.owner_id,
            ) == [workspace.id]
        sqlite_session.flush()
        assert workspace.status is AgentWorkingResourceStatus.RETIRED
        assert workspace.active_guard is None
        assert binding.status is AgentWorkingResourceStatus.RETIRED
        assert binding.retired_at == workspace.retired_at
        transaction.rollback()

    stored_workspace = sqlite_session.get(AgentWorkspace, workspace_id)
    stored_binding = sqlite_session.get(AgentWorkspaceBinding, binding_id)
    assert stored_workspace is not None
    assert stored_binding is not None
    assert stored_workspace.status is AgentWorkingResourceStatus.ACTIVE
    assert stored_workspace.active_guard == 1
    assert stored_workspace.retired_at is None
    assert stored_binding.status is AgentWorkingResourceStatus.ACTIVE
    assert stored_binding.retired_at is None


@pytest.mark.parametrize("tenant_id", ["tenant-1", "other-tenant"])
def test_retire_workspace_ignores_missing_or_foreign_workspace(
    sqlite_session: Session,
    workspace_binding: tuple[AgentWorkspace, AgentWorkspaceBinding],
    tenant_id: str,
) -> None:
    workspace, binding = workspace_binding
    workspace_id = "missing-workspace" if tenant_id == _SCOPE.tenant_id else workspace.id

    assert (
        AgentWorkspaceRepository(session=sqlite_session).retire_workspace(
            tenant_id=tenant_id, workspace_id=workspace_id
        )
        is None
    )
    assert workspace.status is AgentWorkingResourceStatus.ACTIVE
    assert binding.status is AgentWorkingResourceStatus.ACTIVE


@pytest.fixture
def collection_repository(sqlite_session_factory: sessionmaker[Session]) -> AgentResourceCollectionRepository:
    """Use the same short-lived SQLite sessions as the resource collector."""
    return AgentResourceCollectionRepository(session_factory=sqlite_session_factory)


def _archived_agent(
    *,
    agent_id: str = "agent-1",
    tenant_id: str = "tenant-1",
    status: AgentStatus = AgentStatus.ARCHIVED,
) -> Agent:
    return Agent(
        id=agent_id,
        tenant_id=tenant_id,
        name="Agent",
        description="",
        role="",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        status=status,
    )


def test_purge_archived_agent_deletes_complete_aggregate_and_preserves_workflow_binding(
    collection_repository: AgentResourceCollectionRepository,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    agent = _archived_agent()
    snapshot = AgentConfigSnapshot(
        id="snapshot-1",
        tenant_id=agent.tenant_id,
        agent_id=agent.id,
        version=1,
        config_snapshot=AgentSoulConfig(),
    )
    dangling_binding = WorkflowAgentNodeBinding(
        id="workflow-binding-1",
        tenant_id=agent.tenant_id,
        app_id="missing-app",
        workflow_id="missing-workflow",
        workflow_version="old-version",
        node_id="agent-node",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        agent_id=agent.id,
        current_snapshot_id=snapshot.id,
        node_job_config={},
    )
    rows = [
        agent,
        snapshot,
        AgentConfigDraft(
            id="draft-1",
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            draft_type=AgentConfigDraftType.DRAFT,
            draft_owner_key="",
            config_snapshot=AgentSoulConfig(),
        ),
        AgentConfigDraft(
            id="build-1",
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            draft_type=AgentConfigDraftType.DEBUG_BUILD,
            account_id="account-1",
            draft_owner_key="account-1",
            config_snapshot=AgentSoulConfig(),
        ),
        AgentConfigRevision(
            id="revision-1",
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            current_snapshot_id=snapshot.id,
            revision=1,
            operation=AgentConfigRevisionOperation.CREATE_VERSION,
        ),
        AgentDebugConversation(
            id="debug-1",
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            app_id="app-1",
            account_id="account-1",
            draft_type=AgentConfigDraftType.DRAFT,
            conversation_id="conversation-1",
        ),
        AgentHomeSnapshot(
            id="home-1",
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            snapshot_ref="home-ref",
            status=AgentWorkingResourceStatus.RETIRED,
        ),
        AgentWorkspaceBinding(
            id="binding-1",
            tenant_id=agent.tenant_id,
            app_id="app-1",
            workspace_id="workspace-1",
            agent_id=agent.id,
            agent_config_version_id=snapshot.id,
            agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
            backend_binding_ref="binding-ref",
            status=AgentWorkingResourceStatus.RETIRED,
        ),
    ]
    sibling = _archived_agent(agent_id="agent-2")
    other_tenant = _archived_agent(agent_id="agent-3", tenant_id="tenant-2")
    unrelated_app = App(
        id="unrelated-app",
        tenant_id=agent.tenant_id,
        name="Unrelated",
        mode=AppMode.WORKFLOW,
        status=AppStatus.NORMAL,
        enable_site=True,
        enable_api=True,
    )
    conversation = Conversation(
        id="conversation-1",
        app_id=unrelated_app.id,
        mode=AppMode.AGENT_CHAT,
        name="Preserved conversation",
        _inputs={},
        status=ConversationStatus.NORMAL,
        from_source=ConversationFromSource.CONSOLE,
        from_account_id="account-1",
    )
    preserved_rows = [
        sibling,
        other_tenant,
        AgentConfigDraft(
            id="sibling-draft",
            tenant_id=sibling.tenant_id,
            agent_id=sibling.id,
            draft_type=AgentConfigDraftType.DRAFT,
            draft_owner_key="",
            config_snapshot=AgentSoulConfig(),
        ),
        AgentHomeSnapshot(
            id="other-home",
            tenant_id=other_tenant.tenant_id,
            agent_id=other_tenant.id,
            snapshot_ref="other-home-ref",
            status=AgentWorkingResourceStatus.RETIRED,
        ),
        unrelated_app,
        _workspace("workspace-1", replace(_SCOPE, app_id=unrelated_app.id, owner_id=conversation.id)),
        conversation,
        Message(
            id="message-1",
            app_id=unrelated_app.id,
            conversation_id=conversation.id,
            _inputs={},
            query="hello",
            message={"role": "user", "content": "hello"},
            answer="world",
            message_unit_price=Decimal(0),
            answer_unit_price=Decimal(0),
            currency="USD",
            from_source=ConversationFromSource.CONSOLE,
            from_account_id="account-1",
        ),
    ]
    sqlite_session.add_all([*rows, dangling_binding, *preserved_rows])
    sqlite_session.commit()

    collection_repository.purge_archived_agents(tenant_id=agent.tenant_id, agent_ids=[agent.id])

    with sqlite_session_factory() as observer_session:
        for row in rows:
            assert observer_session.get(type(row), row.id) is None
        preserved_binding = observer_session.get(WorkflowAgentNodeBinding, dangling_binding.id)
        assert preserved_binding is not None
        assert preserved_binding.agent_id == agent.id
        for row in preserved_rows:
            assert observer_session.get(type(row), row.id) is not None


def test_purge_bulk_deletes_aggregate_dependencies_before_agent(
    collection_repository: AgentResourceCollectionRepository,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
) -> None:
    agent = _archived_agent()
    draft = AgentConfigDraft(
        id="draft-1",
        tenant_id=agent.tenant_id,
        agent_id=agent.id,
        draft_type=AgentConfigDraftType.DRAFT,
        draft_owner_key="",
        config_snapshot=AgentSoulConfig(),
    )
    home_snapshot = AgentHomeSnapshot(
        id="home-1",
        tenant_id=agent.tenant_id,
        agent_id=agent.id,
        snapshot_ref="home-ref",
        status=AgentWorkingResourceStatus.RETIRED,
    )
    sibling = _archived_agent(agent_id="agent-2")
    sqlite_session.add_all([agent, draft, home_snapshot, sibling])
    sqlite_session.commit()

    deleted_tables: list[str] = []

    def record_bulk_delete(_connection: object, statement: object, *_args: object) -> None:
        if isinstance(statement, Delete):
            assert isinstance(statement.table, Table)
            deleted_tables.append(statement.table.name)

    event.listen(sqlite_engine, "before_execute", record_bulk_delete)
    try:
        collection_repository.purge_archived_agents(tenant_id=agent.tenant_id, agent_ids=[agent.id])
    finally:
        event.remove(sqlite_engine, "before_execute", record_bulk_delete)

    assert deleted_tables == [
        model.__tablename__
        for model in (
            AgentDebugConversation,
            AgentConfigRevision,
            AgentConfigDraft,
            AgentConfigSnapshot,
            AgentHomeSnapshot,
            AgentWorkspaceBinding,
            Agent,
        )
    ]
    with sqlite_session_factory() as observer_session:
        for row in (agent, draft, home_snapshot):
            assert observer_session.get(type(row), row.id) is None
        assert observer_session.get(Agent, sibling.id) is not None


@pytest.mark.parametrize(
    ("invariant", "expected_error"),
    [
        ("non_archived", "must be ARCHIVED"),
        ("active_binding", "still has ACTIVE Binding"),
        ("active_home", "still has ACTIVE Home Snapshot"),
    ],
)
def test_purge_rejects_invalid_aggregate_invariants(
    collection_repository: AgentResourceCollectionRepository,
    sqlite_session: Session,
    invariant: str,
    expected_error: str,
) -> None:
    agent = _archived_agent(status=AgentStatus.ACTIVE if invariant == "non_archived" else AgentStatus.ARCHIVED)
    other_candidate = _archived_agent(agent_id="agent-2")
    related: AgentWorkspaceBinding | AgentHomeSnapshot | None = None
    if invariant == "active_binding":
        related = AgentWorkspaceBinding(
            id="binding-1",
            tenant_id=agent.tenant_id,
            app_id="app-1",
            workspace_id="workspace-1",
            agent_id=agent.id,
            agent_config_version_id="snapshot-1",
            agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
            backend_binding_ref="binding-ref",
            status=AgentWorkingResourceStatus.ACTIVE,
        )
    elif invariant == "active_home":
        related = AgentHomeSnapshot(
            id="home-1",
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            snapshot_ref="home-ref",
            status=AgentWorkingResourceStatus.ACTIVE,
        )
    sqlite_session.add_all([agent, other_candidate])
    if related is not None:
        sqlite_session.add(related)
    sqlite_session.commit()

    with pytest.raises(AgentDeletionInvariantError, match=expected_error):
        collection_repository.purge_archived_agents(tenant_id=agent.tenant_id, agent_ids=[agent.id, other_candidate.id])

    sqlite_session.expire_all()
    assert sqlite_session.get(Agent, agent.id) is not None
    assert sqlite_session.get(Agent, other_candidate.id) is not None
    if related is not None:
        assert sqlite_session.get(type(related), related.id) is not None


def test_purge_is_idempotent_for_empty_missing_and_repeated_ids(
    collection_repository: AgentResourceCollectionRepository, sqlite_session: Session
) -> None:
    agent = _archived_agent()
    sqlite_session.add(agent)
    sqlite_session.commit()

    agent_id = agent.id
    tenant_id = agent.tenant_id

    collection_repository.purge_archived_agents(tenant_id=tenant_id, agent_ids=[])
    assert sqlite_session.get(Agent, agent_id) is not None

    collection_repository.purge_archived_agents(tenant_id=tenant_id, agent_ids=["missing-agent"])
    assert sqlite_session.get(Agent, agent_id) is not None

    collection_repository.purge_archived_agents(tenant_id=tenant_id, agent_ids=[agent_id, agent_id])
    sqlite_session.expire_all()
    assert sqlite_session.get(Agent, agent_id) is None

    collection_repository.purge_archived_agents(tenant_id=tenant_id, agent_ids=[agent_id])
    assert sqlite_session.get(Agent, agent_id) is None


@pytest.mark.parametrize("failure_stage", ["delete", "commit"])
def test_purge_failure_rolls_back_complete_aggregate(
    collection_repository: AgentResourceCollectionRepository,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    failure_stage: str,
) -> None:
    agent = _archived_agent()
    draft = AgentConfigDraft(
        id="draft-1",
        tenant_id=agent.tenant_id,
        agent_id=agent.id,
        draft_type=AgentConfigDraftType.DRAFT,
        draft_owner_key="",
        config_snapshot=AgentSoulConfig(),
    )
    sqlite_session.add_all([agent, draft])
    sqlite_session.commit()
    agent_id = agent.id
    draft_id = draft.id

    def refuse_commit(session: Session) -> None:
        """Flush staged deletes then fail before the transaction commits."""
        session.flush()
        raise RuntimeError("purge commit failed")

    if failure_stage == "delete":
        sqlite_session.execute(
            text(
                "CREATE TRIGGER reject_agent_purge BEFORE DELETE ON agents "
                "BEGIN SELECT RAISE(ABORT, 'purge delete failed'); END"
            )
        )
        sqlite_session.commit()
        error = IntegrityError
    else:
        event.listen(sqlite_session_factory, "before_commit", refuse_commit, once=True)
        error = RuntimeError

    with pytest.raises(error, match=f"purge {failure_stage} failed"):
        collection_repository.purge_archived_agents(tenant_id=agent.tenant_id, agent_ids=[agent_id])

    with sqlite_session_factory() as observer_session:
        assert observer_session.get(Agent, agent_id) is not None
        assert observer_session.get(AgentConfigDraft, draft_id) is not None


_TOOL_FILE_ID = "4d1c2b3a-1111-4111-8111-111111111111"


def _tool_file(tool_file_id: str = _TOOL_FILE_ID, *, tenant_id: str = "tenant-1") -> ToolFile:
    tool_file = ToolFile(
        user_id="account-1",
        tenant_id=tenant_id,
        conversation_id=None,
        file_key=f"tools/{tool_file_id}.docx",
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        name="notes.docx",
        size=128,
    )
    tool_file.id = tool_file_id
    return tool_file


def _snapshot_text(reference: str) -> str:
    return SessionSnapshot(layers={"history": {"messages": [{"content": reference}]}}).model_dump_json()


def test_save_binding_session_snapshot_accepts_canonical_tool_file_reference_across_turns(
    sqlite_session: Session,
    workspace_binding: tuple[AgentWorkspace, AgentWorkspaceBinding],
) -> None:
    _workspace_row, binding = workspace_binding
    tool_file = _tool_file()
    sqlite_session.add(tool_file)
    sqlite_session.flush()
    reference = build_file_reference(record_id=tool_file.id)
    first_snapshot = _snapshot_text(reference)
    repository = AgentWorkspaceRepository(session=sqlite_session)

    repository.save_binding_session_snapshot(
        tenant_id=binding.tenant_id,
        binding_id=binding.id,
        session_snapshot=first_snapshot,
    )
    second_snapshot = _snapshot_text(f"created {reference} for the next turn")
    repository.save_binding_session_snapshot(
        tenant_id=binding.tenant_id,
        binding_id=binding.id,
        session_snapshot=second_snapshot,
    )
    sqlite_session.commit()

    assert binding.session_snapshot == second_snapshot
    reloaded = SessionSnapshot.model_validate_json(binding.session_snapshot)
    assert reloaded.layers["history"]["messages"] == [{"content": f"created {reference} for the next turn"}]


def test_save_binding_session_snapshot_treats_empty_stored_snapshot_as_absent(
    sqlite_session: Session,
    workspace_binding: tuple[AgentWorkspace, AgentWorkspaceBinding],
) -> None:
    _workspace_row, binding = workspace_binding
    binding.session_snapshot = ""
    sqlite_session.commit()
    snapshot = _snapshot_text("plain history")

    AgentWorkspaceRepository(session=sqlite_session).save_binding_session_snapshot(
        tenant_id=binding.tenant_id,
        binding_id=binding.id,
        session_snapshot=snapshot,
    )

    assert binding.session_snapshot == snapshot


def test_save_binding_session_snapshot_rejects_unknown_canonical_reference(
    sqlite_session: Session,
    workspace_binding: tuple[AgentWorkspace, AgentWorkspaceBinding],
) -> None:
    _workspace_row, binding = workspace_binding

    with pytest.raises(UploadFileReferenceNotFoundError) as error:
        AgentWorkspaceRepository(session=sqlite_session).save_binding_session_snapshot(
            tenant_id=binding.tenant_id,
            binding_id=binding.id,
            session_snapshot=_snapshot_text(build_file_reference(record_id=_TOOL_FILE_ID)),
        )

    assert error.value.missing_file_ids == (_TOOL_FILE_ID,)


def test_save_binding_session_snapshot_rejects_foreign_tool_file_reference(
    sqlite_session: Session,
    workspace_binding: tuple[AgentWorkspace, AgentWorkspaceBinding],
) -> None:
    _workspace_row, binding = workspace_binding
    sqlite_session.add(_tool_file(tenant_id="tenant-2"))
    sqlite_session.flush()

    with pytest.raises(UploadFileReferenceNotFoundError) as error:
        AgentWorkspaceRepository(session=sqlite_session).save_binding_session_snapshot(
            tenant_id=binding.tenant_id,
            binding_id=binding.id,
            session_snapshot=_snapshot_text(build_file_reference(record_id=_TOOL_FILE_ID)),
        )

    assert error.value.missing_file_ids == (_TOOL_FILE_ID,)


def test_save_binding_session_snapshot_keeps_explicit_upload_mapping_strict(
    sqlite_session: Session,
    workspace_binding: tuple[AgentWorkspace, AgentWorkspaceBinding],
) -> None:
    _workspace_row, binding = workspace_binding
    sqlite_session.add(_tool_file())
    sqlite_session.flush()

    with pytest.raises(UploadFileReferenceNotFoundError) as error:
        AgentWorkspaceRepository(session=sqlite_session).save_binding_session_snapshot(
            tenant_id=binding.tenant_id,
            binding_id=binding.id,
            session_snapshot=SessionSnapshot(
                layers={
                    "history": {
                        "messages": [{"content": build_file_reference(record_id=_TOOL_FILE_ID)}],
                        "file": {"file_kind": "upload_file", "file_id": _TOOL_FILE_ID},
                    }
                }
            ).model_dump_json(),
        )

    assert error.value.missing_file_ids == (_TOOL_FILE_ID,)


def test_save_binding_session_snapshot_validates_text_reference_that_becomes_upload_mapping(
    sqlite_session: Session,
    workspace_binding: tuple[AgentWorkspace, AgentWorkspaceBinding],
) -> None:
    _workspace_row, binding = workspace_binding
    sqlite_session.add(_tool_file())
    reference = build_file_reference(record_id=_TOOL_FILE_ID)
    binding.session_snapshot = _snapshot_text(reference)
    sqlite_session.commit()

    with pytest.raises(UploadFileReferenceNotFoundError) as error:
        AgentWorkspaceRepository(session=sqlite_session).save_binding_session_snapshot(
            tenant_id=binding.tenant_id,
            binding_id=binding.id,
            session_snapshot=SessionSnapshot(
                layers={
                    "history": {
                        "messages": [{"content": reference}],
                        "file": {"file_kind": "upload_file", "file_id": _TOOL_FILE_ID},
                    }
                }
            ).model_dump_json(),
        )

    assert error.value.missing_file_ids == (_TOOL_FILE_ID,)
