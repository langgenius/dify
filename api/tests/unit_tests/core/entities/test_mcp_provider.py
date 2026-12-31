import time
from collections.abc import Iterator
from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from pydantic import JsonValue

from core.entities.mcp_provider import (
    DEFAULT_EXPIRES_IN,
    DEFAULT_TOKEN_TYPE,
    IdentityMode,
    MCPAuthentication,
    MCPProviderEntity,
)
from core.mcp.types import OAuthTokens
from models.tools import MCPToolProvider
from tests.helpers.unit.config_override import apply_config_overrides


@pytest.fixture
def non_utc_host_timezone(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Run the test with a host timezone that is not UTC, where the platform supports it."""
    if not hasattr(time, "tzset"):
        pytest.skip("tzset is only available on POSIX platforms")
    monkeypatch.setenv("TZ", "Asia/Shanghai")
    time.tzset()
    try:
        yield
    finally:
        monkeypatch.undo()
        time.tzset()


def _build_mcp_provider_entity() -> MCPProviderEntity:
    now = datetime(2025, 1, 1, tzinfo=UTC)
    return MCPProviderEntity(
        id="provider-1",
        server_identifier="server-1",
        name="Example MCP",
        tenant_id="tenant-1",
        user_id="user-1",
        server_url="encrypted-server-url",
        headers={},
        timeout=30,
        sse_read_timeout=300,
        authed=False,
        credentials={},
        tools=[],
        icon={"en_US": "icon.png"},
        created_at=now,
        updated_at=now,
    )


@pytest.mark.parametrize(
    ("stored_mode", "identity_mode"), [("off", IdentityMode.OFF), ("idp_token", IdentityMode.IDP_TOKEN)]
)
def test_from_db_model_maps_fields(stored_mode: str, identity_mode: IdentityMode) -> None:
    now = datetime(2025, 1, 1, tzinfo=UTC)
    db_provider = MCPToolProvider(
        server_identifier="server-1",
        name="Example MCP",
        tenant_id="tenant-1",
        user_id="user-1",
        server_url="encrypted-server-url",
        server_url_hash="server-url-hash",
        encrypted_headers='{"Authorization": "enc"}',
        timeout=15,
        sse_read_timeout=120,
        authed=True,
        encrypted_credentials='{"access_token": "enc-token"}',
        tools='[{"name": "search"}]',
        icon=None,
        identity_mode=stored_mode,
    )
    db_provider.id = "provider-1"
    db_provider.created_at = now
    db_provider.updated_at = datetime(2025, 2, 3, tzinfo=UTC)

    entity = MCPProviderEntity.from_db_model(db_provider)

    assert entity == MCPProviderEntity(
        id="provider-1",
        server_identifier="server-1",
        name="Example MCP",
        tenant_id="tenant-1",
        user_id="user-1",
        server_url="encrypted-server-url",
        headers={"Authorization": "enc"},
        timeout=15,
        sse_read_timeout=120,
        authed=True,
        credentials={"access_token": "enc-token"},
        tools=[{"name": "search"}],
        icon="",
        created_at=now,
        updated_at=datetime(2025, 2, 3, tzinfo=UTC),
        identity_mode=identity_mode,
    )


def test_redirect_url_uses_console_api_url(monkeypatch: pytest.MonkeyPatch) -> None:
    entity = _build_mcp_provider_entity()
    apply_config_overrides(monkeypatch, CONSOLE_API_URL="https://console.example.com")

    redirect_url = entity.redirect_url

    assert redirect_url == "https://console.example.com/console/api/mcp/oauth/callback"


@pytest.mark.parametrize(
    "credentials",
    [
        pytest.param({}, id="default"),
        pytest.param(
            {"grant_type": "client_credentials", "client_information": {"grant_types": ["authorization_code"]}},
            id="nested-grant-type-wins",
        ),
    ],
)
def test_client_metadata_for_authorization_code_flow(credentials: dict[str, JsonValue]) -> None:
    entity = _build_mcp_provider_entity()

    with patch.object(MCPProviderEntity, "decrypt_credentials", return_value=credentials):
        metadata = entity.client_metadata

    assert metadata.grant_types == ["refresh_token", "authorization_code"]
    assert metadata.redirect_uris == [entity.redirect_url]
    assert metadata.response_types == ["code"]


def test_client_metadata_for_client_credentials_flow() -> None:
    entity = _build_mcp_provider_entity()
    credentials = {"client_information": {"grant_types": ["client_credentials"]}}

    with patch.object(MCPProviderEntity, "decrypt_credentials", return_value=credentials):
        metadata = entity.client_metadata

    assert metadata.grant_types == ["refresh_token", "client_credentials"]
    assert metadata.redirect_uris == []
    assert metadata.response_types == []


def test_provider_icon_returns_icon_dict_as_is() -> None:
    assert _build_mcp_provider_entity().provider_icon == {"en_US": "icon.png"}


def test_provider_icon_uses_signed_url_for_plain_path() -> None:
    entity = _build_mcp_provider_entity().model_copy(update={"icon": "icons/mcp.png"})

    with patch(
        "core.entities.mcp_provider.file_helpers.get_signed_file_url",
        return_value="https://signed.example.com/icons/mcp.png",
    ) as mock_get_signed_url:
        icon = entity.provider_icon

    mock_get_signed_url.assert_called_once_with("icons/mcp.png")
    assert icon == "https://signed.example.com/icons/mcp.png"


def test_to_api_response_without_sensitive_data_skips_auth_related_work() -> None:
    entity = _build_mcp_provider_entity().model_copy(
        update={
            "headers": {"Authorization": "enc"},
            "credentials": {"client_information": {"client_id": "client-1"}},
        }
    )

    with patch.object(MCPProviderEntity, "masked_server_url", return_value="https://api.example.com/******"):
        response = entity.to_api_response(include_sensitive=False)

    assert response["author"] == "Anonymous"
    assert response["masked_headers"] == {}
    assert response["is_dynamic_registration"] is True
    assert "authentication" not in response


def test_to_api_response_with_sensitive_data_includes_masked_values() -> None:
    entity = _build_mcp_provider_entity().model_copy(
        update={"credentials": {"client_information": {"is_dynamic_registration": False}}}
    )

    with patch.object(MCPProviderEntity, "masked_server_url", return_value="https://api.example.com/******"):
        with patch.object(MCPProviderEntity, "masked_headers", return_value={"Authorization": "Be****"}):
            with patch.object(MCPProviderEntity, "masked_credentials", return_value={"client_id": "cl****"}):
                response = entity.to_api_response(user_name="Rajat", include_sensitive=True)

    assert response["author"] == "Rajat"
    assert response["masked_headers"] == {"Authorization": "Be****"}
    assert response["authentication"] == {"client_id": "cl****"}
    assert response["is_dynamic_registration"] is False


def test_retrieve_client_information_decrypts_nested_secret() -> None:
    entity = _build_mcp_provider_entity()
    credentials = {"client_information": {"client_id": "client-1", "encrypted_client_secret": "enc-secret"}}

    with patch.object(MCPProviderEntity, "decrypt_credentials", return_value=credentials):
        with patch("core.entities.mcp_provider.encrypter.decrypt_token", return_value="plain-secret") as mock_decrypt:
            client_info = entity.retrieve_client_information()

    assert client_info is not None
    assert client_info.client_id == "client-1"
    assert client_info.client_secret == "plain-secret"
    mock_decrypt.assert_called_once_with("tenant-1", "enc-secret")


@pytest.mark.parametrize("credentials", [{}, {"client_information": "invalid"}], ids=["empty", "invalid"])
def test_missing_client_information_yields_no_client_or_masked_credentials(credentials: dict[str, JsonValue]) -> None:
    entity = _build_mcp_provider_entity()

    with patch.object(MCPProviderEntity, "decrypt_credentials", return_value=credentials):
        assert entity.retrieve_client_information() is None
        assert entity.masked_credentials() == {}


def test_masked_server_url_hides_path_segments() -> None:
    entity = _build_mcp_provider_entity()

    with patch.object(
        MCPProviderEntity,
        "decrypt_server_url",
        return_value="https://api.example.com/v1/mcp?query=1",
    ):
        masked_url = entity.masked_server_url()

    assert masked_url == "https://api.example.com/******?query=1"


def test_mask_value_covers_short_and_long_values() -> None:
    entity = _build_mcp_provider_entity()

    assert entity._mask_value("short") == "*****"
    assert entity._mask_value("sixsix") == "******"
    assert entity._mask_value("abcdefghijkl") == "ab********kl"


def test_masked_headers_masks_all_decrypted_header_values() -> None:
    entity = _build_mcp_provider_entity()

    with patch.object(MCPProviderEntity, "decrypt_headers", return_value={"Authorization": "abcdefgh"}):
        masked = entity.masked_headers()

    assert masked == {"Authorization": "ab****gh"}


def test_masked_credentials_handles_nested_secret_fields() -> None:
    entity = _build_mcp_provider_entity()
    credentials = {
        "client_information": {
            "client_id": "client-id",
            "encrypted_client_secret": "encrypted-value",
            "client_secret": "plain-secret",
        }
    }

    with patch.object(MCPProviderEntity, "decrypt_credentials", return_value=credentials):
        with patch("core.entities.mcp_provider.encrypter.decrypt_token", return_value="decrypted-secret"):
            masked = entity.masked_credentials()
            del credentials["client_information"]["client_secret"]
            masked_without_plain_secret = entity.masked_credentials()

    assert masked == {"client_id": "cl*****id", "client_secret": "pl********et"}
    assert masked_without_plain_secret == {"client_id": "cl*****id", "client_secret": "de************et"}


def test_retrieve_tokens_returns_defaults_when_optional_fields_missing() -> None:
    entity = _build_mcp_provider_entity().model_copy(update={"credentials": {"token": "encrypted"}})

    with patch.object(
        MCPProviderEntity,
        "decrypt_credentials",
        return_value={"access_token": "token", "expires_in": "", "refresh_token": "refresh"},
    ):
        tokens = entity.retrieve_tokens()

    assert isinstance(tokens, OAuthTokens)
    assert tokens.access_token == "token"
    assert tokens.token_type == DEFAULT_TOKEN_TYPE
    assert tokens.expires_in == DEFAULT_EXPIRES_IN
    assert tokens.refresh_token == "refresh"


def test_retrieve_tokens_returns_none_when_access_token_missing() -> None:
    entity = _build_mcp_provider_entity().model_copy(update={"credentials": {"token": "encrypted"}})

    with patch.object(MCPProviderEntity, "decrypt_credentials", return_value={"access_token": ""}) as mock_decrypt:
        tokens = entity.retrieve_tokens()

    mock_decrypt.assert_called_once()
    assert tokens is None


def test_decrypt_server_url_delegates_to_encrypter() -> None:
    entity = _build_mcp_provider_entity()

    with patch("core.entities.mcp_provider.encrypter.decrypt_token", return_value="https://api.example.com") as mock:
        decrypted = entity.decrypt_server_url()

    mock.assert_called_once_with("tenant-1", "encrypted-server-url")
    assert decrypted == "https://api.example.com"


def test_decrypt_authentication_injects_authorization_for_oauth() -> None:
    entity = _build_mcp_provider_entity().model_copy(update={"authed": True, "headers": {}})

    with patch.object(MCPProviderEntity, "decrypt_headers", return_value={}):
        with patch.object(
            MCPProviderEntity,
            "retrieve_tokens",
            return_value=OAuthTokens(access_token="abc123", token_type="bearer"),
        ):
            headers = entity.decrypt_authentication()

    assert headers["Authorization"] == "Bearer abc123"


def test_decrypt_authentication_does_not_overwrite_existing_headers() -> None:
    entity = _build_mcp_provider_entity().model_copy(
        update={"authed": True, "headers": {"Authorization": "encrypted-header"}}
    )

    with patch.object(MCPProviderEntity, "decrypt_headers", return_value={"Authorization": "existing"}):
        with patch.object(
            MCPProviderEntity,
            "retrieve_tokens",
            return_value=OAuthTokens(access_token="abc", token_type="bearer"),
        ) as mock_tokens:
            headers = entity.decrypt_authentication()

    mock_tokens.assert_not_called()
    assert headers == {"Authorization": "existing"}


def test_decrypt_dict_returns_original_data_when_no_encrypted_fields() -> None:
    entity = _build_mcp_provider_entity()
    input_data = {"nested": {"k": "v"}, "count": 2, "empty": ""}

    result = entity._decrypt_dict(input_data)

    assert result is input_data
    assert entity._decrypt_dict({}) == {}


def test_mcp_authentication_accepts_scope() -> None:
    # Arrange & Act
    auth_with_scope = MCPAuthentication(client_id="client-1", client_secret="secret", scope="gateway:invoke")
    auth_without_scope = MCPAuthentication(client_id="client-1")

    # Assert
    assert auth_with_scope.scope == "gateway:invoke"
    assert auth_without_scope.scope is None


def test_masked_credentials_includes_scope_unmasked() -> None:
    """Scope is not secret and should be returned as-is for the edit form."""
    # Arrange
    entity = _build_mcp_provider_entity()
    credentials = {
        "client_information": {
            "client_id": "client-id",
            "client_secret": "plain-secret",
        },
        "scope": "gateway:invoke openid",
    }

    with patch.object(MCPProviderEntity, "decrypt_credentials", return_value=credentials):
        # Act
        masked = entity.masked_credentials()

    # Assert
    assert masked["scope"] == "gateway:invoke openid"
    assert masked["client_id"] == "cl*****id"


def test_masked_credentials_omits_scope_when_absent() -> None:
    """When no scope is stored, it should not appear in the masked output."""
    # Arrange
    entity = _build_mcp_provider_entity()
    credentials = {
        "client_information": {
            "client_id": "client-id",
        },
    }

    with patch.object(MCPProviderEntity, "decrypt_credentials", return_value=credentials):
        # Act
        masked = entity.masked_credentials()

    # Assert
    assert "scope" not in masked


def test_decrypt_dict_only_decrypts_top_level_string_values(monkeypatch: pytest.MonkeyPatch) -> None:
    entity = _build_mcp_provider_entity()
    decrypted: list[tuple[str, str]] = []

    def decrypt_token(tenant_id: str, token: str) -> str:
        decrypted.append((tenant_id, token))
        return "plain-key"

    monkeypatch.setattr("core.helper.provider_encryption.encrypter.decrypt_token", decrypt_token)
    result = entity._decrypt_dict(
        {
            "api_key": "encrypted-key",
            "nested": {"client_id": "unchanged"},
            "empty": "",
            "count": 2,
        }
    )

    assert decrypted == [("tenant-1", "encrypted-key")]
    assert result["api_key"] == "plain-key"
    assert result["nested"] == {"client_id": "unchanged"}
    assert result["empty"] == ""
    assert result["count"] == 2


def test_decrypt_headers_and_credentials_decrypt_their_own_values(monkeypatch: pytest.MonkeyPatch) -> None:
    entity = _build_mcp_provider_entity().model_copy(
        update={
            "tenant_id": "tenant-2",
            "headers": {"Authorization": "enc-header"},
            "credentials": {"access_token": "enc-token"},
        }
    )

    def decrypt_token(tenant_id: str, token: str) -> str:
        return f"{tenant_id}:{token}"

    monkeypatch.setattr("core.helper.provider_encryption.encrypter.decrypt_token", decrypt_token)

    assert entity.decrypt_headers() == {"Authorization": "tenant-2:enc-header"}
    assert entity.decrypt_credentials() == {"access_token": "tenant-2:enc-token"}


@pytest.mark.usefixtures("non_utc_host_timezone")
def test_to_api_response_reads_the_updated_at_as_utc() -> None:
    """Persisted datetimes are naive UTC, so the host timezone must not shift them."""
    recorded_at = datetime(2024, 5, 1)
    entity = _build_mcp_provider_entity().model_copy(update={"updated_at": recorded_at})

    with patch.object(MCPProviderEntity, "masked_server_url", return_value="https://api.example.com/******"):
        response = entity.to_api_response(include_sensitive=False)

    assert response["updated_at"] == int(recorded_at.replace(tzinfo=UTC).timestamp())
