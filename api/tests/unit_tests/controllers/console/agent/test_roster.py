import json
from collections.abc import Iterable
from typing import Self

import pytest
from flask import Flask

from controllers.console.agent import roster as roster_controller
from controllers.console.app import completion as completion_controller
from core.logging.context import clear_request_context, get_request_id, get_trace_id, init_request_context
from libs.exception import RelayedHTTPError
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


class _ClosableStream:
    """Iterator wrapper whose ``closed`` flag flips only on explicit ``close()``."""

    def __init__(self, chunks: Iterable[str]) -> None:
        self.closed = False
        self._chunks = iter(chunks)

    def __iter__(self) -> Self:
        return self

    def __next__(self) -> str:
        return next(self._chunks)

    def close(self) -> None:
        self.closed = True


def test_agent_chat_stream_preflight_raises_first_error_event() -> None:
    stream = _ClosableStream(
        [
            "event: ping\n\n",
            (
                'data: {"event":"error","message":"Incorrect API key provided",'
                '"code":"completion_request_error","status":400}\n\n'
            ),
        ]
    )
    with pytest.raises(RelayedHTTPError) as exc_info:
        completion_controller._raise_agent_stream_error_before_response(stream)
    assert exc_info.value.description is not None
    assert "Incorrect API key provided" in exc_info.value.description
    assert exc_info.value.code == 400
    assert exc_info.value.error_code == "completion_request_error"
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


@pytest.mark.parametrize(
    ("external_trace_id", "status"),
    [(None, 429), ("trace-1", 503)],
    ids=["internal-trace-429", "external-trace-503"],
)
def test_agent_stream_error_relays_status_and_correlation_ids(
    app: Flask, external_trace_id: str | None, status: int
) -> None:
    payload = {
        "event": "error",
        "code": "backend_failure",
        "status": status,
        "message": "backend failed",
        "conversation_id": "conversation-1",
        "message_id": "message-1",
        "task_id": "task-1",
        "credentials": "must not be relayed",
    }
    response = _ClosableStream([f"data: {json.dumps(payload)}\n\n"])
    init_request_context()
    try:
        expected_details = {
            "conversation_id": "conversation-1",
            "message_id": "message-1",
            "task_id": "task-1",
            "trace_id": external_trace_id or get_trace_id(),
            "request_id": get_request_id(),
        }
        with app.test_request_context(headers={"X-Trace-Id": external_trace_id} if external_trace_id else {}):
            with pytest.raises(RelayedHTTPError) as exc_info:
                completion_controller._raise_agent_stream_error_before_response(response)
        assert exc_info.value.data == {
            "code": "backend_failure",
            "status": status,
            "message": "backend failed",
            "details": expected_details,
        }
        assert response.closed is True
    finally:
        clear_request_context()


@pytest.mark.parametrize(("status", "code", "message"), [(None, None, None), (True, 123, {}), ("503", "", "")])
def test_agent_stream_error_defaults_invalid_fields(status: object, code: object, message: object) -> None:
    clear_request_context()
    payload = {
        "event": "error",
        "status": status,
        "code": code,
        "message": message,
        "conversation_id": False,
        "message_id": 123,
        "task_id": "",
    }
    response = (chunk for chunk in [f"data: {json.dumps(payload)}\n\n"])
    with pytest.raises(RelayedHTTPError) as exc_info:
        completion_controller._raise_agent_stream_error_before_response(response)

    assert exc_info.value.data == {
        "code": "completion_request_error",
        "status": 400,
        "message": "Agent App chat failed.",
    }
