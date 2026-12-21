import json

import pytest
from sqlalchemy.orm import Session, sessionmaker

from machinery.context import RequestContext
from models.model import App, AppMode
from models.tools import BuiltinToolProvider
from models.workflow import Workflow, WorkflowType
from repositories.app.step_account_repository import StepAccountRepository
from services.app.console_service import ConsoleAppNotFoundError
from services.app.package_folder_rules import StepAccount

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

    accounts = StepAccountRepository(session_factory=sqlite_session_factory).step_accounts(_CONTEXT, "app-1")

    assert accounts == {"search": StepAccount(name="Work", identity=("tool", "builtin", "google", None))}


def test_an_app_of_another_workspace_is_not_found(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> None:
    _app(sqlite_session, [], workspace_id="workspace-2")

    with pytest.raises(ConsoleAppNotFoundError):
        StepAccountRepository(session_factory=sqlite_session_factory).step_accounts(_CONTEXT, "app-1")
