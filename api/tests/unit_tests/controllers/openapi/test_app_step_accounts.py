"""Choosing the account of a step: only one the caller sees, of the step's own provider, and nothing else changes."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterator
from typing import Final

import pytest
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import BadRequest

from constants.oauth_bearer import TokenType
from controllers.openapi import app_step_accounts, app_workflow, tool_providers, trigger_providers
from controllers.openapi._errors import CredentialNotFound, DraftChanged, NodeNotFound, TriggerSubscriptionNotFound
from controllers.openapi._models import StepAccountResponse, StepCredentialPayload, StepSubscriptionPayload
from controllers.openapi.app_step_accounts import StepCredentialApi, StepSubscriptionApi
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.data import AuthContext
from controllers.openapi.auth.subjects import AccountSubject
from core.plugin.entities.plugin_daemon import CredentialType
from core.tools.entities.api_entities import ToolProviderCredentialApiEntity
from events.app_event import app_draft_workflow_was_synced
from models.model import AppMode
from models.workflow import Workflow, WorkflowType
from services.agent.workflow_publish_service import WorkflowAgentPublishService
from services.trigger.api_entities import TriggerProviderSubscriptionApiEntity
from services.workflow_service import WorkflowService
from tests.helpers.unit.model_factories import make_account, make_app, make_tenant
from tests.unit_tests.controllers.openapi.conftest import openapi_handler

_WORKSPACE_ID: Final = "00000000-0000-4000-8000-000000000001"
_APP_ID: Final = "00000000-0000-4000-8000-000000000002"
_ACCOUNT_ID: Final = "00000000-0000-4000-8000-000000000003"
_TOOL_PROVIDER: Final = "langgenius/github/github"
_TRIGGER_PROVIDER: Final = "langgenius/github_trigger/github_trigger"
_STEPS: Final[dict[str, dict[str, str]]] = {
    "search": {"type": "tool", "provider_id": _TOOL_PROVIDER},
    "own": {"type": "tool", "provider_id": _TOOL_PROVIDER, "credential_source": "end_user"},
    "issue": {"type": "trigger-plugin", "provider_id": _TRIGGER_PROVIDER, "subscription_id": ""},
}


def _nodes(**changed: dict[str, str]) -> list[dict[str, object]]:
    return [
        {"id": step_id, "position": {"x": 1, "y": 2}, "data": {**data, **changed.get(step_id, {})}}
        for step_id, data in _STEPS.items()
    ]


@pytest.fixture
def ctx(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> Iterator[Context]:
    service = WorkflowService(sqlite_session_factory)
    for module in (app_step_accounts, app_workflow):
        monkeypatch.setattr(module, "WorkflowService", lambda: service)

    def credentials(_ctx: Context, provider: str) -> list[ToolProviderCredentialApiEntity]:
        assert provider == _TOOL_PROVIDER
        return [
            ToolProviderCredentialApiEntity(
                id="key-1", name="Team key", provider=provider, credential_type=CredentialType.API_KEY
            )
        ]

    def subscriptions(
        _ctx: Context, provider: str, *, provider_verified: bool
    ) -> list[TriggerProviderSubscriptionApiEntity]:
        assert (provider, provider_verified) == (_TRIGGER_PROVIDER, False)
        return [
            TriggerProviderSubscriptionApiEntity(
                id="sub-1",
                name="Repo events",
                provider=provider,
                credential_type=CredentialType.API_KEY,
                credentials={},
                endpoint="https://example.com/triggers/plugin/sub-1",
                parameters={},
                properties={},
                workflows_in_use=0,
            )
        ]

    monkeypatch.setattr(tool_providers, "_credentials", credentials)
    monkeypatch.setattr(trigger_providers, "_list_subscriptions", subscriptions)

    subject = AccountSubject(
        AuthContext(
            token_type=TokenType.OAUTH_ACCOUNT,
            subject_email="tester@example.com",
            subject_issuer="dify:account",
            account_id=uuid.UUID(_ACCOUNT_ID),
            client_id="difyctl",
            token_id=uuid.uuid4(),
            expires_at=None,
        )
    )
    ctx = Context(subject, sqlite_session, {"app_id": _APP_ID}, grant_scopes=frozenset())
    ctx._workspace = make_tenant(tenant_id=_WORKSPACE_ID)
    ctx._app = make_app(app_id=_APP_ID, tenant_id=_WORKSPACE_ID, mode=AppMode.WORKFLOW)
    ctx._caller = make_account(account_id=_ACCOUNT_ID)
    sqlite_session.add(
        Workflow.new(
            tenant_id=_WORKSPACE_ID,
            app_id=_APP_ID,
            type=WorkflowType.WORKFLOW,
            version=Workflow.VERSION_DRAFT,
            graph=json.dumps({"nodes": _nodes(), "edges": []}),
            features='{"opening_statement": "Hello"}',
            created_by=_ACCOUNT_ID,
            environment_variables=[],
            conversation_variables=[],
            rag_pipeline_variables=[],
        )
    )
    sqlite_session.commit()
    # What follows a save, such as giving webhook steps an address, has its own tests.
    with app_draft_workflow_was_synced.muted():
        yield ctx


def _call(view: Callable[..., object], api: object, ctx: Context, node_id: str, body: object) -> StepAccountResponse:
    response = openapi_handler(view)(api, ctx, app_id=_APP_ID, node_id=node_id, body=body)
    assert isinstance(response, StepAccountResponse)
    return response


def _credential(ctx: Context, node_id: str, credential_id: str | None) -> StepAccountResponse:
    body = StepCredentialPayload(credential_id=credential_id)
    return _call(StepCredentialApi.put, StepCredentialApi(), ctx, node_id, body)


def _subscription(ctx: Context, node_id: str, subscription_id: str) -> StepAccountResponse:
    body = StepSubscriptionPayload(subscription_id=subscription_id)
    return _call(StepSubscriptionApi.put, StepSubscriptionApi(), ctx, node_id, body)


def _saved(ctx: Context) -> Workflow:
    ctx.session.expire_all()
    return app_workflow.require_draft(ctx)


def test_a_tool_step_takes_a_credential_and_goes_back_to_the_default(ctx: Context) -> None:
    assert _credential(ctx, "search", "key-1").account == "Team key"
    assert _saved(ctx).graph_dict["nodes"] == _nodes(search={"credential_id": "key-1"})
    assert _saved(ctx).features_dict["opening_statement"] == "Hello"

    assert _credential(ctx, "search", None).account is None
    assert _saved(ctx).graph_dict["nodes"] == _nodes()


def test_a_trigger_step_takes_a_subscription(ctx: Context) -> None:
    assert _subscription(ctx, "issue", "sub-1").account == "Repo events"
    assert _saved(ctx).graph_dict["nodes"] == _nodes(issue={"subscription_id": "sub-1"})


@pytest.mark.parametrize(
    ("choose", "refused"),
    [
        pytest.param(lambda ctx: _credential(ctx, "search", "someone-elses"), CredentialNotFound, id="hidden key"),
        pytest.param(
            lambda ctx: _subscription(ctx, "issue", "other"), TriggerSubscriptionNotFound, id="other provider"
        ),
        pytest.param(lambda ctx: _credential(ctx, "gone", "key-1"), NodeNotFound, id="no step"),
        pytest.param(lambda ctx: _credential(ctx, "issue", "key-1"), BadRequest, id="not a tool"),
        pytest.param(lambda ctx: _subscription(ctx, "search", "sub-1"), BadRequest, id="not a trigger"),
        pytest.param(lambda ctx: _credential(ctx, "own", "key-1"), BadRequest, id="each user's own account"),
    ],
)
def test_a_choice_that_cannot_hold_changes_nothing(
    ctx: Context, choose: Callable[[Context], StepAccountResponse], refused: type[Exception]
) -> None:
    before = _saved(ctx).unique_hash

    with pytest.raises(refused):
        choose(ctx)

    assert _saved(ctx).unique_hash == before


def test_an_edit_made_meanwhile_is_not_overwritten(ctx: Context, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Workflow, "unique_hash", property(lambda _workflow: str(uuid.uuid4())))

    with pytest.raises(DraftChanged):
        _credential(ctx, "search", "key-1")


def test_a_choice_leaves_the_agent_steps_alone(ctx: Context, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(**_kwargs: object) -> set[str]:
        raise AssertionError("this graph may hold an older task than the Agent step's own")

    monkeypatch.setattr(WorkflowAgentPublishService, "sync_agent_bindings_for_draft", refuse)

    assert _credential(ctx, "search", "key-1").account == "Team key"


def test_a_draft_with_two_steps_of_one_id_is_refused(ctx: Context) -> None:
    draft = _saved(ctx)
    draft.graph = json.dumps({"nodes": [*_nodes(), {"id": "search", "data": {"type": "llm"}}], "edges": []})
    ctx.session.commit()

    with pytest.raises(BadRequest, match="more than one node"):
        _credential(ctx, "search", "key-1")
