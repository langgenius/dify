from typing import Self

import pytest
from flask import Flask

from controllers.console.agent import roster as roster_controller
from controllers.console.app import completion as completion_controller
from controllers.console.app.error import CompletionRequestError
from tests.helpers.unit.rbac_fakes import RBACDomain


@pytest.fixture(autouse=True)
def rbac_services(monkeypatch: pytest.MonkeyPatch, rbac_domain: RBACDomain) -> None:
    monkeypatch.setattr(roster_controller, "application_services", lambda: rbac_domain)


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
