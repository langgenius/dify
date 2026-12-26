import json

import pytest
from sqlalchemy.orm import Session, sessionmaker

from machinery.context import RequestContext
from models.model import App, AppMode
from models.workflow import Workflow, WorkflowType
from repositories.app.step_sign_in_repository import StepSignInRepository
from services.app.console_service import ConsoleAppNotFoundError
from services.workflow.kept_values import step_identity

_CONTEXT = RequestContext("request-1", None, "account-1", "workspace-1")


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


def test_each_step_with_its_own_account_is_found(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> None:
    trigger = {"type": "trigger-plugin", "provider_id": "acme/github/github", "subscription_id": "s-1"}
    start: dict[str, object] = {"id": "start", "data": {"type": "start"}}
    search = _tool("search", "c-1")
    _app(sqlite_session, [start, search, _tool("default", None), {"id": "issue", "data": trigger}])

    sign_ins = StepSignInRepository(session_factory=sqlite_session_factory).saved(_CONTEXT, "app-1")

    assert sign_ins.accounts == {"search": step_identity(search["data"]), "issue": step_identity(trigger)}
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
