import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from machinery.context import RequestContext
from models.account import Tenant, TenantAccountJoin, TenantAccountRole
from models.agent import (
    AgentConfigDraftType,
    AgentConfigVersionKind,
    AgentDebugConversation,
    AgentSource,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceBinding,
    AgentWorkspaceOwnerType,
)
from models.model import AppMode, Conversation
from services.agent.console_runtime import AgentConsoleRuntime
from tests.helpers.unit.agent_model_factories import (
    make_test_agent,
    make_test_agent_account,
    make_test_agent_app,
    make_test_agent_conversation,
)


def _unexpected_finalize_build_chat(**_kwargs: object) -> None:
    pytest.fail("Chat generation must not invoke build-chat finalization")


@pytest.mark.parametrize("draft_type", [AgentConfigDraftType.DRAFT, AgentConfigDraftType.DEBUG_BUILD])
def test_generate_chat_for_app_uses_distinct_backing_app_for_debug_mapping(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session], draft_type: AgentConfigDraftType
) -> None:
    """Commit the backing App's debug conversation before generating against the admitted App."""
    session = sqlite_session
    app = make_test_agent_app(mode=AppMode.AGENT)
    backing_app = make_test_agent_app(app_id="backing-app-1", mode=AppMode.AGENT)
    agent = make_test_agent(source=AgentSource.AGENT_APP, app_id=app.id)
    agent.backing_app_id = backing_app.id
    account = make_test_agent_account()
    session.add_all([app, backing_app, agent, account])
    session.commit()

    def generate(**kwargs: object) -> dict[str, object]:
        assert kwargs["app_model"] is app
        assert kwargs["user"] is account
        assert kwargs["session"] is session
        assert kwargs["streaming"] is True
        with sqlite_session_factory() as persisted:
            mapping = persisted.scalars(select(AgentDebugConversation)).one()
            assert (mapping.tenant_id, mapping.agent_id, mapping.account_id, mapping.draft_type) == (
                agent.tenant_id,
                agent.id,
                account.id,
                draft_type,
            )
            assert mapping.app_id == backing_app.id
            conversation = persisted.get_one(Conversation, mapping.conversation_id)
            assert conversation.app_id == backing_app.id
            assert conversation.from_account_id == account.id
            assert kwargs["args"] == {"query": "hello", "conversation_id": conversation.id}
        return {"generated": True}

    def collect_resources(**_kwargs: object) -> None:
        pytest.fail("A new debug conversation has no prior binding to collect")

    runtime = AgentConsoleRuntime(
        session_factory=sqlite_session_factory,
        preview_enabled=lambda: True,
        generate=generate,
        finalize_build_chat=_unexpected_finalize_build_chat,
        collect_resources=collect_resources,
    )
    response = runtime.generate_chat_for_app(
        session=session,
        app_model=app,
        user=account,
        args={"query": "hello"},
        draft_type=draft_type,
        conversation_id=None,
        blocking_requested=False,
    )
    assert response == {"generated": True}


class TestAgentPreviewRotation:
    @staticmethod
    def _seed_preview_binding(session: Session, *, app_id: str) -> tuple[AgentDebugConversation, str]:
        """Persist one editor's Preview and its active Conversation-owned Binding."""
        agent = make_test_agent(source=AgentSource.AGENT_APP, app_id="app-1")
        previous = make_test_agent_conversation(conversation_id="old-conversation")
        previous.app_id = app_id
        workspace = AgentWorkspace(
            tenant_id=agent.tenant_id,
            app_id=app_id,
            owner_type=AgentWorkspaceOwnerType.CONVERSATION,
            owner_id=previous.id,
            owner_scope_key="root",
            backend_workspace_ref="backend-workspace-1",
        )
        binding = AgentWorkspaceBinding(
            tenant_id=agent.tenant_id,
            app_id=app_id,
            workspace_id=workspace.id,
            agent_config_version_id="snapshot-1",
            agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
            backend_binding_ref="backend-binding-1",
            agent_id=agent.id,
        )
        previous.agent_workspace_binding_id = binding.id
        mapping = AgentDebugConversation(
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            app_id=app_id,
            account_id="account-1",
            draft_type=AgentConfigDraftType.DRAFT,
            conversation_id=previous.id,
        )
        session.add_all([agent, previous, workspace, binding, mapping])
        session.commit()
        return mapping, binding.id

    def test_rotate_preview_conversation_retires_exact_binding(
        self, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        """Retire the prior App's owner-scoped Binding, then publish collection before generation."""
        session = sqlite_session
        mapping, binding_id = self._seed_preview_binding(session, app_id="old-app")
        events: list[str] = []
        event.listen(session, "after_commit", lambda _session: events.append("commit"))

        def collect_resources(*, tenant_id: str, binding_ids: tuple[str, ...]) -> None:
            assert tenant_id == "tenant-1"
            assert binding_ids == (binding_id,)
            events.append("enqueue")

        def generate(**kwargs: object) -> dict[str, object]:
            assert kwargs["session"] is session
            events.append("generate")
            return {"generated": True}

        runtime = AgentConsoleRuntime(
            session_factory=sqlite_session_factory,
            preview_enabled=lambda: True,
            generate=generate,
            finalize_build_chat=_unexpected_finalize_build_chat,
            collect_resources=collect_resources,
        )
        response = runtime.generate_chat_for_app(
            session=session,
            app_model=make_test_agent_app(mode=AppMode.AGENT),
            user=make_test_agent_account(),
            args={},
            draft_type=AgentConfigDraftType.DRAFT,
            conversation_id=None,
            blocking_requested=False,
        )

        assert response == {"generated": True}
        assert mapping.app_id == "app-1"
        assert mapping.conversation_id != "old-conversation"
        assert session.get_one(Conversation, mapping.conversation_id).app_id == "app-1"
        assert session.get_one(AgentWorkspaceBinding, binding_id).status == AgentWorkingResourceStatus.RETIRED
        assert events == ["commit", "enqueue", "generate"]

    def test_preview_rotation_commit_failure_rolls_back_before_enqueue(
        self, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        """A failed commit rolls back both the conversation mapping and Binding retirement."""
        session = sqlite_session
        mapping, binding_id = self._seed_preview_binding(session, app_id="app-1")
        event.listen(
            session,
            "before_commit",
            lambda _session: (_ for _ in ()).throw(RuntimeError("commit failed")),
        )
        collection_calls: list[tuple[str, tuple[str, ...]]] = []

        def collect_resources(*, tenant_id: str, binding_ids: tuple[str, ...]) -> None:
            collection_calls.append((tenant_id, binding_ids))

        def generate(**_kwargs: object) -> dict[str, object]:
            pytest.fail("Generation must not start after a failed Preview commit")

        runtime = AgentConsoleRuntime(
            session_factory=sqlite_session_factory,
            preview_enabled=lambda: True,
            generate=generate,
            finalize_build_chat=_unexpected_finalize_build_chat,
            collect_resources=collect_resources,
        )
        with pytest.raises(RuntimeError, match="commit failed"):
            runtime.generate_chat_for_app(
                session=session,
                app_model=make_test_agent_app(mode=AppMode.AGENT),
                user=make_test_agent_account(),
                args={},
                draft_type=AgentConfigDraftType.DRAFT,
                conversation_id=None,
                blocking_requested=False,
            )

        assert session.get_one(AgentDebugConversation, mapping.id).conversation_id == "old-conversation"
        assert session.get_one(AgentWorkspaceBinding, binding_id).status == AgentWorkingResourceStatus.ACTIVE
        assert set(session.scalars(select(Conversation.id))) == {"old-conversation"}
        assert collection_calls == []


def test_finalize_build_chat_notifies_resolved_conversation_before_engine_failure(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> None:
    """Commit the Build conversation and invoke on_conversation_resolved even when finalization raises."""
    app = make_test_agent_app(mode=AppMode.AGENT)
    agent = make_test_agent(source=AgentSource.AGENT_APP, app_id=app.id)
    account = make_test_agent_account()
    tenant = Tenant(name="Workspace")
    tenant.id = agent.tenant_id
    membership = TenantAccountJoin(
        tenant_id=tenant.id,
        account_id=account.id,
        role=TenantAccountRole.OWNER,
        current=True,
    )
    sqlite_session.add_all([tenant, app, agent, account, membership])
    sqlite_session.commit()

    resolved_ids: list[str] = []

    def failing_finalize(**kwargs: object) -> None:
        assert resolved_ids == [kwargs["conversation_id"]]
        raise RuntimeError("backend failed")

    runtime = AgentConsoleRuntime(
        session_factory=sqlite_session_factory,
        preview_enabled=lambda: True,
        generate=lambda **_kwargs: pytest.fail("Finalization must not invoke chat generation"),
        finalize_build_chat=failing_finalize,
        collect_resources=lambda **_kwargs: pytest.fail("Finalization must not collect bindings"),
    )
    context = RequestContext(
        request_id="req-1",
        trace_id=None,
        account_id=account.id,
        active_workspace_id=agent.tenant_id,
    )

    with pytest.raises(RuntimeError, match="backend failed"):
        runtime.finalize_build_chat(
            context,
            agent.id,
            external_trace_id="trace-1",
            on_conversation_resolved=resolved_ids.append,
        )

    assert len(resolved_ids) == 1
    with sqlite_session_factory() as persisted:
        mapping = persisted.scalars(select(AgentDebugConversation)).one()
        assert mapping.conversation_id == resolved_ids[0]
