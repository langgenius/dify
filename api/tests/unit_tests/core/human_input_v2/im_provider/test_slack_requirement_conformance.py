from __future__ import annotations

import json
import logging
import threading
from collections import UserDict
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import ClassVar
from urllib.parse import urlencode

import pytest
from pytest_mock import MockerFixture
from slack_sdk.errors import SlackApiError, SlackClientError
from slack_sdk.signature import SignatureVerifier
from slack_sdk.socket_mode.request import SocketModeRequest
from slack_sdk.web import WebClient

from core.human_input import ButtonStyle
from core.human_input_v2.entities import IMProvider
from core.human_input_v2.im_integration.adapters import (
    AuthenticatedIMEvent,
    CorrelationToken,
    CredentialTestFailure,
    CredentialTestFailureKind,
    Directory,
    DirectoryReadFailure,
    EventAcceptance,
    IMStreamStartError,
    MessageAccepted,
    MessageSendingError,
    ProviderUserId,
    ReplacementError,
    ReplacementErrorKind,
    SlackCredentials,
    StaticCardIntent,
    WebhookRequest,
)
from core.human_input_v2.im_integration.adapters import slack as slack_adapter_module
from core.human_input_v2.im_integration.adapters.slack import SlackIMProviderAdapter
from core.human_input_v2.resolved_form import (
    FormPart,
    MarkdownFragment,
    ResolvedForm,
    UserAction,
)

_SIGNING_SECRET = "sanitized-signing-material"


class _SlackResponse(UserDict[str, object]):
    def __init__(self, values: Mapping[str, object], *, headers: Mapping[str, str] | None = None) -> None:
        super().__init__(values)
        self.headers = dict(headers or {})
        self.status_code: int | None = None


class _RecordingConsumer:
    def __init__(self, acceptance: EventAcceptance = EventAcceptance.ACCEPTED) -> None:
        self.acceptance = acceptance
        self.events: list[AuthenticatedIMEvent] = []
        self._lock = threading.Lock()

    def accept(self, event: AuthenticatedIMEvent, *, request_ip_address: str | None = None) -> EventAcceptance:
        del request_ip_address
        with self._lock:
            self.events.append(event)
        return self.acceptance


def _credentials() -> SlackCredentials:
    return SlackCredentials(
        provider=IMProvider.SLACK,
        client_id="sanitized-client-id",
        client_secret="sanitized-client-secret",
        signing_secret=_SIGNING_SECRET,
        bot_token="xoxb-sanitized-placeholder",
        app_token="xapp-sanitized-placeholder",
    )


def _successful_auth_response(team_id: str = "sanitized-team") -> _SlackResponse:
    return _SlackResponse(
        {"ok": True, "team_id": team_id},
        headers={"x-oauth-scopes": "chat:write,users:read,users:read.email"},
    )


def _adapter(mocker: MockerFixture, client: WebClient) -> SlackIMProviderAdapter:
    mocker.patch.object(slack_adapter_module, "WebClient", return_value=client)
    return SlackIMProviderAdapter(_credentials())


def _signed_request(
    body: bytes,
    *,
    content_type: str | None = "application/json",
    received_at: datetime | None = None,
    timestamp_seconds: int | None = None,
    signing_secret: str = _SIGNING_SECRET,
    signature_body: bytes | None = None,
) -> WebhookRequest:
    if received_at is None:
        received_at = datetime.now(tz=UTC).replace(tzinfo=None)
    trusted_receive_time = (
        received_at.replace(tzinfo=UTC) if received_at.tzinfo is None else received_at.astimezone(UTC)
    )
    if timestamp_seconds is None:
        timestamp_seconds = int(trusted_receive_time.timestamp())
    timestamp = str(timestamp_seconds)
    signature = SignatureVerifier(signing_secret).generate_signature(
        timestamp=timestamp,
        body=body if signature_body is None else signature_body,
    )
    assert signature is not None
    headers = [
        ("X-Slack-Request-Timestamp", timestamp),
        ("X-Slack-Signature", signature),
    ]
    if content_type is not None:
        headers.append(("Content-Type", content_type))
    return WebhookRequest(
        method="POST",
        headers=tuple(headers),
        body=body,
        received_at=received_at,
    )


def _card_intent(
    *,
    blocks: tuple[FormPart, ...] = (MarkdownFragment(text="Sanitized rendered content"),),
    actions: tuple[UserAction, ...] | None = None,
    title: str = "Sanitized title",
) -> ResolvedForm:
    if actions is None:
        actions = (UserAction(id="approve", title="Approve", button_style=ButtonStyle.PRIMARY),)
    return ResolvedForm(
        title=title,
        parts=blocks,
        actions=actions,
        legacy_form_content="This value must not be rendered",
    )


def test_credential_test_maps_transport_and_scope_failures_to_safe_results(mocker: MockerFixture) -> None:
    transport_client = mocker.create_autospec(WebClient, instance=True)
    transport_client.auth_test.side_effect = SlackClientError("sanitized transport details")
    with pytest.raises(SlackClientError) as captured:
        _adapter(mocker, transport_client).test_credentials()
    assert captured.value is transport_client.auth_test.side_effect

    scope_client = mocker.create_autospec(WebClient, instance=True)
    scope_client.auth_test.return_value = _SlackResponse(
        {"ok": True, "team_id": "sanitized-team"},
        headers={"X-OAuth-Scopes": "chat:write, users:read"},
    )
    scope_result = _adapter(mocker, scope_client).test_credentials()

    assert scope_result == CredentialTestFailure(
        CredentialTestFailureKind.PERMISSION_DENIED,
        "Slack baseline permissions could not be confirmed.",
        missing_permissions=("users:read.email",),
    )
    scope_client.apps_connections_open.assert_not_called()


@pytest.mark.parametrize(
    ("socket_failure", "expected_kind"),
    [
        (
            SlackApiError(
                "sanitized authentication details",
                response=_SlackResponse({"ok": False, "error": "invalid_auth"}),
            ),
            CredentialTestFailureKind.AUTHENTICATION_REJECTED,
        ),
        (
            SlackApiError(
                "sanitized provider details",
                response=_SlackResponse({"ok": False, "error": "internal_error"}),
            ),
            CredentialTestFailureKind.UNKNOWN,
        ),
        (SlackClientError("sanitized socket transport details"), CredentialTestFailureKind.UNKNOWN),
    ],
    ids=("authentication-rejected", "provider-unknown", "transport-unknown"),
)
def test_credential_test_maps_socket_mode_sdk_failures(
    mocker: MockerFixture,
    socket_failure: SlackClientError,
    expected_kind: CredentialTestFailureKind,
) -> None:
    client = mocker.create_autospec(WebClient, instance=True)
    client.auth_test.return_value = _successful_auth_response()
    client.apps_connections_open.side_effect = socket_failure

    if not isinstance(socket_failure, SlackApiError):
        with pytest.raises(type(socket_failure)) as captured:
            _adapter(mocker, client).test_credentials()
        assert captured.value is socket_failure
        return
    result = _adapter(mocker, client).test_credentials()

    assert isinstance(result, CredentialTestFailure)
    assert result.kind is expected_kind
    assert "sanitized" not in result.reason


@pytest.mark.parametrize(
    "provider_response",
    [
        _SlackResponse({"ok": True}),
        _SlackResponse({"ok": True, "members": [None]}),
        _SlackResponse({"ok": True, "members": [{"profile": {}}]}),
    ],
    ids=("missing-members", "non-object-member", "missing-member-id"),
)
def test_directory_rejects_incomplete_or_invalid_pages(
    mocker: MockerFixture,
    provider_response: _SlackResponse,
) -> None:
    client = mocker.create_autospec(WebClient, instance=True)
    client.users_list.return_value = provider_response

    result = _adapter(mocker, client).directory.read_directory()

    assert isinstance(result, DirectoryReadFailure)
    assert "Slack" in result.reason


def test_directory_skips_non_people_and_normalizes_optional_profile_fields(mocker: MockerFixture) -> None:
    client = mocker.create_autospec(WebClient, instance=True)
    client.users_list.return_value = _SlackResponse(
        {
            "ok": True,
            "members": [
                {"id": "sanitized-deleted", "deleted": True},
                {"id": "sanitized-bot", "is_bot": True},
                {"id": "sanitized-app", "is_app_user": True},
                {"id": "sanitized-user", "profile": "malformed-profile"},
            ],
            "response_metadata": {"next_cursor": ""},
        }
    )

    result = _adapter(mocker, client).directory.read_directory()

    assert isinstance(result, Directory)
    assert len(result.entries) == 1
    assert result.entries[0].provider_user_id == "sanitized-user"
    assert result.entries[0].display_name is None
    assert result.entries[0].email is None


def test_static_replacement_maps_transport_failures_without_workspace_preflight(
    mocker: MockerFixture,
) -> None:
    source_client = mocker.create_autospec(WebClient, instance=True)
    source_client.chat_postMessage.return_value = _SlackResponse(
        {"ok": True, "channel": "sanitized-channel", "ts": "1000.000001"}
    )
    accepted = _adapter(mocker, source_client).dynamic_card_messaging.send_card(
        ProviderUserId("sanitized-user"),
        _card_intent(),
        CorrelationToken("sanitized-correlation"),
    )
    assert isinstance(accepted, MessageAccepted)

    transport_client = mocker.create_autospec(WebClient, instance=True)
    transport_client.chat_update.side_effect = SlackClientError("sanitized transport details")
    transport_result = _adapter(mocker, transport_client).dynamic_card_messaging.replace_with_static(
        accepted.locator,
        StaticCardIntent("Sanitized static content"),
    )

    unconfirmed_client = mocker.create_autospec(WebClient, instance=True)
    unconfirmed_client.chat_update.return_value = _SlackResponse({"ok": False})
    unconfirmed_result = _adapter(mocker, unconfirmed_client).dynamic_card_messaging.replace_with_static(
        accepted.locator,
        StaticCardIntent("Sanitized static content"),
    )

    assert isinstance(transport_result, ReplacementError)
    assert transport_result.kind is ReplacementErrorKind.UNKNOWN
    assert isinstance(unconfirmed_result, ReplacementError)
    assert unconfirmed_result.kind is ReplacementErrorKind.UNKNOWN
    source_client.auth_test.assert_not_called()
    transport_client.auth_test.assert_not_called()
    unconfirmed_client.auth_test.assert_not_called()


@pytest.mark.parametrize(
    ("channel_id", "message_ts"),
    [
        ("", "1000.000001"),
        ("sanitized-channel", "not-a-slack-timestamp"),
    ],
)
def test_message_acceptance_requires_a_persistently_round_trippable_locator(
    mocker: MockerFixture,
    channel_id: str,
    message_ts: str,
) -> None:
    client = mocker.create_autospec(WebClient, instance=True)
    client.auth_test.return_value = _successful_auth_response()
    client.chat_postMessage.return_value = _SlackResponse({"ok": True, "channel": channel_id, "ts": message_ts})
    adapter = _adapter(mocker, client)

    result = adapter.messaging.send_text(ProviderUserId("sanitized-user"), "Sanitized message")

    assert isinstance(result, MessageSendingError)
    client.chat_postMessage.assert_called_once()


def test_webhook_rejects_authenticated_non_post_requests_before_parsing(mocker: MockerFixture) -> None:
    consumer = _RecordingConsumer()
    handler = _adapter(mocker, mocker.create_autospec(WebClient, instance=True)).create_webhook_handler(consumer)
    body = json.dumps({"type": "event_callback", "team_id": "sanitized-team", "event": {"type": "message"}}).encode()
    signed = _signed_request(body, received_at=datetime(2026, 8, 6, 8, tzinfo=UTC))
    request = WebhookRequest(
        method="GET",
        headers=signed.headers,
        body=signed.body,
        received_at=signed.received_at,
    )

    response = handler.handle(request)

    assert response.status_code == 405
    assert consumer.events == []


@pytest.mark.parametrize(
    ("body", "content_type", "expected_status", "expected_events"),
    [
        (b"not-json", "application/json", 400, 0),
        (b"payload=not-json", "application/x-www-form-urlencoded", 400, 0),
        (b"payload=%7B%7D&payload=%7B%7D", "application/x-www-form-urlencoded", 400, 0),
        (b"payload=%5B%5D", "application/x-www-form-urlencoded", 400, 0),
        (json.dumps({"type": "url_verification", "challenge": 1}).encode(), "application/json", 400, 0),
        (
            json.dumps({"type": "event_callback", "event": {"type": "message"}}).encode(),
            "application/json",
            400,
            0,
        ),
        (
            urlencode(
                {
                    "payload": json.dumps(
                        {
                            "type": "block_actions",
                            "team": {"id": "sanitized-team"},
                            "actions": [],
                        }
                    )
                }
            ).encode(),
            "application/x-www-form-urlencoded; charset=utf-8",
            200,
            1,
        ),
    ],
    ids=(
        "malformed-json",
        "malformed-payload-json",
        "duplicate-form-payload",
        "non-object-payload",
        "invalid-challenge",
        "missing-tenant",
        "valid-form-payload",
    ),
)
def test_webhook_parsing_fails_closed_without_partial_consumption(
    mocker: MockerFixture,
    body: bytes,
    content_type: str,
    expected_status: int,
    expected_events: int,
) -> None:
    consumer = _RecordingConsumer()
    handler = _adapter(mocker, mocker.create_autospec(WebClient, instance=True)).create_webhook_handler(consumer)

    response = handler.handle(_signed_request(body, content_type=content_type))

    assert response.status_code == expected_status
    assert len(consumer.events) == expected_events


@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        (
            json.dumps({"type": "event_callback", "team_id": "sanitized-team", "event": {"type": "message"}}).encode(),
            "application/x-www-form-urlencoded",
        ),
        (
            urlencode(
                {"payload": json.dumps({"type": "block_actions", "team": {"id": "sanitized-team"}, "actions": []})}
            ).encode(),
            "application/json",
        ),
        (
            json.dumps({"type": "event_callback", "team_id": "sanitized-team", "event": {"type": "message"}}).encode(),
            "text/plain",
        ),
    ],
    ids=("json-as-form", "form-as-json", "unsupported-media-type"),
)
def test_webhook_dispatches_body_parser_only_by_content_type(
    mocker: MockerFixture,
    body: bytes,
    content_type: str,
) -> None:
    consumer = _RecordingConsumer()
    handler = _adapter(mocker, mocker.create_autospec(WebClient, instance=True)).create_webhook_handler(consumer)

    response = handler.handle(_signed_request(body, content_type=content_type))

    assert response.status_code == 400
    assert consumer.events == []


def test_webhook_rejects_missing_or_duplicate_content_type(mocker: MockerFixture) -> None:
    consumer = _RecordingConsumer()
    handler = _adapter(mocker, mocker.create_autospec(WebClient, instance=True)).create_webhook_handler(consumer)
    body = json.dumps({"type": "event_callback", "team_id": "sanitized-team", "event": {"type": "message"}}).encode()
    missing = _signed_request(body, content_type=None)
    duplicate = _signed_request(body)
    duplicate = WebhookRequest(
        method=duplicate.method,
        headers=(*duplicate.headers, ("content-type", "application/json")),
        body=duplicate.body,
        received_at=duplicate.received_at,
    )

    missing_response = handler.handle(missing)
    duplicate_response = handler.handle(duplicate)

    assert missing_response.status_code == 400
    assert duplicate_response.status_code == 400
    assert consumer.events == []


@pytest.mark.parametrize(
    "verification_failure",
    [ValueError("sanitized verifier value details"), RuntimeError("sanitized verifier runtime details")],
    ids=("expected-sdk-failure", "unexpected-sdk-failure"),
)
def test_webhook_signature_verifier_failures_are_safe_and_unauthenticated(
    mocker: MockerFixture,
    caplog: pytest.LogCaptureFixture,
    verification_failure: Exception,
) -> None:
    consumer = _RecordingConsumer()
    handler = _adapter(mocker, mocker.create_autospec(WebClient, instance=True)).create_webhook_handler(consumer)

    def fail_verification(self: slack_adapter_module.SignatureVerifier, **kwargs: object) -> bool:
        del self, kwargs
        raise verification_failure

    mocker.patch.object(slack_adapter_module.SignatureVerifier, "is_valid", new=fail_verification)
    body = json.dumps({"type": "event_callback", "team_id": "sanitized-team", "event": {"type": "message"}}).encode()

    with caplog.at_level(logging.ERROR, logger=slack_adapter_module.__name__):
        response = handler.handle(_signed_request(body))

    assert response.status_code == 401
    assert consumer.events == []
    assert "sanitized verifier" not in caplog.text


def test_webhook_rejects_duplicate_verification_headers_before_consuming(mocker: MockerFixture) -> None:
    consumer = _RecordingConsumer()
    handler = _adapter(mocker, mocker.create_autospec(WebClient, instance=True)).create_webhook_handler(consumer)
    body = json.dumps({"type": "event_callback", "team_id": "sanitized-team", "event": {"type": "message"}}).encode()
    request = _signed_request(body)
    request = WebhookRequest(
        method=request.method,
        headers=(*request.headers, ("x-slack-signature", "sanitized-duplicate")),
        body=request.body,
        received_at=request.received_at,
    )

    response = handler.handle(request)

    assert response.status_code == 401
    assert consumer.events == []


@pytest.mark.parametrize(
    ("case", "timestamp_delta", "signing_secret", "tamper_body", "expected_status"),
    [
        ("valid", 0, _SIGNING_SECRET, False, 200),
        ("body-tamper", 0, _SIGNING_SECRET, True, 401),
        ("wrong-material", 0, "sanitized-wrong-signing-material", False, 401),
        ("past-boundary", -300, _SIGNING_SECRET, False, 200),
        ("future-boundary", 300, _SIGNING_SECRET, False, 200),
        ("stale", -301, _SIGNING_SECRET, False, 401),
        ("future", 301, _SIGNING_SECRET, False, 401),
    ],
    ids=("valid", "body-tamper", "wrong-material", "past-boundary", "future-boundary", "stale", "future"),
)
def test_sanitized_signed_webhook_structure_obeys_sdk_verification_boundaries(
    mocker: MockerFixture,
    case: str,
    timestamp_delta: int,
    signing_secret: str,
    tamper_body: bool,
    expected_status: int,
) -> None:
    del case
    consumer = _RecordingConsumer()
    handler = _adapter(mocker, mocker.create_autospec(WebClient, instance=True)).create_webhook_handler(consumer)
    signed_body = json.dumps(
        {
            "type": "event_callback",
            "team_id": "sanitized-team",
            "event_id": "sanitized-event",
            "event_time": 1786003200,
            "event": {
                "type": "message",
                "text": "Sanitized content",
                "metadata": {"nested": [1, True, None]},
            },
        },
        separators=(",", ":"),
    ).encode()
    request_body = signed_body + b" " if tamper_body else signed_body
    received_at = datetime(2026, 8, 6, 8)
    received_timestamp = int(received_at.replace(tzinfo=UTC).timestamp())
    request = _signed_request(
        request_body,
        received_at=received_at,
        timestamp_seconds=received_timestamp + timestamp_delta,
        signing_secret=signing_secret,
        signature_body=signed_body,
    )

    response = handler.handle(request)

    assert response.status_code == expected_status
    assert len(consumer.events) == (1 if expected_status == 200 else 0)


def test_webhook_replay_within_freshness_window_remains_consumer_owned(mocker: MockerFixture) -> None:
    consumer = _RecordingConsumer()
    handler = _adapter(mocker, mocker.create_autospec(WebClient, instance=True)).create_webhook_handler(consumer)
    body = json.dumps(
        {
            "type": "event_callback",
            "team_id": "sanitized-team",
            "event_id": "sanitized-replayed-event",
            "event": {"type": "message"},
        },
        separators=(",", ":"),
    ).encode()
    request = _signed_request(body)

    first_response = handler.handle(request)
    second_response = handler.handle(request)

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    assert [event.event_id for event in consumer.events] == [
        "sanitized-replayed-event",
        "sanitized-replayed-event",
    ]


def test_webhook_without_confirmed_event_identity_does_not_synthesize_facts(mocker: MockerFixture) -> None:
    consumer = _RecordingConsumer()
    handler = _adapter(mocker, mocker.create_autospec(WebClient, instance=True)).create_webhook_handler(consumer)
    body = json.dumps(
        {
            "type": "event_callback",
            "team_id": "sanitized-team",
            "event": {"type": "message", "nested": [1, None, {"preserved": True}]},
        }
    ).encode()

    response = handler.handle(_signed_request(body))

    assert response.status_code == 200
    assert len(consumer.events) == 1
    event = consumer.events[0]
    assert event.event_id is None
    assert event.occurred_at is None
    assert json.loads(event.payload) == json.loads(body)


def test_socket_control_frames_and_not_accepted_business_events_are_not_acked(mocker: MockerFixture) -> None:
    consumer = _RecordingConsumer(EventAcceptance.NOT_ACCEPTED)
    control = SocketModeRequest(type="hello", envelope_id="sanitized-control", payload={})
    business = SocketModeRequest(
        type="events_api",
        envelope_id="sanitized-business",
        payload={"team_id": "sanitized-team", "event": {"type": "message"}},
    )

    class _FakeSocketModeClient:
        instances: list[_FakeSocketModeClient] = []

        def __init__(self, **kwargs: object) -> None:
            self.kwargs = kwargs
            self.socket_mode_request_listeners: list[Callable[[object, SocketModeRequest], None]] = []
            self.responses: list[object] = []
            self.closed = False
            self.__class__.instances.append(self)

        def connect(self) -> None:
            listener = self.socket_mode_request_listeners[0]
            listener(self, control)
            listener(self, business)

        def send_socket_mode_response(self, response: object) -> None:
            self.responses.append(response)

        def close(self) -> None:
            self.closed = True

    mocker.patch.object(slack_adapter_module, "SocketModeClient", _FakeSocketModeClient)
    stream = _adapter(mocker, mocker.create_autospec(WebClient, instance=True)).create_stream_handler(consumer)
    assert stream is not None

    stream.start()

    socket_client = _FakeSocketModeClient.instances[0]
    assert socket_client.kwargs["app_token"] == "xapp-sanitized-placeholder"
    assert socket_client.responses == []
    assert socket_client.closed is False
    assert len(consumer.events) == 1

    stream.stop()

    assert socket_client.closed


def test_socket_stop_before_start_opens_no_connection_and_consumes_one_shot(mocker: MockerFixture) -> None:
    socket_client = mocker.patch.object(slack_adapter_module, "SocketModeClient")
    stream = _adapter(mocker, mocker.create_autospec(WebClient, instance=True)).create_stream_handler(
        _RecordingConsumer()
    )
    assert stream is not None

    stream.stop()
    stream.stop()

    socket_client.assert_not_called()
    with pytest.raises(IMStreamStartError):
        stream.start()
    socket_client.assert_not_called()


@pytest.mark.parametrize("disconnect_kind", ["error", "close"])
def test_socket_remote_disconnect_is_observable_without_adapter_lifecycle_transition(
    mocker: MockerFixture,
    caplog: pytest.LogCaptureFixture,
    disconnect_kind: str,
) -> None:
    """Given a remote disconnect, notify listeners without changing the adapter lifecycle state."""
    sensitive_marker = f"sanitized-sensitive-remote-{disconnect_kind}"
    request = SocketModeRequest(
        type="events_api",
        envelope_id="sanitized-business",
        payload={"team_id": "sanitized-team", "event": {"type": "message"}},
    )
    consumer = _RecordingConsumer()

    class _ListenerSocketModeClient:
        instance: ClassVar[_ListenerSocketModeClient | None] = None

        def __init__(
            self,
            *,
            on_error_listeners: list[Callable[[Exception], None]],
            on_close_listeners: list[Callable[[int, str | None], None]],
            **kwargs: object,
        ) -> None:
            del kwargs
            self.on_error_listeners = on_error_listeners
            self.on_close_listeners = on_close_listeners
            self.socket_mode_request_listeners: list[Callable[[object, SocketModeRequest], None]] = []
            self.responses: list[object] = []
            self.closed = False
            self.__class__.instance = self

        def connect(self) -> None:
            return None

        def send_socket_mode_response(self, response: object) -> None:
            self.responses.append(response)

        def close(self) -> None:
            self.closed = True

    mocker.patch.object(slack_adapter_module, "SocketModeClient", _ListenerSocketModeClient)
    stream = _adapter(mocker, mocker.create_autospec(WebClient, instance=True)).create_stream_handler(consumer)
    assert stream is not None

    with caplog.at_level(logging.ERROR, logger=slack_adapter_module.__name__):
        stream.start()
        socket_client = _ListenerSocketModeClient.instance
        assert socket_client is not None
        if disconnect_kind == "error":
            socket_client.on_error_listeners[0](RuntimeError(sensitive_marker))
        else:
            socket_client.on_close_listeners[0](1006, sensitive_marker)
        socket_client.socket_mode_request_listeners[0](socket_client, request)
        stream.stop()

    socket_client = _ListenerSocketModeClient.instance
    assert socket_client is not None
    assert socket_client.closed
    assert len(socket_client.responses) == 1
    assert len(consumer.events) == 1
    assert f"Slack Socket Mode remote {disconnect_kind}" in caplog.text
    assert sensitive_marker not in caplog.text


def test_socket_connect_failure_is_normalized_and_cleans_up_partial_resources(
    mocker: MockerFixture,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Given a connection failure, report the normalized error and close partial resources."""
    sensitive_marker = "sanitized-sensitive-connect-failure"

    class _FailingSocketModeClient:
        instance: ClassVar[_FailingSocketModeClient | None] = None

        def __init__(self, **kwargs: object) -> None:
            del kwargs
            self.socket_mode_request_listeners: list[Callable[[object, SocketModeRequest], None]] = []
            self.connect_calls = 0
            self.closed = False
            self.__class__.instance = self

        def connect(self) -> None:
            self.connect_calls += 1
            raise SlackClientError(sensitive_marker)

        def close(self) -> None:
            self.closed = True

    mocker.patch.object(slack_adapter_module, "SocketModeClient", _FailingSocketModeClient)
    stream = _adapter(mocker, mocker.create_autospec(WebClient, instance=True)).create_stream_handler(
        _RecordingConsumer()
    )
    assert stream is not None

    with caplog.at_level(logging.ERROR, logger=slack_adapter_module.__name__):
        with pytest.raises(IMStreamStartError) as raised:
            stream.start()
        stream.stop()

    socket_client = _FailingSocketModeClient.instance
    assert socket_client is not None
    assert socket_client.connect_calls == 1
    assert socket_client.closed
    assert sensitive_marker not in str(raised.value)
    assert sensitive_marker not in caplog.text


def test_socket_stop_delegates_to_sdk_without_waiting_for_inflight_consumer(mocker: MockerFixture) -> None:
    """Given an active consumer, delegate stop to the SDK without waiting for that consumer."""
    consumer_started = threading.Event()
    release_consumer = threading.Event()
    stop_finished = threading.Event()
    request = SocketModeRequest(
        type="events_api",
        envelope_id="sanitized-business",
        payload={"team_id": "sanitized-team", "event": {"type": "message"}},
    )

    class _BlockingConsumer:
        def __init__(self) -> None:
            self.calls = 0

        def accept(self, event: object, *, request_ip_address: str | None = None) -> EventAcceptance:
            del request_ip_address
            del event
            self.calls += 1
            consumer_started.set()
            assert release_consumer.wait(2)
            return EventAcceptance.ACCEPTED

    consumer = _BlockingConsumer()

    class _FakeSocketModeClient:
        instance: ClassVar[_FakeSocketModeClient | None] = None

        def __init__(self, **kwargs: object) -> None:
            del kwargs
            self.socket_mode_request_listeners: list[Callable[[object, SocketModeRequest], None]] = []
            self.responses: list[object] = []
            self.closed = False
            self.callback_thread: threading.Thread | None = None
            self.__class__.instance = self

        def connect(self) -> None:
            listener = self.socket_mode_request_listeners[0]
            self.callback_thread = threading.Thread(target=listener, args=(self, request))
            self.callback_thread.start()

        def send_socket_mode_response(self, response: object) -> None:
            self.responses.append(response)

        def close(self) -> None:
            self.closed = True

    mocker.patch.object(slack_adapter_module, "SocketModeClient", _FakeSocketModeClient)
    adapter = _adapter(mocker, mocker.create_autospec(WebClient, instance=True))
    stream = adapter.create_stream_handler(consumer)
    assert stream is not None

    stream.start()
    assert consumer_started.wait(2)
    adapter.close()

    def _stop() -> None:
        stream.stop()
        stop_finished.set()

    stop_thread = threading.Thread(target=_stop)
    stop_thread.start()

    assert stop_finished.wait(2)
    socket_client = _FakeSocketModeClient.instance
    assert socket_client is not None
    assert socket_client.closed

    release_consumer.set()
    stop_thread.join(2)
    assert socket_client.callback_thread is not None
    socket_client.callback_thread.join(2)

    assert not stop_thread.is_alive()
    assert not socket_client.callback_thread.is_alive()
    assert stop_finished.is_set()
    assert socket_client.closed
    assert len(socket_client.responses) == 1
    assert consumer.calls == 1
