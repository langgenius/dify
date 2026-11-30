import json
from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from clients.plugin.auth_entities import CredentialCheckResult
from constants.end_user_connections import ConnectionCredentialStatus, CredentialCheckStatus
from core.app.app_config.entities import AppAdditionalFeatures, WorkflowUIBasedAppConfig
from core.app.apps.message_based_app_generator import MessageBasedAppGenerator
from core.app.entities.app_invoke_entities import AdvancedChatAppGenerateEntity, InvokeFrom
from extensions import ext_application_services
from models.end_user_connection import EndUserConnection, SessionConnection
from models.model import App, AppMode, Conversation, EndUser, Message
from models.workflow import Workflow
from services.end_user_connections.errors import (
    ConnectionConfigurationError,
    ConnectionConflictError,
    ConnectionIdentityError,
    ConnectionInvalidCredentialsError,
    ConnectionNotFoundError,
    ConnectionRequiredError,
)
from tests.helpers.end_user_conversation import ConversationHarness, make_conversation_harness
from tests.helpers.end_user_oauth import make_oauth_harness


@pytest.fixture
def harness(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    connection_application_services: ext_application_services.ApplicationServices,
) -> ConversationHarness:
    harness = make_conversation_harness(make_oauth_harness(sqlite_session_factory, monkeypatch))
    services = replace(
        connection_application_services,
        end_user_connection_execution=harness.execution,
        connection_selections=harness.service,
    )
    monkeypatch.setattr(
        ext_application_services,
        "application_services",
        lambda: services,
    )
    return harness


def test_conversations_restore_their_own_last_accepted_choices(harness: ConversationHarness) -> None:
    base = harness.oauth.base
    first = base.service.create_api_key(base.context, base.command("first-secret"))
    second = base.service.create_api_key(base.context, base.command("second-secret"))
    a, b = harness.create_conversation(), harness.create_conversation()
    harness.save(a, {"tool-1": first.id})
    original = harness.run(a, {"tool-1": first.id})
    harness.save(b, {"tool-1": second.id})
    harness.run(b, {"tool-1": second.id})
    base.auth.calls.clear()
    assert harness.run(a).selections[0].connection_id == first.id
    assert harness.run(b).selections[0].connection_id == second.id
    assert len(base.auth.calls) == 2
    harness.save(a, {"tool-1": second.id})
    harness.run(a, {"tool-1": second.id})
    assert harness.run(a).selections[0].connection_id == second.id
    assert original.selections[0].connection_id == first.id
    assert harness.saved(a) == {"tool-1": second.id}


def test_explicit_choices_do_not_merge_missing_nodes_or_select_reuse_nodes(harness: ConversationHarness) -> None:
    base = harness.oauth.base
    with harness.sessions.begin() as session:
        workflow = session.get(Workflow, base.workflow_id)
        assert workflow is not None
        graph = workflow.graph_dict
        independent = deepcopy(graph["nodes"][0])
        independent["id"] = "tool-2"
        child = deepcopy(graph["nodes"][0])
        child["id"] = "child"
        child["data"].update(credential_source="reuse_node", reuse_node_id="tool-1")
        child["data"].pop("end_user_auth")
        graph["nodes"].extend([independent, child])
        workflow.graph = json.dumps(graph)
    a = base.service.create_api_key(base.context, base.command("a"))
    b = base.service.create_api_key(base.context, base.command("b"))
    conversation_id = harness.create_conversation()
    harness.save(conversation_id, {"tool-1": a.id, "tool-2": b.id})
    harness.run(conversation_id, {"tool-1": a.id, "tool-2": b.id})
    assert {item.node_id: item.connection_id for item in harness.run(conversation_id).selections} == {
        "tool-1": a.id,
        "tool-2": b.id,
    }
    with pytest.raises(ConnectionRequiredError):
        harness.run(conversation_id, {"tool-1": b.id})
    for key in ["child", "missing"]:
        with pytest.raises(ConnectionConfigurationError):
            harness.run(conversation_id, {"tool-1": a.id, "tool-2": b.id, key: a.id})
    assert harness.saved(conversation_id) == {"tool-1": a.id, "tool-2": b.id}


def test_republishing_unchanged_requirements_preserves_saved_choices(harness: ConversationHarness) -> None:
    base = harness.oauth.base
    connection = base.service.create_api_key(base.context, base.command())
    conversation_id = harness.create_conversation()
    harness.save(conversation_id, {"tool-1": connection.id})
    accepted = harness.run(conversation_id, {"tool-1": connection.id})
    with harness.sessions.begin() as session:
        old = session.get(Workflow, base.workflow_id)
        assert old is not None
        new = Workflow(
            tenant_id=old.tenant_id,
            app_id=old.app_id,
            type=old.type,
            version="next",
            graph=old.graph,
            _features=old.features,
            created_by=old.created_by,
        )
        session.add(new)
        session.flush()
        base.workflow_id = new.id
        session.execute(sa.update(App).where(App.id == base.context.app_id).values({"workflow_id": new.id}))
    confirmed = harness.run(conversation_id)
    assert confirmed.workflow_id == base.workflow_id
    assert accepted.workflow_id != confirmed.workflow_id
    assert harness.run(conversation_id).workflow_id == confirmed.workflow_id


@pytest.mark.parametrize("change", ["owner", "invalid", "delete"])
def test_reuse_rechecks_connection_ownership_and_validity(harness: ConversationHarness, change: str) -> None:
    base = harness.oauth.base
    connection = base.service.create_api_key(base.context, base.command())
    conversation_id = harness.create_conversation()
    harness.save(conversation_id, {"tool-1": connection.id})
    harness.run(conversation_id, {"tool-1": connection.id})
    with harness.sessions.begin() as session:
        if change == "delete":
            # Mirror the production FK cascade in this SQLite harness.
            session.execute(sa.delete(SessionConnection).where(SessionConnection.connection_id == connection.id))
            session.execute(sa.delete(EndUserConnection).where(EndUserConnection.id == connection.id))
        else:
            values = (
                {"account_id": str(uuid4())} if change == "owner" else {"status": ConnectionCredentialStatus.INVALID}
            )
            session.execute(sa.update(EndUserConnection).where(EndUserConnection.id == connection.id).values(**values))
    if change == "invalid":
        base.auth.result = CredentialCheckResult(
            status=CredentialCheckStatus.INVALID, reason_code=None, retryable=False, checked_at=1
        )
    expected = {
        "owner": ConnectionNotFoundError,
        "invalid": ConnectionInvalidCredentialsError,
        "delete": ConnectionRequiredError,
    }[change]
    with pytest.raises(expected):
        harness.run(conversation_id)


def test_reused_request_never_overwrites_a_newer_explicit_selection(harness: ConversationHarness) -> None:
    base = harness.oauth.base
    first = base.service.create_api_key(base.context, base.command("a"))
    second = base.service.create_api_key(base.context, base.command("b"))
    conversation_id = harness.create_conversation()
    harness.save(conversation_id, {"tool-1": first.id})
    harness.run(conversation_id, {"tool-1": first.id})

    def accept_new_selection() -> None:
        harness.save(conversation_id, {"tool-1": second.id})
        harness.run(conversation_id, {"tool-1": second.id})

    base.auth.on_check = accept_new_selection
    reused = harness.run(conversation_id)
    assert reused.selections[0].connection_id == first.id
    assert harness.saved(conversation_id) == {"tool-1": second.id}


def generate_entity(harness: ConversationHarness, connection_id: str) -> AdvancedChatAppGenerateEntity:
    base = harness.oauth.base
    return AdvancedChatAppGenerateEntity.model_validate(
        {
            "task_id": "task",
            "app_config": WorkflowUIBasedAppConfig(
                tenant_id=base.context.tenant_id,
                app_id=base.context.app_id,
                workflow_id=base.workflow_id,
                app_mode=AppMode.ADVANCED_CHAT,
                additional_features=AppAdditionalFeatures(),
            ),
            "user_id": base.context.end_user_id,
            "inputs": {},
            "query": "hello",
            "files": [],
            "stream": True,
            "invoke_from": InvokeFrom.WEB_APP,
            "connection_context": harness.run(None, {"tool-1": connection_id}),
        }
    )


@pytest.mark.parametrize("deleted", [False, True])
def test_initial_configuration_is_atomic_and_existing_worker_does_not_save(
    harness: ConversationHarness, deleted: bool
) -> None:
    base = harness.oauth.base
    first = base.service.create_api_key(base.context, base.command("a"))
    second = base.service.create_api_key(base.context, base.command("b"))
    entity = generate_entity(harness, first.id)
    if deleted:
        base.service.delete_connection(base.context, first.id)
    with harness.sessions() as session:
        if deleted:
            with pytest.raises(ConnectionConflictError):
                MessageBasedAppGenerator()._init_generate_records(entity, session=session)
            assert session.scalar(sa.select(sa.func.count()).select_from(Conversation)) == 0
            assert session.scalar(sa.select(sa.func.count()).select_from(Message)) == 0
        else:
            conversation, _ = MessageBasedAppGenerator()._init_generate_records(entity, session=session)
            assert harness.saved(conversation.id) == {"tool-1": first.id}
            harness.save(conversation.id, {"tool-1": second.id})
            harness.run(conversation.id, {"tool-1": second.id})
            MessageBasedAppGenerator()._init_generate_records(entity, conversation, session=session)
            assert harness.saved(conversation.id) == {"tool-1": second.id}
            assert harness.run(conversation.id).selections[0].connection_id == second.id


def test_guest_can_restore_only_its_own_choices(harness: ConversationHarness) -> None:
    base = harness.oauth.base
    with harness.sessions.begin() as session:
        session.execute(sa.update(EndUser).where(EndUser.id == base.context.end_user_id).values({"account_id": None}))
    base.context = replace(base.context, account_id=None)
    connection = base.service.create_api_key(base.context, base.command())
    conversation_id = harness.create_conversation()
    harness.save(conversation_id, {"tool-1": connection.id})
    harness.run(conversation_id, {"tool-1": connection.id})
    assert harness.run(conversation_id).selections[0].connection_id == connection.id
    with harness.sessions.begin() as session:
        session.execute(
            sa.update(EndUser).where(EndUser.id == base.context.end_user_id).values({"account_id": str(uuid4())})
        )
    with pytest.raises(ConnectionIdentityError):
        harness.saved(conversation_id)


def test_first_conversation_keeps_accepted_version_after_publication(harness: ConversationHarness) -> None:
    base = harness.oauth.base
    connection = base.service.create_api_key(base.context, base.command())
    entity = generate_entity(harness, connection.id)
    with harness.sessions.begin() as session:
        session.execute(sa.update(App).where(App.id == base.context.app_id).values({"workflow_id": str(uuid4())}))
    with harness.sessions() as session:
        conversation, _ = MessageBasedAppGenerator()._init_generate_records(entity, session=session)
        saved = session.scalar(sa.select(SessionConnection).where(SessionConnection.session_id == conversation.id))
        assert saved is not None
        assert saved.workflow_id == base.workflow_id
        assert saved.connection_id == connection.id


def test_delayed_first_conversation_does_not_overwrite_newer_app_defaults(harness: ConversationHarness) -> None:
    base = harness.oauth.base
    first = base.service.create_api_key(base.context, base.command("a"))
    second = base.service.create_api_key(base.context, base.command("b"))
    entity = generate_entity(harness, first.id)
    harness.save(None, {"tool-1": second.id})
    harness.run(None, {"tool-1": second.id})
    with harness.sessions() as session:
        conversation, _ = MessageBasedAppGenerator()._init_generate_records(entity, session=session)
    assert harness.saved(conversation.id) == {"tool-1": first.id}
    selected = harness.service.get(base.context, None).connections["tool-1"]
    assert selected is not None
    assert selected.id == second.id


def test_workspace_only_run_preserves_saved_configuration_without_preflight(harness: ConversationHarness) -> None:
    from services.end_user_connection_execution_adapters import prepare_web_connection_execution

    base = harness.oauth.base
    selected = base.service.create_api_key(base.context, base.command())
    conversation_id = harness.create_conversation()
    harness.save(conversation_id, {"tool-1": selected.id})
    harness.run(conversation_id, {"tool-1": selected.id})
    base.auth.calls.clear()
    with harness.sessions.begin() as session:
        app = session.get(App, base.context.app_id)
        user = session.get(EndUser, base.context.end_user_id)
        workflow = session.get(Workflow, base.workflow_id)
        assert app is not None
        assert user is not None
        assert workflow is not None
        workflow.graph = json.dumps({"nodes": [], "edges": []})
    assert (
        prepare_web_connection_execution(
            app=app,
            user=user,
            workflow=workflow,
            args={"conversation_id": conversation_id},
        )
        is None
    )
    saved = harness.service.get(base.context, None).connections["tool-1"]
    assert saved is not None
    assert saved.id == selected.id
    assert base.repository.configuration(base.context, conversation_id)[0].connection_id == selected.id
    assert base.auth.calls == []


@pytest.mark.parametrize("field", ["app_id", "from_end_user_id"])
def test_initial_choices_cannot_be_bound_to_another_conversation_owner(
    harness: ConversationHarness, field: str
) -> None:
    base = harness.oauth.base
    selected = base.service.create_api_key(base.context, base.command())
    accepted = harness.run(None, {"tool-1": selected.id})
    conversation_id = harness.create_conversation()
    with harness.sessions() as session:
        conversation = session.get(Conversation, conversation_id)
        assert conversation is not None
        setattr(conversation, field, str(uuid4()))
        with pytest.raises(ConnectionIdentityError):
            base.repository.initialize_conversation_selections(session, accepted, conversation)
    assert harness.saved(conversation_id) == {}


def test_changed_authorization_requirements_need_explicit_saved_choice_confirmation(
    harness: ConversationHarness,
) -> None:
    from services.end_user_connections.errors import ConnectionRevisionChangedError

    base = harness.oauth.base
    selected = base.service.create_api_key(base.context, base.command())
    conversation_id = harness.create_conversation()
    harness.save(conversation_id, {"tool-1": selected.id})
    harness.run(conversation_id, {"tool-1": selected.id})
    with harness.sessions.begin() as session:
        previous = session.get(Workflow, base.workflow_id)
        assert previous is not None
        graph = previous.graph_dict
        graph["nodes"][0]["data"]["end_user_auth"]["purpose"] = "Changed authorization purpose"
        current = Workflow(
            tenant_id=previous.tenant_id,
            app_id=previous.app_id,
            type=previous.type,
            version="changed-authorization",
            graph=json.dumps(graph),
            _features=previous.features,
            created_by=previous.created_by,
        )
        session.add(current)
        session.flush()
        app = session.get(App, previous.app_id)
        assert app is not None
        app.workflow_id = current.id
        base.workflow_id = current.id
    with pytest.raises(ConnectionRevisionChangedError):
        harness.run(conversation_id)
    harness.save(conversation_id, {"tool-1": selected.id})
    assert harness.run(conversation_id).selections[0].connection_id == selected.id
