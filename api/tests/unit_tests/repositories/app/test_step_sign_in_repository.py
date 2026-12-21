import json

import pytest
from sqlalchemy.orm import Session, sessionmaker

from core.plugin.entities.plugin_daemon import CredentialType
from machinery.context import RequestContext
from models.model import App, AppMode
from models.tools import BuiltinToolProvider
from models.trigger import TriggerSubscription
from models.workflow import Workflow, WorkflowType
from repositories.app.step_sign_in_repository import StepSignInRepository
from services.app.console_service import ConsoleAppNotFoundError
from services.app.package_folder_rules import StepAccount
from services.workflow.kept_values import step_identity

_CONTEXT = RequestContext("request-1", None, "account-1", "workspace-1")


def _account(session: Session, name: str, *, workspace_id: str = "workspace-1") -> str:
    row = BuiltinToolProvider(tenant_id=workspace_id, user_id="account-1", provider="google", name=name)
    session.add(row)
    session.commit()
    return row.id


def _tool(step_id: str, credential_id: str | None) -> dict[str, object]:
    data = {"type": "tool", "provider_type": "builtin", "provider_id": "google", "credential_id": credential_id}
    return {"id": step_id, "data": data}


def _app(session: Session, nodes: list[dict[str, object]], *, workspace_id: str = "workspace-1") -> None:
    session.add(
        App(id="app-1", tenant_id=workspace_id, name="a", mode=AppMode.WORKFLOW, enable_site=True, enable_api=True)
    )
    session.add(
        Workflow.new(
            tenant_id=workspace_id,
            app_id="app-1",
            type=WorkflowType.WORKFLOW,
            version=Workflow.VERSION_DRAFT,
            graph=json.dumps({"nodes": nodes, "edges": []}),
            features="{}",
            created_by="account-1",
            environment_variables=[],
            conversation_variables=[],
            rag_pipeline_variables=[],
        )
    )
    session.commit()


def test_each_step_with_its_own_account_is_named(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> None:
    work = _account(sqlite_session, "Work")
    foreign = _account(sqlite_session, "Foreign", workspace_id="workspace-2")
    start: dict[str, object] = {"id": "start", "data": {"type": "start"}}
    _app(
        sqlite_session,
        [start, _tool("search", work), _tool("default", None), _tool("gone", "deleted"), _tool("other", foreign)],
    )

    sign_ins = StepSignInRepository(session_factory=sqlite_session_factory).saved(_CONTEXT, "app-1")

    assert sign_ins.accounts == {
        "search": StepAccount(name="Work", short_id=work[-8:], identity=step_identity(_tool("search", work)["data"]))
    }
    assert sign_ins.typed_keys == {}


def test_only_a_typed_key_is_a_saved_one_and_its_value_is_never_printed(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> None:
    def call(step_id: str, key: str) -> dict[str, object]:
        authorization = {"type": "api-key", "config": {"type": "bearer", "api_key": key}}
        return {"id": step_id, "data": {"type": "http-request", "url": "https://x/a", "authorization": authorization}}

    typed = call("typed", "typed-value")
    _app(sqlite_session, [typed, call("named", "{{#env.KEY#}}")])

    sign_ins = StepSignInRepository(session_factory=sqlite_session_factory).saved(_CONTEXT, "app-1")

    assert {node_id: key.place for node_id, key in sign_ins.typed_keys.items()} == {
        "typed": ("api-key", "bearer", "authorization", "https://x:443")
    }
    assert "typed-value" not in repr(sign_ins)


def test_an_app_of_another_workspace_is_not_found(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> None:
    _app(sqlite_session, [], workspace_id="workspace-2")

    with pytest.raises(ConsoleAppNotFoundError):
        StepSignInRepository(session_factory=sqlite_session_factory).saved(_CONTEXT, "app-1")


def test_a_step_that_names_the_account_of_something_else_shows_none(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> None:
    subscription = TriggerSubscription(
        name="Private trigger",
        tenant_id="workspace-1",
        user_id="account-2",
        provider_id="google/google/google",
        endpoint_id="e-1",
        parameters={},
        properties={},
        credentials={},
        credential_type=CredentialType.API_KEY,
    )
    sqlite_session.add(subscription)
    work = _account(sqlite_session, "Work")

    def trigger(step_id: str, provider_id: str) -> dict[str, object]:
        data = {"type": "trigger-plugin", "provider_id": provider_id, "subscription_id": subscription.id}
        return {"id": step_id, "data": data}

    other = _tool("other", work)
    other["data"] = {"type": "tool", "provider_type": "builtin", "provider_id": "acme/bing/bing", "credential_id": work}
    long_name = {"type": "tool", "provider_id": "langgenius/google/google", "credential_id": work}
    _app(
        sqlite_session,
        [
            _tool("borrows a trigger", subscription.id),
            other,
            {"id": "same provider, long name", "data": long_name},
            trigger("trigger", "google/google/google"),
            trigger("other trigger", "acme/github/github"),
        ],
    )

    accounts = StepSignInRepository(session_factory=sqlite_session_factory).saved(_CONTEXT, "app-1").accounts

    assert {step_id: account.name for step_id, account in accounts.items()} == {
        "same provider, long name": "Work",
        "trigger": "Private trigger",
    }
