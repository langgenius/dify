from collections.abc import Generator
from dataclasses import dataclass
from datetime import datetime
from inspect import getsource
from typing import Self

import pytest
from flask import Flask
from sqlalchemy.orm import Session
from werkzeug.exceptions import InternalServerError, NotFound

from controllers.console.agent import roster as roster_controller
from controllers.console.agent.roster import (
    AgentAppCopyApi,
    AgentAppListApi,
    AgentInviteOptionsApi,
)
from controllers.console.app import completion as completion_controller
from controllers.console.app.error import CompletionRequestError
from models.account import Account, TenantAccountRole
from models.model import App, AppMode, IconType
from services.app_generate_service import AppGenerateService
from tests.helpers.unit.model_factories import make_account
from tests.helpers.unit.rbac_fakes import RBACDomain
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever


@pytest.fixture(autouse=True)
def rbac_services(monkeypatch: pytest.MonkeyPatch, rbac_domain: RBACDomain) -> None:
    monkeypatch.setattr(roster_controller, "application_services", lambda: rbac_domain)


@dataclass
class _ApplicationServicesStub:
    app_generation: AppGenerateService


@pytest.fixture
def app_generation(monkeypatch: pytest.MonkeyPatch) -> AppGenerateService:
    service = AppGenerateService(knowledge_retrieval=make_knowledge_retriever())
    monkeypatch.setattr(completion_controller, "application_services", lambda: _ApplicationServicesStub(service))
    return service


def test_agent_log_query_values_accepts_repeated_and_indexed_arrays() -> None:
    app = Flask(__name__)

    with app.test_request_context("/?sources=webapp:app-1&sources%5B1%5D=workflow:app-2&sources%5B0%5D=workflow:app-1"):
        assert roster_controller.agent_log_query_values("sources", "source") == [
            "webapp:app-1",
            "workflow:app-1",
            "workflow:app-2",
        ]

    with app.test_request_context("/?source%5B0%5D=workflow:app-3"):
        assert roster_controller.agent_log_query_values("sources", "source") == ["workflow:app-3"]


def _app_detail_obj(**overrides: object) -> App:
    data: dict[str, object] = {
        "id": "app-1",
        "tenant_id": "tenant-1",
        "name": "Iris",
        "description": "Agent app",
        "mode": AppMode.AGENT,
        "icon_type": "emoji",
        "icon": "robot",
        "icon_background": "#fff",
        "enable_site": False,
        "enable_api": False,
        "tracing": None,
        "use_icon_as_answer_icon": False,
        "created_by": "account-1",
        "created_at": datetime(2025, 1, 1),
        "updated_by": "account-1",
        "updated_at": datetime(2025, 1, 1),
        "max_active_requests": 0,
    }
    overrides.pop("bound_agent_id", None)
    data.update(overrides)
    data["icon_type"] = IconType(data["icon_type"])
    app = App()
    for key, value in data.items():
        setattr(app, key, value)
    return app


def _account(*, account_id: str = "account-1", privileged: bool = False, timezone: str | None = None) -> Account:
    return make_account(
        account_id=account_id,
        name="Agent Controller Tester",
        email=f"{account_id}@example.com",
        timezone=timezone,
        role=TenantAccountRole.OWNER if privileged else None,
    )


def test_agent_app_write_routes_do_not_reuse_app_billing_quota() -> None:
    for route_class in (AgentAppListApi, AgentAppCopyApi):
        assert '@cloud_edition_billing_resource_check("apps")' not in getsource(route_class)


def test_agent_list_reads_do_not_require_workspace_preview() -> None:
    for route_class in (AgentAppListApi, AgentInviteOptionsApi):
        assert "RBACPermission.AGENT_PREVIEW, Workspace()" not in getsource(route_class.get)


def test_agent_app_create_payload_allows_optional_role() -> None:
    omitted = roster_controller.AgentAppCreatePayload.model_validate(
        {"name": "Iris", "description": "Agent app", "icon_type": "emoji", "icon": "robot"}
    )
    blank = roster_controller.AgentAppCreatePayload.model_validate(
        {"name": "Iris", "description": "Agent app", "role": "   ", "icon_type": "emoji", "icon": "robot"}
    )
    assert omitted.role is None
    assert blank.role == ""


def test_agent_chat_stream_preflight_raises_first_error_event() -> None:
    class ClosableStream:
        def __init__(self) -> None:
            self.closed = False
            self._chunks = iter(
                [
                    "event: ping\n\n",
                    (
                        'data: {"event":"error","message":"Incorrect API key provided",'
                        '"code":"completion_request_error","status":400}\n\n'
                    ),
                ]
            )

        def __iter__(self) -> Self:
            return self

        def __next__(self) -> str:
            return next(self._chunks)

        def close(self) -> None:
            self.closed = True

    stream = ClosableStream()
    with pytest.raises(CompletionRequestError) as exc_info:
        completion_controller._raise_agent_stream_error_before_response(stream)
    assert exc_info.value.description is not None
    assert "Incorrect API key provided" in exc_info.value.description
    assert stream.closed is True


def test_agent_chat_stream_preflight_preserves_first_normal_event() -> None:
    stream = iter(
        ["event: ping\n\n", 'data: {"event":"message","answer":"hello"}\n\n', 'data: {"event":"message_end"}\n\n']
    )
    wrapped = completion_controller._raise_agent_stream_error_before_response(stream)
    assert list(wrapped) == [
        "event: ping\n\n",
        'data: {"event":"message","answer":"hello"}\n\n',
        'data: {"event":"message_end"}\n\n',
    ]


def test_drain_streaming_generate_response_returns_on_message_end() -> None:
    closed: list[bool] = []

    def generate_response() -> Generator[str]:
        try:
            yield "event: ping\n\n"
            yield 'data: {"event":"message","answer":"working"}\n\n'
            yield 'data: {"event":"message_end","message_id":"msg-1"}\n\n'
        finally:
            closed.append(True)

    # Retain the generator so garbage collection cannot satisfy the cleanup assertion.
    response = generate_response()
    assert completion_controller._drain_streaming_generate_response(response) is None
    assert closed == [True]


def test_drain_streaming_generate_response_maps_error_event() -> None:
    response = (chunk for chunk in ['data: {"event":"error","message":"backend failed"}\n\n'])
    with pytest.raises(CompletionRequestError, match="backend failed"):
        completion_controller._drain_streaming_generate_response(response)


def test_drain_streaming_generate_response_raises_when_stream_ends_early() -> None:
    response = (chunk for chunk in ['data: {"event":"message","answer":"working"}\n\n'])
    with pytest.raises(CompletionRequestError, match="did not complete"):
        completion_controller._drain_streaming_generate_response(response)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (completion_controller.services.errors.conversation.ConversationNotExistsError(), NotFound),
        (
            completion_controller.services.errors.conversation.ConversationCompletedError(),
            completion_controller.ConversationCompletedError,
        ),
        (
            completion_controller.services.errors.app_model_config.AppModelConfigBrokenError(),
            completion_controller.AppUnavailableError,
        ),
        (
            completion_controller.ProviderTokenNotInitError("not initialized"),
            completion_controller.ProviderNotInitializeError,
        ),
        (completion_controller.QuotaExceededError(), completion_controller.ProviderQuotaExceededError),
        (
            completion_controller.ModelCurrentlyNotSupportError(),
            completion_controller.ProviderModelCurrentlyNotSupportError,
        ),
        (completion_controller.InvokeRateLimitError("rate limited"), completion_controller.InvokeRateLimitHttpError),
        (completion_controller.InvokeError("invoke failed"), completion_controller.CompletionRequestError),
        (RuntimeError("unexpected"), InternalServerError),
    ],
)
def test_agent_chat_helper_maps_generation_errors(
    app_generation: AppGenerateService,
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    expected: type[Exception],
    unbound_session: Session,
) -> None:
    app_model = _app_detail_obj(id="app-1", mode=AppMode.CHAT)
    monkeypatch.setattr(app_generation, "generate", lambda **_: (_ for _ in ()).throw(error))
    with app.test_request_context(json={"inputs": {}, "query": "hello"}):
        with pytest.raises(expected):
            completion_controller._create_chat_message(
                current_user=_account(), app_model=app_model, session=unbound_session
            )
