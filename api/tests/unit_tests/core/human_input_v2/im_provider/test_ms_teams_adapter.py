from __future__ import annotations

import base64
import json
from datetime import datetime
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
import requests
from azure.core.credentials import AccessToken
from azure.core.exceptions import ClientAuthenticationError
from azure.core.pipeline.transport import HttpRequest as AzureHttpRequest
from azure.core.pipeline.transport import RequestsTransportResponse
from botbuilder.schema import ConversationResourceResponse, ResourceResponse
from botframework.connector.auth import ClaimsIdentity
from pytest_mock import MockerFixture
from requests.exceptions import ConnectionError as RequestsConnectionError
from urllib3.response import HTTPResponse

from core.human_input import ButtonStyle
from core.human_input_v2.entities import IMProvider
from core.human_input_v2.im_integration.adapters import (
    AuthenticatedIMEvent,
    CorrelationToken,
    CredentialTestFailure,
    CredentialTestFailureKind,
    CredentialTestSuccess,
    Directory,
    DirectoryReadFailure,
    DynamicCardMessagingError,
    EventAcceptance,
    IMEventConsumer,
    IMEventIngressKind,
    IMWebhookHandler,
    MessageLocator,
    MessageSendingError,
    MSTeamsCredentials,
    ProviderUserId,
    ReplacementError,
    ReplacementErrorKind,
    StaticCardIntent,
    WebhookRequest,
    ms_teams,
)
from core.human_input_v2.im_integration.adapters.entities import CredentialTestRejectedError
from core.human_input_v2.resolved_form import (
    DateInput,
    DateTimeInput,
    FormPart,
    MarkdownFragment,
    ParagraphInput,
    ResolvedForm,
    SelectInput,
    UserAction,
)

_RECEIVED_AT = datetime(2026, 8, 6, 8, 0, 0)
_WEBHOOK_FIXTURE_PATH = Path(__file__).parents[4] / "fixtures" / "im_provider" / "ms_teams_webhook_activity.json"


def _credentials() -> MSTeamsCredentials:
    return MSTeamsCredentials(
        provider=IMProvider.MS_TEAMS,
        tenant_id="11111111-1111-1111-1111-111111111111",
        client_id="22222222-2222-2222-2222-222222222222",
        client_secret="test-only-client-secret",
    )


def _graph_authentication_rejection() -> ClientAuthenticationError:
    response = requests.Response()
    response.status_code = 400
    response._content = b'{"error":"invalid_client","error_codes":[7000215]}'
    return ClientAuthenticationError(
        "test-only rejected credentials",
        response=RequestsTransportResponse(
            AzureHttpRequest("POST", "https://login.microsoftonline.com/test-only-tenant/oauth2/v2.0/token"), response
        ),
    )


class _Consumer:
    def accept(self, event: AuthenticatedIMEvent, *, request_ip_address: str | None = None) -> EventAcceptance:
        del request_ip_address
        del event
        return EventAcceptance.ACCEPTED


class _RecordingConsumer:
    def __init__(self) -> None:
        self.events = []

    def accept(self, event: AuthenticatedIMEvent, *, request_ip_address: str | None = None) -> EventAcceptance:
        del request_ip_address
        self.events.append(event)
        return EventAcceptance.ACCEPTED


class _FailingConsumer:
    def accept(self, event: AuthenticatedIMEvent, *, request_ip_address: str | None = None) -> EventAcceptance:
        del request_ip_address
        del event
        raise RuntimeError("sensitive consumer details")


def _unsigned_token(claims: dict[str, object]) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').rstrip(b"=").decode()
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return f"{header}.{payload}."


def _adapter_with_tokens(
    mocker: MockerFixture, *, graph_claims: dict[str, object], bot_claims: dict[str, object]
) -> tuple[ms_teams.MSTeamsIMProviderAdapter, MagicMock, MagicMock, MagicMock]:
    mocker.patch("core.file.remote_fetcher.make_request", return_value=httpx.Response(404))
    graph_credential = mocker.patch.object(ms_teams, "ClientSecretCredential", autospec=True).return_value
    graph_credential.get_token.return_value = AccessToken(expires_on=2000000000, token=_unsigned_token(graph_claims))
    graph_client = mocker.patch.object(ms_teams.httpx, "Client", autospec=True).return_value
    graph_client.get.return_value = httpx.Response(200, json={"value": []})
    bot_credentials = mocker.patch.object(ms_teams, "_MSTeamsBotCredentials", autospec=True).return_value
    bot_credentials.get_access_token.return_value = _unsigned_token(bot_claims)
    adapter = ms_teams.MSTeamsIMProviderAdapter(_credentials())
    return adapter, graph_credential, graph_client, bot_credentials


def _locator() -> MessageLocator:
    return MessageLocator(
        ms_teams._MSTeamsLocatorPayload(
            v=1,
            p=IMProvider.MS_TEAMS,
            service_url="https://smba.trafficmanager.net/teams/",
            conversation_id="sanitized-conversation",
            activity_id="sanitized-card-activity",
        ).encode()
    )


def _card_intent() -> ResolvedForm:
    return ResolvedForm(
        title="Approval",
        parts=(
            MarkdownFragment(text="Rendered **content**"),
            ParagraphInput(output_variable_name="comment", resolved_default_value="Initial"),
            MarkdownFragment(text="After input"),
        ),
        actions=(
            UserAction(id="approve", title="Approve", button_style=ButtonStyle.PRIMARY),
            UserAction(id="reject", title="Reject", button_style=ButtonStyle.ACCENT),
        ),
        legacy_form_content="This value must not be rendered",
    )


def _custom_card_intent(*, blocks: tuple[FormPart, ...]) -> ResolvedForm:
    return ResolvedForm(
        title="Approval",
        parts=blocks,
        actions=(UserAction(id="approve", title="Approve", button_style=ButtonStyle.DEFAULT),),
        legacy_form_content="This value must not be rendered",
    )


def _teams_activity_body(*, include_event_id: bool = True) -> dict[str, object]:
    activity = json.loads(_WEBHOOK_FIXTURE_PATH.read_text())
    assert isinstance(activity, dict)
    conversation = activity["conversation"]
    channel_data = activity["channelData"]
    assert isinstance(conversation, dict)
    assert isinstance(channel_data, dict)
    tenant = channel_data["tenant"]
    assert isinstance(tenant, dict)
    conversation["tenantId"] = _credentials().tenant_id
    tenant["id"] = _credentials().tenant_id
    if include_event_id:
        activity["id"] = "sanitized-provider-event"
    else:
        activity.pop("id", None)
    return activity


def _webhook_request(activity: dict[str, object]) -> WebhookRequest:
    return WebhookRequest(
        method="POST",
        headers=(
            ("Authorization", "Bearer sanitized-token"),
            ("Content-Type", "application/json; charset=utf-8"),
        ),
        body=json.dumps(activity, separators=(",", ":")).encode(),
        received_at=_RECEIVED_AT,
    )


def _authenticated_webhook_handler(
    mocker: MockerFixture, consumer: IMEventConsumer
) -> tuple[ms_teams.MSTeamsIMProviderAdapter, IMWebhookHandler, MagicMock]:
    adapter, _, _, _ = _adapter_with_tokens(
        mocker,
        graph_claims={
            "aud": "https://graph.microsoft.com",
            "tid": _credentials().tenant_id,
            "roles": ["User.Read.All"],
        },
        bot_claims={
            "aud": "https://api.botframework.com",
            "appid": _credentials().client_id,
            "tid": _credentials().tenant_id,
        },
    )
    authenticate_request = mocker.patch.object(
        ms_teams.JwtTokenValidation,
        "authenticate_request",
        autospec=True,
    )
    authenticate_request.return_value = ClaimsIdentity(
        {"aud": _credentials().client_id, "iss": "https://api.botframework.com"},
        True,
    )
    return adapter, adapter.create_webhook_handler(consumer), authenticate_request


def test_construction_exposes_webhook_only_capabilities_without_provider_io(mocker: MockerFixture) -> None:
    graph_credential = mocker.patch.object(ms_teams, "ClientSecretCredential", autospec=True).return_value
    graph_client = mocker.patch.object(ms_teams.httpx, "Client", autospec=True).return_value
    bot_credentials = mocker.patch.object(ms_teams, "_MSTeamsBotCredentials", autospec=True).return_value
    adapter = ms_teams.MSTeamsIMProviderAdapter(_credentials())

    assert adapter.provider.value == "ms_teams"
    assert adapter.create_webhook_handler(_Consumer()) is not None
    assert adapter.create_stream_handler(_Consumer()) is None
    graph_credential.get_token.assert_not_called()
    graph_client.request.assert_not_called()
    bot_credentials.get_access_token.assert_not_called()

    adapter.close()
    adapter.close()
    assert graph_credential.close.call_count == 2
    assert graph_client.close.call_count == 2


def test_credential_test_confirms_graph_permission_bot_auth_and_tenant(mocker: MockerFixture) -> None:
    adapter, graph_credential, graph_client, bot_credentials = _adapter_with_tokens(
        mocker,
        graph_claims={},
        bot_claims={},
    )
    graph_credential.get_token.return_value = AccessToken(expires_on=2000000000, token="opaque-graph-access-token")
    bot_credentials.get_access_token.return_value = "opaque-bot-access-token"
    graph_client.get.return_value = httpx.Response(200, json={"value": []})

    result = adapter.test_credentials()

    assert result == CredentialTestSuccess(adapter.provider, _credentials().tenant_id)
    graph_client.get.assert_called_once_with(
        "https://graph.microsoft.com/v1.0/users",
        headers={"Authorization": "Bearer opaque-graph-access-token"},
        params={"$select": "id,displayName,mail", "$top": 1},
    )
    bot_credentials.get_access_token.assert_called_once_with()


@pytest.mark.parametrize(
    ("tenant_id", "client_id", "error_number", "provider_code"),
    [
        ("00000000-0000-0000-0000-000000000000", _credentials().client_id, 900021, "AADSTS900021"),
        (_credentials().client_id, _credentials().tenant_id, 90002, "AADSTS90002"),
    ],
    ids=["nonexistent-tenant", "swapped-ids"],
)
@pytest.mark.parametrize("request_id", [None, "MsFT-Request.MixedCase_42"])
def test_credential_test_classifies_real_sdk_tenant_discovery_rejections(
    mocker: MockerFixture,
    tenant_id: str,
    client_id: str,
    error_number: int,
    provider_code: str,
    request_id: str | None,
) -> None:
    credentials = _credentials().model_copy(update={"tenant_id": tenant_id, "client_id": client_id})
    response = requests.Response()
    response.status_code = 400
    response._content = json.dumps(
        {
            "error": "invalid_tenant",
            "error_codes": [error_number],
            "error_description": f"AADSTS7000215: {credentials.client_secret}",
        }
    ).encode()
    if request_id is not None:
        response.headers["x-ms-request-id"] = request_id
    response.raw = HTTPResponse(body=BytesIO(response._content), status=response.status_code, preload_content=False)
    mocker.patch.object(requests.Session, "send", autospec=True, return_value=response)
    adapter = ms_teams.MSTeamsIMProviderAdapter(credentials)
    try:
        with pytest.raises(CredentialTestRejectedError) as captured:
            adapter.test_credentials()
    finally:
        adapter.close()

    result = captured.value.failure
    assert isinstance(result, CredentialTestFailure)
    assert result.kind is CredentialTestFailureKind.AUTHENTICATION_REJECTED
    assert result.provider_error_code == provider_code
    assert result.provider_request_id == request_id
    assert result.http_status == 400
    assert "App Tenant ID" in result.reason
    assert "Microsoft App ID" in result.reason
    assert credentials.client_secret not in repr(result)


@pytest.mark.parametrize("rejected_scope", ["graph", "bot"])
def test_credential_test_rejects_revoked_credentials_after_a_cached_success(
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
    rejected_scope: str,
) -> None:
    credentials_valid = True

    class GraphCredential:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            self.cached = False

        def get_token(self, _scope: str) -> AccessToken:
            if not self.cached and not credentials_valid and rejected_scope == "graph":
                raise _graph_authentication_rejection()
            self.cached = True
            return AccessToken(expires_on=2000000000, token="opaque-graph-token")

        def close(self) -> None:
            pass

    class BotCredentials:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            self.cached = False

        def get_access_token(self) -> str:
            if not self.cached and not credentials_valid and rejected_scope == "bot":
                raise PermissionError("Failed to get access token with error: invalid_client")
            self.cached = True
            return "opaque-bot-token"

    monkeypatch.setattr(ms_teams, "ClientSecretCredential", GraphCredential)
    monkeypatch.setattr(ms_teams, "_MSTeamsBotCredentials", BotCredentials)
    graph_client = mocker.patch.object(ms_teams.httpx, "Client", autospec=True).return_value
    graph_client.get.return_value = httpx.Response(200, json={"value": []})
    adapter = ms_teams.MSTeamsIMProviderAdapter(_credentials())

    assert adapter.test_credentials() == CredentialTestSuccess(IMProvider.MS_TEAMS, _credentials().tenant_id)
    credentials_valid = False
    if rejected_scope == "graph":
        with pytest.raises(CredentialTestRejectedError) as captured:
            adapter.test_credentials()
        rejected = captured.value.failure
    else:
        rejected = adapter.test_credentials()

    assert isinstance(rejected, CredentialTestFailure)
    assert rejected.kind is CredentialTestFailureKind.AUTHENTICATION_REJECTED


def test_credential_test_preserves_the_configured_tenant_identity(mocker: MockerFixture) -> None:
    credentials = MSTeamsCredentials(
        provider=IMProvider.MS_TEAMS,
        tenant_id="AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA",
        client_id="BBBBBBBB-BBBB-BBBB-BBBB-BBBBBBBBBBBB",
        client_secret="test-only-client-secret",
    )
    graph_credential = mocker.patch.object(ms_teams, "ClientSecretCredential", autospec=True).return_value
    graph_credential.get_token.return_value = AccessToken(expires_on=2000000000, token="opaque-graph-access-token")
    graph_client = mocker.patch.object(ms_teams.httpx, "Client", autospec=True).return_value
    graph_client.get.return_value = httpx.Response(200, json={"value": []})
    bot_credentials = mocker.patch.object(ms_teams, "_MSTeamsBotCredentials", autospec=True).return_value
    bot_credentials.get_access_token.return_value = "opaque-bot-access-token"
    adapter = ms_teams.MSTeamsIMProviderAdapter(credentials)

    result = adapter.test_credentials()

    assert result == CredentialTestSuccess(adapter.provider, credentials.tenant_id.lower())


def test_credential_test_propagates_graph_and_bot_execution_failures(
    mocker: MockerFixture, caplog: pytest.LogCaptureFixture
) -> None:
    adapter, graph_credential, graph_client, bot_credentials = _adapter_with_tokens(
        mocker,
        graph_claims={},
        bot_claims={},
    )
    graph_credential.get_token.side_effect = _graph_authentication_rejection()
    with pytest.raises(CredentialTestRejectedError) as captured_rejection:
        adapter.test_credentials()
    graph_rejected = captured_rejection.value.failure
    assert isinstance(graph_rejected, CredentialTestFailure)
    assert graph_rejected.kind is CredentialTestFailureKind.AUTHENTICATION_REJECTED
    assert graph_rejected.provider_error_code == "AADSTS7000215"

    graph_credential.get_token.side_effect = ClientAuthenticationError("AADSTS7000215: not a provider response")
    with pytest.raises(ClientAuthenticationError) as captured_authentication:
        adapter.test_credentials()
    assert captured_authentication.value is graph_credential.get_token.side_effect

    graph_credential.get_token.side_effect = RuntimeError("sensitive graph failure")
    with pytest.raises(RuntimeError) as captured:
        adapter.test_credentials()
    assert captured.value is graph_credential.get_token.side_effect

    graph_credential.get_token.side_effect = None
    graph_client.get.side_effect = httpx.ReadTimeout("sensitive Graph request timeout")
    with pytest.raises(ms_teams.CredentialTestTimeoutError) as captured_timeout:
        adapter.test_credentials()
    assert captured_timeout.value.__cause__ is graph_client.get.side_effect

    graph_client.get.side_effect = None
    bot_credentials.get_access_token.side_effect = RuntimeError("sensitive bot failure")
    with pytest.raises(RuntimeError) as captured:
        adapter.test_credentials()
    assert captured.value is bot_credentials.get_access_token.side_effect
    assert "sensitive graph rejection" not in caplog.text
    assert "sensitive graph failure" not in caplog.text
    assert "sensitive bot failure" not in caplog.text


def test_directory_returns_one_ordered_complete_graph_snapshot(mocker: MockerFixture) -> None:
    adapter, _, graph_client, _ = _adapter_with_tokens(
        mocker,
        graph_claims={
            "aud": "https://graph.microsoft.com",
            "tid": _credentials().tenant_id,
            "roles": ["User.Read.All"],
        },
        bot_claims={
            "aud": "https://api.botframework.com",
            "appid": _credentials().client_id,
            "tid": _credentials().tenant_id,
        },
    )
    graph_client.get.side_effect = [
        httpx.Response(
            200,
            request=httpx.Request("GET", "https://graph.microsoft.com/v1.0/users"),
            json={
                "value": [
                    {"id": "sanitized-user-a", "displayName": "Ada", "mail": "ada@example.test"},
                    {"id": "sanitized-user-b", "displayName": None, "mail": None},
                ],
                "@odata.nextLink": "https://graph.microsoft.com/v1.0/users?$skiptoken=test-only-page",
            },
        ),
        httpx.Response(
            200,
            request=httpx.Request("GET", "https://graph.microsoft.com/v1.0/users"),
            json={"value": [{"id": "sanitized-user-c", "displayName": "Lin", "mail": None}]},
        ),
    ]

    assert hasattr(adapter.directory, "read_directory")
    snapshot = adapter.directory.read_directory()

    assert isinstance(snapshot, Directory)
    assert [(str(entry.provider_user_id), entry.display_name, entry.email) for entry in snapshot.entries] == [
        ("sanitized-user-a", "Ada", "ada@example.test"),
        ("sanitized-user-b", None, None),
        ("sanitized-user-c", "Lin", None),
    ]
    assert graph_client.get.call_count == 2


@pytest.mark.parametrize("status", [200, 500])
def test_directory_reads_avatar_with_provider_authentication(mocker: MockerFixture, status: int) -> None:
    adapter, credential, graph_client, _ = _adapter_with_tokens(
        mocker,
        graph_claims={
            "aud": "https://graph.microsoft.com",
            "tid": _credentials().tenant_id,
            "roles": ["User.Read.All"],
        },
        bot_claims={"aud": "https://api.botframework.com", "appid": _credentials().client_id},
    )
    graph_client.get.return_value = httpx.Response(
        200,
        json={"value": [{"id": "user/with space", "displayName": "Ada"}]},
        request=httpx.Request("GET", "https://graph.microsoft.com/v1.0/users"),
    )
    download = mocker.patch(
        "core.file.remote_fetcher.make_request",
        return_value=httpx.Response(
            status,
            headers={"Content-Type": "image/jpeg"},
            content=b"avatar-image",
            request=httpx.Request("GET", "https://graph.microsoft.com/v1.0/users/user/photo/$value"),
        ),
    )

    result = adapter.directory.read_directory()

    assert download.call_args.args == (
        "GET",
        "https://graph.microsoft.com/v1.0/users/user%2Fwith%20space/photo/$value",
    )
    assert download.call_args.kwargs["headers"] == {
        "Authorization": f"Bearer {credential.get_token.return_value.token}"
    }
    if status == 500:
        assert isinstance(result, DirectoryReadFailure)
        return
    assert isinstance(result, Directory)
    assert result.entries[0].avatar is not None
    assert result.entries[0].avatar.mime_type == "image/jpeg"
    assert result.entries[0].avatar.data == b"avatar-image"


def test_directory_reads_avatar_from_captured_graph_response(mocker: MockerFixture) -> None:
    adapter, _, graph_client, _ = _adapter_with_tokens(
        mocker,
        graph_claims={
            "aud": "https://graph.microsoft.com",
            "tid": _credentials().tenant_id,
            "roles": ["User.Read.All"],
        },
        bot_claims={"aud": "https://api.botframework.com", "appid": _credentials().client_id},
    )
    graph_client.get.return_value = httpx.Response(
        200,
        json={"value": [{"id": "sanitized-user", "displayName": "Ada"}]},
        request=httpx.Request("GET", "https://graph.microsoft.com/v1.0/users"),
    )
    fixture = Path(__file__).parents[4] / "fixtures/im_provider/ms_teams/sanitized_avatar_success.json"
    captured = json.loads(fixture.read_text())
    image_bytes = base64.b64decode(captured["body"], validate=True)
    mocker.patch(
        "core.file.remote_fetcher.make_request",
        return_value=httpx.Response(
            captured["status"],
            headers=captured["headers"],
            content=image_bytes,
            request=httpx.Request("GET", "https://graph.microsoft.com/v1.0/users/sanitized-user/photo/$value"),
        ),
    )

    result = adapter.directory.read_directory()

    assert isinstance(result, Directory)
    assert len(result.entries) == 1
    assert result.entries[0].provider_user_id == "sanitized-user"
    assert result.entries[0].avatar is not None
    assert result.entries[0].avatar.mime_type == "image/jpeg"
    assert result.entries[0].avatar.data == image_bytes


def test_directory_batch_keeps_other_avatars_when_graph_returns_captured_image_not_found(mocker: MockerFixture) -> None:
    adapter, _, graph_client, _ = _adapter_with_tokens(
        mocker,
        graph_claims={
            "aud": "https://graph.microsoft.com",
            "tid": _credentials().tenant_id,
            "roles": ["User.Read.All"],
        },
        bot_claims={"aud": "https://api.botframework.com", "appid": _credentials().client_id},
    )
    graph_client.get.return_value = httpx.Response(
        200,
        json={"value": [{"id": "first"}, {"id": "missing"}, {"id": "last"}]},
        request=httpx.Request("GET", "https://graph.microsoft.com/v1.0/users"),
    )
    fixture = Path(__file__).parents[4] / "fixtures/im_provider/ms_teams/sanitized_avatar_not_found.json"
    not_found = json.loads(fixture.read_text())

    def download(_method: str, url: str, **_kwargs: object) -> httpx.Response:
        if "/missing/" in url:
            return httpx.Response(404, json=not_found, request=httpx.Request("GET", url))
        return httpx.Response(
            200,
            headers={"Content-Type": "image/jpeg"},
            content=b"first" if "/first/" in url else b"last",
            request=httpx.Request("GET", url),
        )

    mocker.patch("core.file.remote_fetcher.make_request", side_effect=download)

    result = adapter.directory.read_directory()

    assert isinstance(result, Directory)
    assert [entry.provider_user_id for entry in result.entries] == ["first", "missing", "last"]
    assert result.entries[0].avatar is not None
    assert result.entries[0].avatar.data == b"first"
    assert result.entries[1].avatar is None
    assert result.entries[2].avatar is not None
    assert result.entries[2].avatar.data == b"last"


def test_directory_normalizes_blank_optional_fields_and_rejects_pagination_loops(mocker: MockerFixture) -> None:
    adapter, _, graph_client, _ = _adapter_with_tokens(
        mocker,
        graph_claims={
            "aud": "https://graph.microsoft.com",
            "tid": _credentials().tenant_id,
            "roles": ["User.Read.All"],
        },
        bot_claims={
            "aud": "https://api.botframework.com",
            "appid": _credentials().client_id,
            "tid": _credentials().tenant_id,
        },
    )
    next_link = "https://graph.microsoft.com/v1.0/users?$skiptoken=test-only-page"
    graph_client.get.side_effect = [
        httpx.Response(
            200,
            request=httpx.Request("GET", "https://graph.microsoft.com/v1.0/users"),
            json={
                "value": [{"id": "sanitized-user-a", "displayName": " ", "mail": ""}],
                "@odata.nextLink": next_link,
            },
        ),
        httpx.Response(
            200,
            request=httpx.Request("GET", next_link),
            json={"value": [], "@odata.nextLink": next_link},
        ),
    ]

    result = adapter.directory.read_directory()

    assert isinstance(result, DirectoryReadFailure)
    assert graph_client.get.call_count == 2


def test_directory_surfaces_unexpected_failure(mocker: MockerFixture) -> None:
    adapter, _, graph_client, _ = _adapter_with_tokens(
        mocker,
        graph_claims={
            "aud": "https://graph.microsoft.com",
            "tid": _credentials().tenant_id,
            "roles": ["User.Read.All"],
        },
        bot_claims={
            "aud": "https://api.botframework.com",
            "appid": _credentials().client_id,
            "tid": _credentials().tenant_id,
        },
    )
    failure = RuntimeError("unexpected Graph error")
    graph_client.get.side_effect = failure

    with pytest.raises(RuntimeError) as raised:
        adapter.directory.read_directory()

    assert raised.value is failure


@pytest.mark.parametrize("error_type", [RequestsConnectionError, RuntimeError])
def test_text_send_does_not_replay_transport_or_unexpected_failures(
    mocker: MockerFixture, error_type: type[Exception]
) -> None:
    adapter, _, _, bot_credentials = _adapter_with_tokens(
        mocker,
        graph_claims={
            "aud": "https://graph.microsoft.com",
            "tid": _credentials().tenant_id,
            "roles": ["User.Read.All"],
        },
        bot_claims={
            "aud": "https://api.botframework.com",
            "appid": _credentials().client_id,
            "tid": _credentials().tenant_id,
        },
    )
    connector = ms_teams.ConnectorClient(bot_credentials, base_url="https://smba.trafficmanager.net/teams/")
    mocker.patch.object(ms_teams, "ConnectorClient", autospec=True, return_value=connector)
    create_conversation = mocker.patch.object(connector.conversations, "create_conversation", autospec=True)
    send_to_conversation = mocker.patch.object(connector.conversations, "send_to_conversation", autospec=True)
    create_conversation.return_value = ConversationResourceResponse(
        id="sanitized-conversation",
        service_url="https://smba.trafficmanager.net/teams/",
    )
    failure = error_type("sensitive provider response")
    send_to_conversation.side_effect = failure

    if isinstance(failure, RuntimeError):
        with pytest.raises(RuntimeError) as raised:
            adapter.messaging.send_text(ProviderUserId("sanitized-user-a"), "Review requested")
        assert raised.value is failure
    else:
        result = adapter.messaging.send_text(ProviderUserId("sanitized-user-a"), "Review requested")
        assert result == MessageSendingError("Microsoft Teams message acceptance could not be confirmed.")
    create_conversation.assert_called_once()
    send_to_conversation.assert_called_once()


@pytest.mark.parametrize(
    ("conversation_response", "message_response", "expected_send_count"),
    [
        (None, ResourceResponse(id="unused"), 0),
        (ConversationResourceResponse.deserialize({"id": None}), ResourceResponse(id="unused"), 0),
        (
            ConversationResourceResponse(id="sanitized-conversation", service_url="https://example.invalid/"),
            ResourceResponse(id="unused"),
            0,
        ),
        (ConversationResourceResponse(id="sanitized-conversation"), None, 1),
        (ConversationResourceResponse(id="sanitized-conversation"), ResourceResponse.deserialize({"id": None}), 1),
    ],
)
def test_text_send_requires_typed_exact_provider_acceptance(
    mocker: MockerFixture,
    conversation_response: object,
    message_response: object,
    expected_send_count: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    adapter, _, _, bot_credentials = _adapter_with_tokens(
        mocker,
        graph_claims={
            "aud": "https://graph.microsoft.com",
            "tid": _credentials().tenant_id,
            "roles": ["User.Read.All"],
        },
        bot_claims={
            "aud": "https://api.botframework.com",
            "appid": _credentials().client_id,
            "tid": _credentials().tenant_id,
        },
    )
    connector = ms_teams.ConnectorClient(bot_credentials, base_url="https://smba.trafficmanager.net/teams/")
    mocker.patch.object(ms_teams, "ConnectorClient", autospec=True, return_value=connector)
    create_conversation = mocker.patch.object(connector.conversations, "create_conversation", autospec=True)
    send_to_conversation = mocker.patch.object(connector.conversations, "send_to_conversation", autospec=True)
    create_conversation.return_value = conversation_response
    send_to_conversation.return_value = message_response

    result = adapter.messaging.send_text(ProviderUserId("sanitized-user-a"), "Review requested")

    assert isinstance(result, MessageSendingError)
    create_conversation.assert_called_once()
    assert send_to_conversation.call_count == expected_send_count

    stage = "send_to_conversation" if expected_send_count else "create_conversation"
    assert caplog.text.count(f"operation=send_text.{stage} provider_error_code=None http_status=None") == 1
    assert "Stack (most recent call last)" in caplog.text
    assert result.reason in caplog.text


@pytest.mark.parametrize(
    "intent",
    [
        _custom_card_intent(
            blocks=(SelectInput(output_variable_name="choice", options=(), resolved_default_value=None),),
        ),
        _custom_card_intent(
            blocks=(SelectInput(output_variable_name="choice", options=("",), resolved_default_value=None),),
        ),
        _custom_card_intent(
            blocks=(SelectInput(output_variable_name="choice", options=("One", "One"), resolved_default_value="One"),),
        ),
        _custom_card_intent(
            blocks=(
                ParagraphInput(output_variable_name="comment", resolved_default_value=None),
                ParagraphInput(output_variable_name="comment", resolved_default_value=None),
            ),
        ),
        _custom_card_intent(blocks=(MarkdownFragment(text=""),)),
        _custom_card_intent(blocks=(DateInput(output_variable_name="due_date", resolved_default_value=None),)),
        _custom_card_intent(blocks=(DateTimeInput(output_variable_name="meeting_at", resolved_default_value=None),)),
    ],
    ids=(
        "empty-options",
        "empty-option",
        "duplicate-options",
        "duplicate-input",
        "empty-markdown",
        "date-input",
        "datetime-input",
    ),
)
def test_card_assessment_rejects_unpreservable_resolved_controls_and_presentation(
    mocker: MockerFixture,
    intent: ResolvedForm,
) -> None:
    adapter, _, _, _ = _adapter_with_tokens(
        mocker,
        graph_claims={
            "aud": "https://graph.microsoft.com",
            "tid": _credentials().tenant_id,
            "roles": ["User.Read.All"],
        },
        bot_claims={
            "aud": "https://api.botframework.com",
            "appid": _credentials().client_id,
            "tid": _credentials().tenant_id,
        },
    )

    assessment = adapter.dynamic_card_messaging.assess(intent)

    assert assessment.representable is False


def test_card_send_rejects_correlation_that_exceeds_provider_payload_limit_before_io(mocker: MockerFixture) -> None:
    adapter, _, _, _ = _adapter_with_tokens(
        mocker,
        graph_claims={
            "aud": "https://graph.microsoft.com",
            "tid": _credentials().tenant_id,
            "roles": ["User.Read.All"],
        },
        bot_claims={
            "aud": "https://api.botframework.com",
            "appid": _credentials().client_id,
            "tid": _credentials().tenant_id,
        },
    )
    connector_client = mocker.patch.object(ms_teams, "ConnectorClient", autospec=True)

    with pytest.raises(DynamicCardMessagingError):
        adapter.dynamic_card_messaging.send_card(
            ProviderUserId("sanitized-user-a"),
            _card_intent(),
            CorrelationToken("x" * 30_000),
        )

    connector_client.assert_not_called()


def test_card_update_reports_unexpected_failure_without_replaying_or_leaking_details(
    mocker: MockerFixture,
    caplog: pytest.LogCaptureFixture,
) -> None:
    adapter, _, _, bot_credentials = _adapter_with_tokens(
        mocker,
        graph_claims={
            "aud": "https://graph.microsoft.com",
            "tid": _credentials().tenant_id,
            "roles": ["User.Read.All"],
        },
        bot_claims={
            "aud": "https://api.botframework.com",
            "appid": _credentials().client_id,
            "tid": _credentials().tenant_id,
        },
    )
    connector = ms_teams.ConnectorClient(bot_credentials, base_url="https://smba.trafficmanager.net/teams/")
    mocker.patch.object(ms_teams, "ConnectorClient", autospec=True, return_value=connector)
    update_activity = mocker.patch.object(connector.conversations, "update_activity", autospec=True)
    update_activity.side_effect = RuntimeError("sensitive provider response")
    reference = _locator()

    result = adapter.dynamic_card_messaging.replace_with_static(reference, StaticCardIntent("Recorded"))

    assert isinstance(result, ReplacementError)
    assert result.kind is ReplacementErrorKind.UNKNOWN
    assert "sensitive provider response" not in result.reason
    assert "sensitive provider response" not in caplog.text
    update_activity.assert_called_once()


@pytest.mark.parametrize("include_event_id", [True, False])
def test_webhook_authenticates_tenant_and_preserves_the_complete_activity_payload(
    mocker: MockerFixture,
    include_event_id: bool,
) -> None:
    adapter, _, _, _ = _adapter_with_tokens(
        mocker,
        graph_claims={
            "aud": "https://graph.microsoft.com",
            "tid": _credentials().tenant_id,
            "roles": ["User.Read.All"],
        },
        bot_claims={
            "aud": "https://api.botframework.com",
            "appid": _credentials().client_id,
            "tid": _credentials().tenant_id,
        },
    )
    authenticate_request = mocker.patch.object(
        ms_teams.JwtTokenValidation,
        "authenticate_request",
        autospec=True,
    )
    authenticate_request.return_value = ClaimsIdentity(
        {"aud": _credentials().client_id, "iss": "https://api.botframework.com"},
        True,
    )
    consumer = _RecordingConsumer()
    handler = adapter.create_webhook_handler(consumer)
    activity_body = _teams_activity_body(include_event_id=include_event_id)

    response = handler.handle(_webhook_request(activity_body))

    assert response.status_code == 200
    assert response.body == b""
    assert len(consumer.events) == 1
    event = consumer.events[0]
    assert event.provider.value == "ms_teams"
    assert event.provider_tenant_id == _credentials().tenant_id
    assert event.event_id == ("sanitized-provider-event" if include_event_id else None)
    assert event.event_type == "invoke"
    assert event.occurred_at == datetime(2026, 8, 6, 7, 59, 58)
    assert event.received_at == _RECEIVED_AT
    assert event.ingress_kind is IMEventIngressKind.WEBHOOK
    assert json.loads(event.payload) == activity_body
    authenticate_request.assert_awaited_once()
    authenticated_activity, authorization, _, _ = authenticate_request.call_args.args
    assert authenticated_activity.channel_id == "msteams"
    assert authenticated_activity.service_url == "https://smba.trafficmanager.net/teams/"
    assert authorization == "Bearer sanitized-token"


@pytest.mark.parametrize(
    "webhook_request",
    [
        WebhookRequest(
            method="GET",
            headers=(("Authorization", "Bearer sanitized-token"), ("Content-Type", "application/json")),
            body=b"{}",
            received_at=_RECEIVED_AT,
        ),
        WebhookRequest(
            method="POST",
            headers=(("Content-Type", "application/json"),),
            body=b"{}",
            received_at=_RECEIVED_AT,
        ),
        WebhookRequest(
            method="POST",
            headers=(
                ("Authorization", "Bearer first"),
                ("authorization", "Bearer second"),
                ("Content-Type", "application/json"),
            ),
            body=b"{}",
            received_at=_RECEIVED_AT,
        ),
        WebhookRequest(
            method="POST",
            headers=(("Authorization", "Bearer sanitized-token"), ("Content-Type", "text/plain")),
            body=b"{}",
            received_at=_RECEIVED_AT,
        ),
        WebhookRequest(
            method="POST",
            headers=(("Authorization", "Bearer sanitized-token"), ("Content-Type", "application/json")),
            body=b"not-json",
            received_at=_RECEIVED_AT,
        ),
        WebhookRequest(
            method="POST",
            headers=(("Authorization", "Bearer sanitized-token"), ("Content-Type", "application/json")),
            body=b"[]",
            received_at=_RECEIVED_AT,
        ),
        WebhookRequest(
            method="POST",
            headers=(
                ("Authorization", "Bearer sanitized-token"),
                ("Content-Type", "application/json"),
                ("content-type", "application/json"),
            ),
            body=b"{}",
            received_at=_RECEIVED_AT,
        ),
    ],
    ids=("method", "missing-auth", "duplicate-auth", "content-type", "body", "non-object", "duplicate-content-type"),
)
def test_webhook_rejects_invalid_http_boundary_without_authentication_or_consumption(
    mocker: MockerFixture,
    webhook_request: WebhookRequest,
) -> None:
    consumer = _RecordingConsumer()
    _, handler, authenticate_request = _authenticated_webhook_handler(mocker, consumer)

    response = handler.handle(webhook_request)

    assert response.status_code >= 400
    assert consumer.events == []
    authenticate_request.assert_not_awaited()


def test_webhook_rejects_invalid_activity_shape_and_service_url_before_authentication(mocker: MockerFixture) -> None:
    consumer = _RecordingConsumer()
    _, handler, authenticate_request = _authenticated_webhook_handler(mocker, consumer)

    invalid_shape = handler.handle(_webhook_request({"type": "invoke"}))
    untrusted_activity = _teams_activity_body()
    untrusted_activity["serviceUrl"] = "https://example.invalid/teams/"
    untrusted_service_url = handler.handle(_webhook_request(untrusted_activity))

    assert invalid_shape.status_code == 400
    assert untrusted_service_url.status_code == 400
    assert consumer.events == []
    authenticate_request.assert_not_awaited()


@pytest.mark.parametrize("non_standard_value", [float("nan"), float("inf"), float("-inf")])
def test_webhook_rejects_non_standard_json_constants_before_authentication(
    mocker: MockerFixture, non_standard_value: float
) -> None:
    consumer = _RecordingConsumer()
    _, handler, authenticate_request = _authenticated_webhook_handler(mocker, consumer)
    activity = _teams_activity_body()
    activity["nonStandard"] = non_standard_value

    response = handler.handle(_webhook_request(activity))

    assert response.status_code == 400
    assert consumer.events == []
    authenticate_request.assert_not_awaited()


def test_webhook_accepts_authoritative_tenant_with_blank_event_id_and_no_provider_time(mocker: MockerFixture) -> None:
    consumer = _RecordingConsumer()
    _, handler, _ = _authenticated_webhook_handler(mocker, consumer)
    activity = _teams_activity_body()
    activity["id"] = " "
    activity.pop("timestamp")
    conversation = activity["conversation"]
    assert isinstance(conversation, dict)
    conversation.pop("tenantId")

    response = handler.handle(_webhook_request(activity))

    assert response.status_code == 200
    assert len(consumer.events) == 1
    assert consumer.events[0].event_id is None
    assert consumer.events[0].occurred_at is None


def test_webhook_rejects_an_identity_not_marked_authenticated(mocker: MockerFixture) -> None:
    consumer = _RecordingConsumer()
    _, handler, authenticate_request = _authenticated_webhook_handler(mocker, consumer)
    authenticate_request.return_value = ClaimsIdentity({}, False)

    response = handler.handle(_webhook_request(_teams_activity_body()))

    assert response.status_code == 401
    assert consumer.events == []


def test_webhook_consumer_failure_is_safe_and_not_acknowledged(
    mocker: MockerFixture, caplog: pytest.LogCaptureFixture
) -> None:
    _, handler, _ = _authenticated_webhook_handler(mocker, _FailingConsumer())

    response = handler.handle(_webhook_request(_teams_activity_body()))

    assert response.status_code == 503
    assert "sensitive consumer details" not in response.body.decode()
    assert "sensitive consumer details" not in caplog.text
