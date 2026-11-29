import json
from collections.abc import Iterator
from unittest.mock import MagicMock, Mock, create_autospec
from uuid import uuid4

import pytest
from dify_agent.protocol.snapshot import SessionSnapshot
from flask import Flask
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker
from sqlalchemy.sql import ClauseElement, Executable
from typing_extensions import TypedDict

from core.workflow.nodes.agent_v2.session_store import (
    WorkflowAgentSessionScope,
    WorkflowAgentWorkspaceStore,
    resolve_workflow_agent_workspace_owner_scope,
)
from enums.agent import WorkflowAgentBindingType
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from models.agent import (
    WORKFLOW_EXECUTION_BINDING_VERSION,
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
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import AgentSoulConfig, AgentSoulModelConfig, WorkflowNodeJobConfig
from models.agent_runtime_contracts import WorkflowAgentBindingError
from models.enums import CreatorUserRole, WorkflowRunTriggeredFrom
from models.workflow import WorkflowNodeExecutionModel, WorkflowNodeExecutionTriggeredFrom, WorkflowRun, WorkflowType
from repositories.agent.runtime_repository import WorkflowAgentBindingResolver, WorkflowAgentExecutionRepository
from repositories.agent.workflow_binding_repository import WorkflowAgentBindingRepository
from services.agent.workspace_service import AgentWorkspaceService
from services.workflow.contracts import WorkflowBindingScope


class _ResolverIds(TypedDict, closed=True):
    """Exact owner identifiers accepted by the resolver's keyword boundary."""

    tenant_id: str
    app_id: str
    workflow_id: str
    node_id: str


class _ChatflowResolverIds(TypedDict, closed=True):
    """Resolver owner identifiers with an explicit Chatflow conversation."""

    tenant_id: str
    app_id: str
    workflow_id: str
    node_id: str
    conversation_id: str


@pytest.fixture
def binding_resolver(sqlite_session_factory: sessionmaker[Session]) -> WorkflowAgentBindingResolver:
    return WorkflowAgentBindingResolver(sqlite_session_factory)


@pytest.mark.parametrize("explicit_worker", [False, True])
def test_node_binding_resolution_uses_injected_database_through_nested_factories(
    app: Flask, monkeypatch: pytest.MonkeyPatch, binding_resolver: WorkflowAgentBindingResolver, explicit_worker: bool
) -> None:
    from clients.agent_backend import AgentBackendRunClient
    from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom, build_dify_run_context
    from enums import DeploymentEdition
    from extensions.ext_application_services import build_application_services
    from extensions.ext_redis import RedisClientWrapper
    from graphon.runtime import RuntimeState, VariablePool
    from models.base import TypeBase
    from services.workflow.execution.adapters.agent_v2.agent_node import DifyAgentNode
    from services.workflow.execution.adapters.node_factory import DifyGraphInitContext, DifyNodeFactory

    # The normal unit-test factory remains bound to its empty database. The
    # configured application/worker uses a second database with these bindings.
    engine = create_engine("sqlite://")
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(
        "clients.agent_backend.factory.create_agent_backend_run_client",
        lambda *args, **kwargs: create_autospec(AgentBackendRunClient, instance=True, spec_set=True),  # noqa: ARG005
    )
    try:
        TypeBase.metadata.create_all(
            engine, tables=[TypeBase.metadata.tables[model.__tablename__] for model in RESOLVER_MODELS]
        )
        ids = _resolve_ids()
        with sessions.begin() as session:
            agent = _agent(tenant_id=ids["tenant_id"])
            session.add(agent)
            session.flush()
            snapshot = _snapshot(tenant_id=ids["tenant_id"], agent_id=agent.id)
            session.add(snapshot)
            session.flush()
            session.add(
                _binding(
                    ids=ids,
                    agent_id=agent.id,
                    snapshot_id=snapshot.id,
                    binding_type=WorkflowAgentBindingType.INLINE_AGENT,
                )
            )
        with pytest.raises(WorkflowAgentBindingError, match="not found"):
            binding_resolver.resolve(**ids)

        services = build_application_services(
            database_client=sessions,
            deployment_edition=DeploymentEdition.COMMUNITY,
            initialization_password="",
            redis=create_autospec(RedisClientWrapper, instance=True, spec_set=True),
        )
        resolver = WorkflowAgentBindingResolver(sessions) if explicit_worker else services.workflow_agent_bindings
        monkeypatch.delitem(app.extensions, "application_services", raising=False)
        context = DifyGraphInitContext(
            workflow_id=ids["workflow_id"],
            graph_config={"nodes": [], "edges": []},
            call_depth=0,
            run_context=build_dify_run_context(
                tenant_id=ids["tenant_id"],
                app_id=ids["app_id"],
                user_id="account",
                user_from=UserFrom.ACCOUNT,
                invoke_from=InvokeFrom.DEBUGGER,
            ),
        )
        with app.app_context():
            factory = DifyNodeFactory.from_graph_init_context(
                graph_init_context=context,
                runtime_state=RuntimeState(workflow_id=ids["workflow_id"], variable_pool=VariablePool(), start_at=0),
                agent_binding_resolver=resolver,
                workflow_runtime=services.workflow_runtime,
            )
            nested = factory.with_runtime_state(
                RuntimeState(workflow_id=ids["workflow_id"], variable_pool=VariablePool(), start_at=0)
            )
            for owner in (factory, nested):
                node = owner.create_node(
                    {"id": ids["node_id"], "data": {"type": "agent", "version": "2", "agent_node_kind": "dify_agent"}}
                )
                assert isinstance(node, DifyAgentNode)
                bundle = node._binding_resolver.resolve(**ids)
                assert bundle.snapshot.id == snapshot.id
                assert inspect(bundle.snapshot).detached

            # Single-node debugging must reach the same injected database,
            # without consulting an installed Flask application container.
            from repositories.workflow.definition_repository import workflow_snapshot
            from services.workflow.execution.adapters.workflow_entry import WorkflowEntry
            from tests.helpers.unit.model_factories import make_workflow

            node_config = {
                "id": ids["node_id"],
                "data": {"type": "agent", "version": "2", "title": "Agent", "agent_node_kind": "dify_agent"},
            }
            workflow = workflow_snapshot(
                make_workflow(
                    tenant_id=ids["tenant_id"],
                    app_id=ids["app_id"],
                    workflow_id=ids["workflow_id"],
                    graph={"nodes": [node_config], "edges": []},
                )
            )
            monkeypatch.setattr(WorkflowEntry, "_run_node_with_layers", Mock())
            node, _ = WorkflowEntry.single_step_run(
                workflow=workflow,
                node_id=ids["node_id"],
                user_id="account",
                user_inputs={},
                variable_pool=VariablePool(),
                agent_binding_resolver=resolver,
                workflow_runtime=services.workflow_runtime,
            )
            assert isinstance(node, DifyAgentNode)
            assert node._binding_resolver.resolve(**ids).snapshot.id == snapshot.id
            with pytest.raises(ValueError, match="injected binding resolver"):
                WorkflowEntry.single_step_run(
                    workflow=workflow,
                    node_id=ids["node_id"],
                    user_id="account",
                    user_inputs={},
                    variable_pool=VariablePool(),
                    workflow_runtime=services.workflow_runtime,
                )
    finally:
        engine.dispose()


RESOLVER_MODELS = (WorkflowAgentNodeBinding, Agent, AgentConfigSnapshot, AgentConfigRevision)
CHATFLOW_MODELS = (
    *RESOLVER_MODELS,
    AgentWorkspace,
    AgentWorkspaceBinding,
    AgentHomeSnapshot,
    WorkflowNodeExecutionModel,
)


def _conversation_participant(
    session: Session,
    *,
    ids: _ChatflowResolverIds,
    binding: WorkflowAgentNodeBinding,
    snapshot: AgentConfigSnapshot,
    session_generation: str = "",
    session_branch: str = "",
) -> AgentWorkspaceBinding:
    """Given owned config rows, persist one participant in the specified conversation generation."""
    workspace = AgentWorkspace(
        tenant_id=ids["tenant_id"],
        app_id=ids["app_id"],
        owner_type=AgentWorkspaceOwnerType.CONVERSATION,
        owner_id=ids["conversation_id"],
        owner_scope_key=resolve_workflow_agent_workspace_owner_scope(
            tenant_id=ids["tenant_id"],
            app_id=ids["app_id"],
            conversation_id=ids["conversation_id"],
            workflow_run_id=None,
            node_id=ids["node_id"],
            workflow_agent_binding_id=binding.id,
            session_generation=session_generation,
            session_branch=session_branch,
        ).owner_scope_key,
        backend_workspace_ref="workspace-ref",
        status=AgentWorkingResourceStatus.ACTIVE,
        active_guard=1,
    )
    session.add(workspace)
    session.flush()
    participant = AgentWorkspaceBinding(
        tenant_id=ids["tenant_id"],
        app_id=ids["app_id"],
        workspace_id=workspace.id,
        agent_id=snapshot.agent_id,
        agent_config_version_id=snapshot.id,
        agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
        base_home_snapshot_id=snapshot.home_snapshot_id,
        backend_binding_ref="participant-ref",
        status=AgentWorkingResourceStatus.ACTIVE,
        session_snapshot=SessionSnapshot(layers={}).model_dump_json(),
    )
    session.add(participant)
    session.flush()
    return participant


@pytest.mark.parametrize("sqlite_session", [CHATFLOW_MODELS], indirect=True)
@pytest.mark.parametrize("binding_type", [WorkflowAgentBindingType.ROSTER_AGENT, WorkflowAgentBindingType.INLINE_AGENT])
def test_chatflow_keeps_participant_config_and_home_after_agent_update(
    binding_resolver: WorkflowAgentBindingResolver,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    binding_type: WorkflowAgentBindingType,
) -> None:
    ids: _ChatflowResolverIds = {**_resolve_ids(), "conversation_id": str(uuid4())}
    is_roster = binding_type == WorkflowAgentBindingType.ROSTER_AGENT
    agent = _agent(
        tenant_id=ids["tenant_id"],
        scope=AgentScope.ROSTER if is_roster else AgentScope.WORKFLOW_ONLY,
        source=AgentSource.ROSTER if is_roster else AgentSource.WORKFLOW,
    )
    sqlite_session.add(agent)
    sqlite_session.flush()
    original = _snapshot(tenant_id=ids["tenant_id"], agent_id=agent.id)
    original.home_snapshot_id = str(uuid4())
    sqlite_session.add(original)
    sqlite_session.flush()
    agent.active_config_snapshot_id = original.id
    binding = _binding(ids=ids, agent_id=agent.id, snapshot_id=original.id, binding_type=binding_type)
    sqlite_session.add(binding)
    sqlite_session.flush()
    participant = _conversation_participant(sqlite_session, ids=ids, binding=binding, snapshot=original)
    sqlite_session.commit()
    resolver = binding_resolver
    assert resolver.resolve(**ids).snapshot.id == original.id

    published = _snapshot(tenant_id=ids["tenant_id"], agent_id=agent.id)
    published.version = 2
    published.home_snapshot_id = str(uuid4())
    sqlite_session.add(published)
    sqlite_session.flush()
    agent.active_config_snapshot_id = published.id
    if not is_roster:
        binding.current_snapshot_id = published.id
    sqlite_session.commit()

    continuing = resolver.resolve(**ids)
    assert continuing.snapshot.id == original.id
    assert continuing.snapshot.home_snapshot_id == original.home_snapshot_id
    another_chat: _ChatflowResolverIds = {**ids, "conversation_id": str(uuid4())}
    assert resolver.resolve(**another_chat).snapshot.id == published.id
    assert (
        resolver.resolve(
            tenant_id=ids["tenant_id"],
            app_id=ids["app_id"],
            workflow_id=ids["workflow_id"],
            node_id=ids["node_id"],
        ).snapshot.id
        == published.id
    )

    execution = WorkflowNodeExecutionModel(
        tenant_id=ids["tenant_id"],
        app_id=ids["app_id"],
        workflow_id=ids["workflow_id"],
        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
        workflow_run_id=str(uuid4()),
        index=1,
        node_execution_id=str(uuid4()),
        node_id=ids["node_id"],
        node_type="agent",
        title="Agent",
        status=WorkflowNodeExecutionStatus.RUNNING,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=str(uuid4()),
    )
    sqlite_session.add(execution)
    sqlite_session.commit()
    create_binding = MagicMock(side_effect=AssertionError("must reuse the existing participant"))
    monkeypatch.setattr(AgentWorkspaceService, "create_binding", create_binding)
    scope = WorkflowAgentSessionScope(
        **ids,
        workflow_run_id=execution.workflow_run_id,
        node_execution_id=execution.id,
        workflow_agent_binding_id=binding.id,
        agent_id=agent.id,
        agent_config_snapshot_id=continuing.snapshot.id,
    )
    stored = WorkflowAgentWorkspaceStore().load_or_create_node_execution_session(
        scope,
        home_snapshot_id=continuing.snapshot.home_snapshot_id,
    )
    assert stored.binding_id == participant.id
    assert stored.backend_binding_ref == participant.backend_binding_ref
    assert stored.session_snapshot == SessionSnapshot(layers={})
    create_binding.assert_not_called()

    agent.status = AgentStatus.ARCHIVED
    sqlite_session.commit()
    with pytest.raises(WorkflowAgentBindingError, match="not available"):
        resolver.resolve(**ids)


@pytest.mark.parametrize("binding_type", [WorkflowAgentBindingType.ROSTER_AGENT, WorkflowAgentBindingType.INLINE_AGENT])
def test_chatflow_disable_and_reenable_only_pin_the_requested_session_generation(
    sqlite_session: Session, binding_resolver: WorkflowAgentBindingResolver, binding_type: WorkflowAgentBindingType
) -> None:
    """Given an old participant, fresh modes use current config while explicit resumes retain their pin."""
    ids: _ChatflowResolverIds = {**_resolve_ids(), "conversation_id": str(uuid4())}
    is_roster = binding_type is WorkflowAgentBindingType.ROSTER_AGENT
    agent = _agent(
        tenant_id=ids["tenant_id"],
        scope=AgentScope.ROSTER if is_roster else AgentScope.WORKFLOW_ONLY,
        source=AgentSource.ROSTER if is_roster else AgentSource.WORKFLOW,
    )
    sqlite_session.add(agent)
    sqlite_session.flush()
    original = _snapshot(tenant_id=ids["tenant_id"], agent_id=agent.id)
    current = _snapshot(tenant_id=ids["tenant_id"], agent_id=agent.id)
    current.version = 2
    sqlite_session.add_all([original, current])
    sqlite_session.flush()
    agent.active_config_snapshot_id = current.id
    binding = _binding(ids=ids, agent_id=agent.id, snapshot_id=current.id, binding_type=binding_type)
    sqlite_session.add(binding)
    sqlite_session.flush()
    _conversation_participant(sqlite_session, ids=ids, binding=binding, snapshot=original)
    sqlite_session.commit()
    resolver = binding_resolver
    new_generation = str(uuid4())

    assert resolver.resolve(**ids).snapshot.id == original.id
    assert resolver.resolve(**ids, continue_agent_session=False).snapshot.id == current.id
    assert resolver.resolve(**ids, session_generation=new_generation).snapshot.id == current.id
    assert (
        resolver.resolve(
            **ids,
            binding_id=binding.id,
            snapshot_id=original.id,
            continue_agent_session=False,
            session_generation=new_generation,
        ).snapshot.id
        == original.id
    )

    _conversation_participant(
        sqlite_session, ids=ids, binding=binding, snapshot=current, session_generation=new_generation
    )
    latest = _snapshot(tenant_id=ids["tenant_id"], agent_id=agent.id)
    latest.version = 3
    sqlite_session.add(latest)
    sqlite_session.flush()
    agent.active_config_snapshot_id = latest.id
    if not is_roster:
        binding.current_snapshot_id = latest.id
    sqlite_session.commit()

    assert resolver.resolve(**ids, session_generation=new_generation).snapshot.id == current.id
    assert resolver.resolve(**ids, session_generation=str(uuid4())).snapshot.id == latest.id
    assert (
        resolver.resolve(**ids, continue_agent_session=False, session_generation=new_generation).snapshot.id
        == latest.id
    )


def test_disabled_chatflow_repeated_execution_pins_only_its_current_run_generation(
    sqlite_session: Session, binding_resolver: WorkflowAgentBindingResolver
) -> None:
    """Given a participant from this run, repeat visits keep its config without leaking it to other runs."""
    ids: _ChatflowResolverIds = {**_resolve_ids(), "conversation_id": str(uuid4())}
    agent = _agent(tenant_id=ids["tenant_id"], scope=AgentScope.ROSTER, source=AgentSource.ROSTER)
    sqlite_session.add(agent)
    sqlite_session.flush()
    original = _snapshot(tenant_id=ids["tenant_id"], agent_id=agent.id)
    original.home_snapshot_id = str(uuid4())
    current = _snapshot(tenant_id=ids["tenant_id"], agent_id=agent.id)
    current.version = 2
    current.home_snapshot_id = str(uuid4())
    sqlite_session.add_all([original, current])
    sqlite_session.flush()
    agent.active_config_snapshot_id = current.id
    binding = _binding(
        ids=ids, agent_id=agent.id, snapshot_id=current.id, binding_type=WorkflowAgentBindingType.ROSTER_AGENT
    )
    sqlite_session.add(binding)
    sqlite_session.flush()
    generation = str(uuid4())
    run_id = str(uuid4())
    participant = _conversation_participant(
        sqlite_session, ids=ids, binding=binding, snapshot=original, session_generation=generation
    )
    workspace = sqlite_session.get(AgentWorkspace, participant.workspace_id)
    assert workspace is not None
    workspace.owner_type = AgentWorkspaceOwnerType.WORKFLOW_RUN
    workspace.owner_id = run_id
    sqlite_session.commit()
    resolver = binding_resolver

    repeated = resolver.resolve(
        **ids, workflow_run_id=run_id, continue_agent_session=False, session_generation=generation
    )

    assert repeated.snapshot.id == original.id
    assert repeated.snapshot.home_snapshot_id == original.home_snapshot_id
    assert (
        resolver.resolve(
            **ids, workflow_run_id=str(uuid4()), continue_agent_session=False, session_generation=generation
        ).snapshot.id
        == current.id
    )
    assert (
        resolver.resolve(
            **ids, workflow_run_id=run_id, continue_agent_session=False, session_generation=str(uuid4())
        ).snapshot.id
        == current.id
    )


@pytest.mark.parametrize("continue_agent_session", [True, False])
def test_chatflow_config_pin_is_isolated_to_its_parallel_branch(
    sqlite_session: Session, binding_resolver: WorkflowAgentBindingResolver, continue_agent_session: bool
) -> None:
    """Given an active branch participant, only that branch can inherit its config and Home generation."""
    ids: _ChatflowResolverIds = {**_resolve_ids(), "conversation_id": str(uuid4())}
    agent = _agent(tenant_id=ids["tenant_id"], scope=AgentScope.ROSTER, source=AgentSource.ROSTER)
    sqlite_session.add(agent)
    sqlite_session.flush()
    original = _snapshot(tenant_id=ids["tenant_id"], agent_id=agent.id)
    original.home_snapshot_id = str(uuid4())
    current = _snapshot(tenant_id=ids["tenant_id"], agent_id=agent.id)
    current.version = 2
    current.home_snapshot_id = str(uuid4())
    sqlite_session.add_all([original, current])
    sqlite_session.flush()
    agent.active_config_snapshot_id = current.id
    binding = _binding(
        ids=ids, agent_id=agent.id, snapshot_id=current.id, binding_type=WorkflowAgentBindingType.ROSTER_AGENT
    )
    sqlite_session.add(binding)
    sqlite_session.flush()
    generation = str(uuid4())
    run_id = str(uuid4())
    participant = _conversation_participant(
        sqlite_session,
        ids=ids,
        binding=binding,
        snapshot=original,
        session_generation=generation,
        session_branch="a" * 64,
    )
    if not continue_agent_session:
        workspace = sqlite_session.get(AgentWorkspace, participant.workspace_id)
        assert workspace is not None
        workspace.owner_type = AgentWorkspaceOwnerType.WORKFLOW_RUN
        workspace.owner_id = run_id
    sqlite_session.commit()
    resolver = binding_resolver

    same_branch = resolver.resolve(
        **ids,
        workflow_run_id=run_id,
        continue_agent_session=continue_agent_session,
        session_generation=generation,
        session_branch="a" * 64,
    )

    assert same_branch.snapshot.id == original.id
    assert same_branch.snapshot.home_snapshot_id == original.home_snapshot_id
    for branch in ("", "b" * 64):
        other_branch = resolver.resolve(
            **ids,
            workflow_run_id=run_id,
            continue_agent_session=continue_agent_session,
            session_generation=generation,
            session_branch=branch,
        )
        assert other_branch.snapshot.id == current.id
        assert other_branch.snapshot.home_snapshot_id == current.home_snapshot_id


@pytest.mark.parametrize("mismatch", ["tenant", "app", "conversation", "node", "agent", "retired"])
@pytest.mark.parametrize("sqlite_session", [CHATFLOW_MODELS], indirect=True)
def test_chatflow_pin_is_scoped_to_active_conversation_node_participant(
    binding_resolver: WorkflowAgentBindingResolver,
    sqlite_session: Session,
    mismatch: str,
) -> None:
    ids: _ChatflowResolverIds = {**_resolve_ids(), "conversation_id": str(uuid4())}
    agent = _agent(tenant_id=ids["tenant_id"], scope=AgentScope.ROSTER, source=AgentSource.ROSTER)
    sqlite_session.add(agent)
    sqlite_session.flush()
    current = _snapshot(tenant_id=ids["tenant_id"], agent_id=agent.id)
    sqlite_session.add(current)
    sqlite_session.flush()
    agent.active_config_snapshot_id = current.id
    binding = _binding(
        ids=ids, agent_id=agent.id, snapshot_id=current.id, binding_type=WorkflowAgentBindingType.ROSTER_AGENT
    )
    sqlite_session.add(binding)
    sqlite_session.flush()
    participant = _conversation_participant(sqlite_session, ids=ids, binding=binding, snapshot=current)
    participant.agent_config_version_id = str(uuid4())
    workspace = sqlite_session.get(AgentWorkspace, participant.workspace_id)
    assert workspace is not None
    match mismatch:
        case "tenant":
            workspace.tenant_id = str(uuid4())
        case "app":
            workspace.app_id = str(uuid4())
        case "conversation":
            workspace.owner_id = str(uuid4())
        case "node":
            workspace.owner_scope_key = "another-node:another-binding"
        case "agent":
            participant.agent_id = str(uuid4())
        case "retired":
            participant.status = AgentWorkingResourceStatus.RETIRED
    sqlite_session.commit()

    assert binding_resolver.resolve(**ids).snapshot.id == current.id


@pytest.mark.parametrize("version_kind", [AgentConfigVersionKind.DRAFT, AgentConfigVersionKind.SNAPSHOT])
@pytest.mark.parametrize("sqlite_session", [CHATFLOW_MODELS], indirect=True)
def test_chatflow_never_falls_back_from_invalid_pinned_generation(
    binding_resolver: WorkflowAgentBindingResolver,
    sqlite_session: Session,
    version_kind: AgentConfigVersionKind,
) -> None:
    ids: _ChatflowResolverIds = {**_resolve_ids(), "conversation_id": str(uuid4())}
    agent = _agent(tenant_id=ids["tenant_id"], scope=AgentScope.ROSTER, source=AgentSource.ROSTER)
    sqlite_session.add(agent)
    sqlite_session.flush()
    current = _snapshot(tenant_id=ids["tenant_id"], agent_id=agent.id)
    sqlite_session.add(current)
    sqlite_session.flush()
    agent.active_config_snapshot_id = current.id
    binding = _binding(
        ids=ids, agent_id=agent.id, snapshot_id=current.id, binding_type=WorkflowAgentBindingType.ROSTER_AGENT
    )
    sqlite_session.add(binding)
    sqlite_session.flush()
    participant = _conversation_participant(sqlite_session, ids=ids, binding=binding, snapshot=current)
    participant.agent_config_version_kind = version_kind
    participant.agent_config_version_id = str(uuid4())
    sqlite_session.commit()

    with pytest.raises(WorkflowAgentBindingError) as exc_info:
        binding_resolver.resolve(**ids)
    expected = (
        "agent_binding_generation_invalid"
        if version_kind == AgentConfigVersionKind.DRAFT
        else "agent_config_snapshot_not_found"
    )
    assert exc_info.value.error_code == expected


def _resolve_ids() -> _ResolverIds:
    """Return valid owner IDs without admitting unrelated resolver keyword arguments."""
    return {
        "tenant_id": str(uuid4()),
        "app_id": str(uuid4()),
        "workflow_id": str(uuid4()),
        "node_id": "agent-node",
    }


def _agent(
    *,
    tenant_id: str,
    status: AgentStatus = AgentStatus.ACTIVE,
    scope: AgentScope = AgentScope.WORKFLOW_ONLY,
    source: AgentSource = AgentSource.WORKFLOW,
    app_id: str | None = None,
    active_config_snapshot_id: str | None = None,
    active_config_is_published: bool = True,
) -> Agent:
    return Agent(
        tenant_id=tenant_id,
        name=f"Agent {uuid4()}",
        description="",
        role="",
        icon_type=None,
        icon=None,
        icon_background=None,
        scope=scope,
        source=source,
        app_id=app_id,
        backing_app_id=None,
        workflow_id=None,
        workflow_node_id=None,
        active_config_snapshot_id=active_config_snapshot_id,
        active_config_has_model=True,
        active_config_is_published=active_config_is_published,
        status=status,
        created_by=None,
        updated_by=None,
        archived_by=None,
        archived_at=None,
    )


def _snapshot(*, tenant_id: str, agent_id: str) -> AgentConfigSnapshot:
    return AgentConfigSnapshot(
        tenant_id=tenant_id,
        agent_id=agent_id,
        version=1,
        config_snapshot=AgentSoulConfig(
            model=AgentSoulModelConfig(
                plugin_id="langgenius/openai",
                model_provider="openai",
                model="gpt-test",
            )
        ),
        summary=None,
        version_note=None,
        created_by=None,
    )


def _binding(
    *, ids: _ResolverIds | _ChatflowResolverIds, agent_id: str, snapshot_id: str, binding_type: WorkflowAgentBindingType
) -> WorkflowAgentNodeBinding:
    return WorkflowAgentNodeBinding(
        tenant_id=ids["tenant_id"],
        app_id=ids["app_id"],
        workflow_id=ids["workflow_id"],
        workflow_version="draft",
        node_id=ids["node_id"],
        binding_type=binding_type,
        agent_id=agent_id,
        current_snapshot_id=snapshot_id,
        node_job_config=WorkflowNodeJobConfig(),
        created_by=None,
        updated_by=None,
    )


@pytest.fixture
def orm_statements(sqlite_session_factory: sessionmaker[Session]) -> Iterator[list[ClauseElement]]:
    """Record statements executed by the service-owned SQLite sessions."""
    scalar_statements: list[ClauseElement] = []

    def record_statement(execute_state: ORMExecuteState) -> None:
        statement = execute_state.statement
        assert isinstance(statement, ClauseElement)
        scalar_statements.append(statement)

    event.listen(sqlite_session_factory.class_, "do_orm_execute", record_statement)
    try:
        yield scalar_statements
    finally:
        event.remove(sqlite_session_factory.class_, "do_orm_execute", record_statement)


@pytest.mark.parametrize("sqlite_session", [RESOLVER_MODELS], indirect=True)
def test_binding_resolver_returns_detached_binding_bundle(
    binding_resolver: WorkflowAgentBindingResolver,
    sqlite_session: Session,
) -> None:
    ids = _resolve_ids()
    agent = _agent(tenant_id=ids["tenant_id"])
    sqlite_session.add(agent)
    sqlite_session.flush()
    snapshot = _snapshot(tenant_id=ids["tenant_id"], agent_id=agent.id)
    sqlite_session.add(snapshot)
    sqlite_session.flush()
    binding = _binding(
        ids=ids,
        agent_id=agent.id,
        snapshot_id=snapshot.id,
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
    )
    sqlite_session.add(binding)
    sqlite_session.commit()
    bundle = binding_resolver.resolve(**ids)

    assert bundle.binding.id == binding.id
    assert bundle.agent.id == agent.id
    assert bundle.snapshot.id == snapshot.id
    assert inspect(bundle.binding).detached
    assert inspect(bundle.agent).detached
    assert inspect(bundle.snapshot).detached


@pytest.mark.parametrize("sqlite_session", [RESOLVER_MODELS], indirect=True)
def test_binding_resolver_uses_active_snapshot_for_roster_agent(
    binding_resolver: WorkflowAgentBindingResolver,
    sqlite_session: Session,
) -> None:
    ids = _resolve_ids()
    agent = _agent(
        tenant_id=ids["tenant_id"],
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
    )
    sqlite_session.add(agent)
    sqlite_session.flush()
    active_snapshot = _snapshot(tenant_id=ids["tenant_id"], agent_id=agent.id)
    sqlite_session.add(active_snapshot)
    sqlite_session.flush()
    agent.active_config_snapshot_id = active_snapshot.id
    binding = _binding(
        ids=ids,
        agent_id=agent.id,
        snapshot_id=str(uuid4()),
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
    )
    sqlite_session.add(binding)
    sqlite_session.commit()
    bundle = binding_resolver.resolve(**ids)

    assert bundle.snapshot.id == active_snapshot.id


@pytest.mark.parametrize(
    ("binding_type", "scope", "source"),
    [
        (WorkflowAgentBindingType.ROSTER_AGENT, AgentScope.ROSTER, AgentSource.ROSTER),
        (WorkflowAgentBindingType.INLINE_AGENT, AgentScope.WORKFLOW_ONLY, AgentSource.WORKFLOW),
    ],
)
@pytest.mark.parametrize("sqlite_session", [RESOLVER_MODELS], indirect=True)
def test_binding_resolver_uses_pinned_snapshot_for_existing_node_execution(
    binding_resolver: WorkflowAgentBindingResolver,
    sqlite_session: Session,
    orm_statements: list[Executable],
    binding_type: WorkflowAgentBindingType,
    scope: AgentScope,
    source: AgentSource,
) -> None:
    ids = _resolve_ids()
    agent = _agent(
        tenant_id=ids["tenant_id"],
        scope=scope,
        source=source,
        active_config_snapshot_id=str(uuid4()),
    )
    sqlite_session.add(agent)
    sqlite_session.flush()
    pinned_snapshot = _snapshot(tenant_id=ids["tenant_id"], agent_id=agent.id)
    sqlite_session.add(pinned_snapshot)
    sqlite_session.flush()
    binding = _binding(
        ids=ids,
        agent_id=agent.id,
        snapshot_id=str(uuid4()),
        binding_type=binding_type,
    )
    sqlite_session.add(binding)
    sqlite_session.commit()
    bundle = binding_resolver.resolve(
        **ids,
        binding_id=binding.id,
        snapshot_id=pinned_snapshot.id,
    )

    assert bundle.snapshot.id == pinned_snapshot.id
    first_statement = orm_statements[0]
    last_statement = orm_statements[-1]
    assert isinstance(first_statement, ClauseElement)
    assert isinstance(last_statement, ClauseElement)
    first_params = first_statement.compile().params
    last_params = last_statement.compile().params
    assert first_params is not None
    assert binding.id in first_params.values()
    assert last_params is not None
    assert pinned_snapshot.id in last_params.values()


@pytest.mark.parametrize("sqlite_session", [RESOLVER_MODELS], indirect=True)
def test_binding_resolver_does_not_fallback_from_an_explicit_empty_snapshot(
    binding_resolver: WorkflowAgentBindingResolver,
    sqlite_session: Session,
) -> None:
    ids = _resolve_ids()
    agent = _agent(
        tenant_id=ids["tenant_id"],
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
    )
    sqlite_session.add(agent)
    sqlite_session.flush()
    active_snapshot = _snapshot(tenant_id=ids["tenant_id"], agent_id=agent.id)
    sqlite_session.add(active_snapshot)
    sqlite_session.flush()
    agent.active_config_snapshot_id = active_snapshot.id
    binding = _binding(
        ids=ids,
        agent_id=agent.id,
        snapshot_id=str(uuid4()),
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
    )
    sqlite_session.add(binding)
    sqlite_session.commit()
    with pytest.raises(WorkflowAgentBindingError) as exc_info:
        binding_resolver.resolve(**ids, binding_id=binding.id, snapshot_id="")

    assert exc_info.value.error_code == "agent_config_snapshot_not_found"


@pytest.mark.parametrize(
    ("binding_id", "snapshot_id"),
    [("binding-1", None), (None, "snapshot-1")],
)
def test_binding_resolver_rejects_half_pinned_generation(
    binding_resolver: WorkflowAgentBindingResolver,
    binding_id: str | None,
    snapshot_id: str | None,
) -> None:
    with pytest.raises(WorkflowAgentBindingError) as exc_info:
        binding_resolver.resolve(
            **_resolve_ids(),
            binding_id=binding_id,
            snapshot_id=snapshot_id,
        )

    assert exc_info.value.error_code == "agent_binding_generation_invalid"


@pytest.mark.parametrize("sqlite_session", [RESOLVER_MODELS], indirect=True)
def test_binding_resolver_rejects_unpublished_roster_agent(
    binding_resolver: WorkflowAgentBindingResolver,
    sqlite_session: Session,
) -> None:
    ids = _resolve_ids()
    snapshot_id = str(uuid4())
    agent = _agent(
        tenant_id=ids["tenant_id"],
        scope=AgentScope.ROSTER,
        source=AgentSource.IMPORTED,
        app_id=str(uuid4()),
        active_config_snapshot_id=snapshot_id,
        active_config_is_published=False,
    )
    sqlite_session.add(agent)
    sqlite_session.flush()
    binding = _binding(
        ids=ids,
        agent_id=agent.id,
        snapshot_id=snapshot_id,
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
    )
    sqlite_session.add(binding)
    sqlite_session.commit()
    with pytest.raises(WorkflowAgentBindingError) as exc_info:
        binding_resolver.resolve(**ids)

    assert exc_info.value.error_code == "agent_not_available"
    assert "not been published" in str(exc_info.value)


@pytest.mark.parametrize("sqlite_session", [RESOLVER_MODELS], indirect=True)
def test_binding_resolver_requires_publish_provenance_for_active_roster_snapshot(
    binding_resolver: WorkflowAgentBindingResolver,
    sqlite_session: Session,
) -> None:
    ids = _resolve_ids()
    agent = _agent(
        tenant_id=ids["tenant_id"],
        scope=AgentScope.ROSTER,
        source=AgentSource.IMPORTED,
        app_id=str(uuid4()),
        active_config_is_published=False,
    )
    sqlite_session.add(agent)
    sqlite_session.flush()
    snapshot = _snapshot(tenant_id=ids["tenant_id"], agent_id=agent.id)
    sqlite_session.add(snapshot)
    sqlite_session.flush()
    agent.active_config_snapshot_id = snapshot.id
    binding = _binding(
        ids=ids,
        agent_id=agent.id,
        snapshot_id=snapshot.id,
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
    )
    sqlite_session.add_all(
        [
            binding,
            AgentConfigRevision(
                tenant_id=ids["tenant_id"],
                agent_id=agent.id,
                current_snapshot_id=snapshot.id,
                revision=1,
                operation=AgentConfigRevisionOperation.IMPORT_PACKAGE,
            ),
        ]
    )
    sqlite_session.commit()
    with pytest.raises(WorkflowAgentBindingError) as exc_info:
        binding_resolver.resolve(**ids)
    assert exc_info.value.error_code == "agent_not_available"

    sqlite_session.add(
        AgentConfigRevision(
            tenant_id=ids["tenant_id"],
            agent_id=agent.id,
            current_snapshot_id=snapshot.id,
            revision=2,
            operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
        )
    )
    sqlite_session.commit()

    bundle = binding_resolver.resolve(**ids)

    assert bundle.agent.id == agent.id
    assert bundle.snapshot.id == snapshot.id


def test_binding_resolver_raises_when_binding_missing(
    binding_resolver: WorkflowAgentBindingResolver,
) -> None:
    with pytest.raises(WorkflowAgentBindingError) as exc_info:
        binding_resolver.resolve(**_resolve_ids())

    assert exc_info.value.error_code == "agent_binding_not_found"


@pytest.mark.parametrize("sqlite_session", [RESOLVER_MODELS], indirect=True)
def test_binding_resolver_raises_when_agent_archived(
    binding_resolver: WorkflowAgentBindingResolver,
    sqlite_session: Session,
) -> None:
    ids = _resolve_ids()
    agent = _agent(tenant_id=ids["tenant_id"], status=AgentStatus.ARCHIVED)
    sqlite_session.add(agent)
    sqlite_session.flush()
    binding = _binding(
        ids=ids,
        agent_id=agent.id,
        snapshot_id=str(uuid4()),
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
    )
    sqlite_session.add(binding)
    sqlite_session.commit()
    with pytest.raises(WorkflowAgentBindingError) as exc_info:
        binding_resolver.resolve(**ids)

    assert exc_info.value.error_code == "agent_not_available"


@pytest.mark.parametrize("sqlite_session", [RESOLVER_MODELS], indirect=True)
def test_binding_resolver_raises_when_snapshot_missing(
    binding_resolver: WorkflowAgentBindingResolver,
    sqlite_session: Session,
) -> None:
    ids = _resolve_ids()
    agent = _agent(tenant_id=ids["tenant_id"])
    sqlite_session.add(agent)
    sqlite_session.flush()
    binding = _binding(
        ids=ids,
        agent_id=agent.id,
        snapshot_id=str(uuid4()),
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
    )
    sqlite_session.add(binding)
    sqlite_session.commit()
    with pytest.raises(WorkflowAgentBindingError) as exc_info:
        binding_resolver.resolve(**ids)

    assert exc_info.value.error_code == "agent_config_snapshot_not_found"


def test_frozen_run_keeps_its_binding_and_resumes_the_conversations_own_generation(
    sqlite_session: Session, binding_resolver: WorkflowAgentBindingResolver
) -> None:
    ids: _ChatflowResolverIds = {**_resolve_ids(), "conversation_id": str(uuid4())}
    agent = _agent(tenant_id=ids["tenant_id"])
    sqlite_session.add(agent)
    sqlite_session.flush()
    previous = _snapshot(tenant_id=agent.tenant_id, agent_id=agent.id)
    frozen = _snapshot(tenant_id=agent.tenant_id, agent_id=agent.id)
    frozen.version = 2
    sqlite_session.add_all([previous, frozen])
    sqlite_session.flush()
    binding = _binding(
        ids=ids, agent_id=agent.id, snapshot_id=frozen.id, binding_type=WorkflowAgentBindingType.INLINE_AGENT
    )
    sqlite_session.add(binding)
    sqlite_session.flush()
    _conversation_participant(sqlite_session, ids=ids, binding=binding, snapshot=previous)
    run_id = str(uuid4())
    scope = WorkflowBindingScope(
        id=ids["workflow_id"], tenant_id=ids["tenant_id"], app_id=ids["app_id"], version="draft", graph="{}"
    )
    captured = WorkflowAgentBindingRepository(sqlite_session).execution_bindings(scope)
    run = WorkflowRun(
        id=run_id,
        app_id=scope.app_id,
        tenant_id=scope.tenant_id,
        workflow_id=scope.id,
        type=WorkflowType.WORKFLOW,
        version="draft",
        graph=json.dumps({"_agent_bindings": {"execution_id": run_id, "bindings": captured}}),
        status=WorkflowExecutionStatus.RUNNING,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=str(uuid4()),
    )
    sqlite_session.add(run)
    sqlite_session.commit()

    assert binding_resolver.resolve(**ids, workflow_run_id=run_id).snapshot.id == previous.id
    assert (
        binding_resolver.resolve(
            **ids, workflow_run_id=run_id, binding_id=binding.id, snapshot_id=previous.id
        ).snapshot.id
        == previous.id
    )
    assert (
        binding_resolver.resolve(**ids, workflow_run_id=run_id, session_generation=str(uuid4())).snapshot.id
        == frozen.id
    )
    with pytest.raises(WorkflowAgentBindingError, match="Pinned Agent generation differs"):
        binding_resolver.resolve(**ids, workflow_run_id=run_id, binding_id=binding.id, snapshot_id=str(uuid4()))
    with pytest.raises(WorkflowAgentBindingError, match="Pinned Agent generation differs"):
        binding_resolver.resolve(**ids, workflow_run_id=run_id, binding_id=str(uuid4()), snapshot_id=frozen.id)


def test_binding_cleanup_preserves_running_and_paused_executions(sqlite_session_factory: sessionmaker[Session]) -> None:
    repository = WorkflowAgentExecutionRepository(sqlite_session_factory)
    run = WorkflowRun(
        id="run",
        app_id="app",
        tenant_id="tenant",
        workflow_id="published",
        type=WorkflowType.WORKFLOW,
        version="published-v1",
        graph="{}",
        status=WorkflowExecutionStatus.RUNNING,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="owner",
    )

    def binding(version: str, workflow_id: str, node: str, agent: str) -> WorkflowAgentNodeBinding:
        return WorkflowAgentNodeBinding(
            id=f"{workflow_id}-{node}",
            app_id="app",
            tenant_id="tenant",
            workflow_id=workflow_id,
            workflow_version=version,
            node_id=node,
            binding_type=WorkflowAgentBindingType.INLINE_AGENT,
            agent_id=agent,
            current_snapshot_id="snapshot",
            node_job_config=WorkflowNodeJobConfig(),
        )

    capture = binding(WORKFLOW_EXECUTION_BINDING_VERSION, "run", "node", "agent")
    draft = binding("draft", "draft-workflow", "node", "agent")
    other = binding("draft", "draft-workflow", "other", "other-agent")
    owner = {"tenant_id": "tenant", "app_id": "app", "workflow_id": "published", "execution_id": "run"}
    with sqlite_session_factory.begin() as session:
        session.add_all([run, capture, draft, other])
    with sqlite_session_factory.begin() as session:
        definitions = WorkflowAgentBindingRepository(session)
        scope = WorkflowBindingScope(id="draft-workflow", tenant_id="tenant", app_id="app", version="draft", graph="{}")
        assert [item.node_id for item in definitions.lock_bindings(scope, node_ids={"other"})] == ["other"]
        removed = definitions.delete_workflow_bindings(scope)
        assert {item.agent_id for item in removed} == {"agent", "other-agent"}
        assert session.get(WorkflowAgentNodeBinding, "run-node") is not None
        assert definitions.delete_workflow_bindings(scope) == []
    assert repository.finished_agent_ids(**owner) == set()
    with sqlite_session_factory.begin() as session:
        persisted = session.get(WorkflowRun, "run")
        assert persisted is not None
        persisted.status = WorkflowExecutionStatus.PAUSED
    with sqlite_session_factory.begin() as session:
        assert repository.retained_execution_agent_ids(session, "tenant", ["agent", "other-agent"]) == {"agent"}
        assert repository.retained_execution_agent_ids(session, "tenant", []) == set()
    assert repository.finished_agent_ids(**owner) == set()
    with sqlite_session_factory.begin() as session:
        persisted = session.get(WorkflowRun, "run")
        assert persisted is not None
        persisted.status = WorkflowExecutionStatus.SUCCEEDED
    assert repository.finished_agent_ids(**owner) == {"agent"}
    assert repository.finished_agent_ids(**{**owner, "tenant_id": "foreign"}) == set()


def test_freezing_a_workflow_rejects_unavailable_agents_and_missing_snapshots(sqlite_session: Session) -> None:
    ids = _resolve_ids()
    agent = _agent(tenant_id=ids["tenant_id"])
    sqlite_session.add(agent)
    sqlite_session.flush()
    missing = str(uuid4())
    binding = _binding(
        ids=ids, agent_id=agent.id, snapshot_id=missing, binding_type=WorkflowAgentBindingType.INLINE_AGENT
    )
    sqlite_session.add(binding)
    sqlite_session.commit()
    scope = WorkflowBindingScope(
        id=ids["workflow_id"], tenant_id=ids["tenant_id"], app_id=ids["app_id"], version="draft", graph="{}"
    )
    repository = WorkflowAgentBindingRepository(sqlite_session)
    with pytest.raises(WorkflowAgentBindingError, match="config is unavailable"):
        repository.execution_bindings(scope)
    binding.current_snapshot_id = None
    sqlite_session.commit()
    with pytest.raises(WorkflowAgentBindingError, match="config is unavailable"):
        repository.execution_bindings(scope)
    agent.status = AgentStatus.ARCHIVED
    sqlite_session.commit()
    with pytest.raises(WorkflowAgentBindingError, match="Agent is unavailable"):
        repository.execution_bindings(scope)
    assert repository.missing_dataset_ids(ids["tenant_id"], ["legacy-dataset-key", missing]) == [
        "legacy-dataset-key",
        missing,
    ]
