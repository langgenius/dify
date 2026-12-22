"""Exercise tenant-scoped MCP provider lookups against persisted rows.

Primary keys and server identifiers are distinct, even when an identifier looks
like a UUID or collides with another provider's primary key.

Also covers the OAuth credentials update path: the console echoes masked
client_id/client_secret values back when the user edits any provider parameter
without retyping the OAuth credentials, and the stored OAuth client identity
must survive that echo (issue #45210).
"""

import json
from typing import Literal

import pytest
from sqlalchemy.orm import Session

from core.entities.mcp_provider import MCPAuthentication, MCPConfiguration
from models.tools import MCPToolProvider
from services.tools.mcp_tools_manage_service import MCPToolManageService

PROVIDER_UUID = "0b2bd1e4-3a7d-4a0b-9f2a-9b2d6f3c1e55"
OTHER_PROVIDER_UUID = "00000000-0000-4000-8000-000000000002"
SERVER_IDENTIFIER = "monday_mcp"
TENANT_ID = "3f0a1c4e-1f3d-4a4e-9a1f-2a6f8c5d0b11"
OTHER_TENANT_ID = "00000000-0000-4000-8000-000000000003"

MANUAL_CLIENT_ID = "manual-oauth-client-123456"
MANUAL_CLIENT_SECRET = "manual-client-secret-654321"
DCR_CLIENT_ID = "dcr-client-uuid-12345678"
DCR_CLIENT_SECRET = "dcr-client-secret-87654321"
DCR_REDIRECT_URIS = ["https://console.example.com/console/api/mcp/oauth/callback"]
DCR_GRANT_TYPES = ["refresh_token", "authorization_code"]


@pytest.fixture
def reversible_encrypter(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace tenant-key encryption with a reversible fake so round trips work."""
    prefix = "enc::"

    def fake_encrypt(_tenant_id: str, token: str) -> str:
        return prefix + token

    def fake_decrypt(_tenant_id: str, token: str) -> str:
        return token.removeprefix(prefix)

    monkeypatch.setattr("core.helper.encrypter.encrypt_token", fake_encrypt)
    monkeypatch.setattr("core.helper.encrypter.decrypt_token", fake_decrypt)


def _provider(
    *, provider_id: str = PROVIDER_UUID, server_identifier: str = SERVER_IDENTIFIER, tenant_id: str = TENANT_ID
) -> MCPToolProvider:
    provider = MCPToolProvider(
        name=f"MCP {provider_id}",
        server_identifier=server_identifier,
        server_url=f"https://example.com/mcp/{provider_id}",
        server_url_hash=provider_id,
        icon="icon",
        tenant_id=tenant_id,
        user_id="user-id",
    )
    provider.id = provider_id
    return provider


def _oauth_provider(
    sqlite_session: Session,
    *,
    credentials: dict[str, object],
    provider_id: str = PROVIDER_UUID,
) -> MCPToolProvider:
    """Persist a provider holding the given encrypted_credentials JSON structure."""
    provider = _provider(provider_id=provider_id)
    provider.authed = True
    provider.encrypted_credentials = json.dumps(credentials)
    sqlite_session.add(provider)
    sqlite_session.commit()
    sqlite_session.expire_all()
    return provider


def _manual_client_credentials() -> dict[str, object]:
    """Credentials shape written for manually entered OAuth client credentials."""
    return {
        "client_information": {
            "client_id": MANUAL_CLIENT_ID,
            "client_name": "Dify",
            "is_dynamic_registration": False,
            "encrypted_client_secret": "enc::" + MANUAL_CLIENT_SECRET,
        }
    }


def _dcr_client_credentials(*, with_secret: bool = True) -> dict[str, object]:
    """Credentials shape saved after a dynamic client registration.

    Mirrors OAuthClientInformationFull.model_dump(): the client_secret is stored
    in plaintext inside client_information and no is_dynamic_registration key is
    written (absence means dynamically registered).
    """
    client_information: dict[str, object] = {
        "client_id": DCR_CLIENT_ID,
        "client_name": "Dify",
        "redirect_uris": DCR_REDIRECT_URIS,
        "grant_types": DCR_GRANT_TYPES,
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }
    if with_secret:
        client_information["client_secret"] = DCR_CLIENT_SECRET
    return {"client_information": client_information}


def _authenticated_client_credentials() -> dict[str, object]:
    """Credentials shape of an authenticated provider: client record plus OAuth tokens.

    save_oauth_data() merges token data (access_token, refresh_token, ...) into
    the top level of encrypted_credentials next to the nested client_information.
    """
    credentials = _manual_client_credentials()
    credentials.update(
        {
            "access_token": "access-token-123456",
            "refresh_token": "refresh-token-654321",
            "token_type": "Bearer",
            "expires_in": 3600,
            "grant_type": "authorization_code",
        }
    )
    return credentials


def _echo_masked_authentication(provider: MCPToolProvider) -> MCPAuthentication:
    """Build the authentication payload the console sends for untouched OAuth fields."""
    masked = provider.to_entity().masked_credentials()
    return MCPAuthentication(
        client_id=masked.get("client_id", ""),
        client_secret=masked.get("client_secret", ""),
    )


def _update_provider(
    service: MCPToolManageService,
    *,
    authentication: MCPAuthentication,
    name: str = "OAuth MCP renamed",
) -> None:
    service.update_provider(
        tenant_id=TENANT_ID,
        provider_id=PROVIDER_UUID,
        name=name,
        server_url="https://example.com/mcp",
        icon="icon",
        icon_type="emoji",
        icon_background="#6366F1",
        server_identifier=SERVER_IDENTIFIER,
        headers=None,
        configuration=MCPConfiguration(),
        authentication=authentication,
    )


def _stored_client_information(service: MCPToolManageService) -> dict[str, object]:
    provider = service.get_provider_by_id(provider_id=PROVIDER_UUID, tenant_id=TENANT_ID)
    return json.loads(provider.encrypted_credentials or "{}")["client_information"]


def _persist(session: Session, *providers: MCPToolProvider) -> None:
    session.add_all(providers)
    session.commit()
    session.expire_all()


@pytest.fixture
def service(sqlite_session: Session) -> MCPToolManageService:
    return MCPToolManageService(session=sqlite_session)


def test_get_provider_by_id_queries_primary_key(service: MCPToolManageService, sqlite_session: Session) -> None:
    provider = _provider()
    identifier_collision = _provider(provider_id=OTHER_PROVIDER_UUID, server_identifier=PROVIDER_UUID)
    _persist(sqlite_session, identifier_collision, provider)

    assert service.get_provider_by_id(provider_id=PROVIDER_UUID, tenant_id=TENANT_ID).id == provider.id


def test_get_provider_by_id_rejects_server_identifier(unbound_session: Session) -> None:
    """Invalid UUIDs must be rejected before any database access is attempted."""
    service = MCPToolManageService(session=unbound_session)
    with pytest.raises(ValueError, match="expected a valid UUID"):
        service.get_provider_by_id(provider_id=SERVER_IDENTIFIER, tenant_id=TENANT_ID)


def test_get_provider_by_id_not_found(service: MCPToolManageService) -> None:
    with pytest.raises(ValueError, match="MCP tool not found"):
        service.get_provider_by_id(provider_id=PROVIDER_UUID, tenant_id=TENANT_ID)


def test_get_provider_by_server_identifier_queries_identifier(
    service: MCPToolManageService, sqlite_session: Session
) -> None:
    primary_key_collision = _provider()
    provider = _provider(provider_id=OTHER_PROVIDER_UUID, server_identifier=PROVIDER_UUID)
    _persist(sqlite_session, primary_key_collision, provider)

    result = service.get_provider_by_server_identifier(server_identifier=PROVIDER_UUID, tenant_id=TENANT_ID)

    assert result.id == provider.id


def test_get_provider_by_server_identifier_not_found(service: MCPToolManageService) -> None:
    with pytest.raises(ValueError, match="MCP tool not found"):
        service.get_provider_by_server_identifier(server_identifier=SERVER_IDENTIFIER, tenant_id=TENANT_ID)


def test_persisted_reference_non_uuid_queries_identifier_only(
    service: MCPToolManageService, sqlite_session: Session
) -> None:
    provider = _provider()
    _persist(sqlite_session, provider)

    assert (
        service.get_provider_by_persisted_reference(id_or_server_identifier=SERVER_IDENTIFIER, tenant_id=TENANT_ID).id
        == provider.id
    )


def test_persisted_reference_uuid_prefers_primary_key(service: MCPToolManageService, sqlite_session: Session) -> None:
    """Legacy graph references prefer the primary key when both meanings resolve."""
    provider = _provider()
    identifier_collision = _provider(provider_id=OTHER_PROVIDER_UUID, server_identifier=PROVIDER_UUID)
    _persist(sqlite_session, identifier_collision, provider)

    assert (
        service.get_provider_by_persisted_reference(id_or_server_identifier=PROVIDER_UUID, tenant_id=TENANT_ID).id
        == provider.id
    )


def test_persisted_reference_uuid_falls_back_to_identifier(
    service: MCPToolManageService, sqlite_session: Session
) -> None:
    """A foreign primary-key match must not hide the tenant's UUID-shaped identifier."""
    foreign_primary_key = _provider(tenant_id=OTHER_TENANT_ID)
    provider = _provider(provider_id=OTHER_PROVIDER_UUID, server_identifier=PROVIDER_UUID)
    _persist(sqlite_session, foreign_primary_key, provider)

    assert (
        service.get_provider_by_persisted_reference(id_or_server_identifier=PROVIDER_UUID, tenant_id=TENANT_ID).id
        == provider.id
    )


@pytest.mark.parametrize("reference", [SERVER_IDENTIFIER, PROVIDER_UUID])
def test_persisted_reference_not_found(service: MCPToolManageService, reference: str) -> None:
    with pytest.raises(ValueError, match="MCP tool not found"):
        service.get_provider_by_persisted_reference(id_or_server_identifier=reference, tenant_id=TENANT_ID)


@pytest.mark.parametrize("lookup", ["id", "server_identifier", "persisted_id", "persisted_identifier"])
def test_provider_lookups_reject_foreign_tenants(
    service: MCPToolManageService,
    sqlite_session: Session,
    lookup: Literal["id", "server_identifier", "persisted_id", "persisted_identifier"],
) -> None:
    _persist(sqlite_session, _provider(tenant_id=OTHER_TENANT_ID))

    if lookup == "id":
        with pytest.raises(ValueError, match="MCP tool not found"):
            service.get_provider_by_id(provider_id=PROVIDER_UUID, tenant_id=TENANT_ID)
    elif lookup == "server_identifier":
        with pytest.raises(ValueError, match="MCP tool not found"):
            service.get_provider_by_server_identifier(server_identifier=SERVER_IDENTIFIER, tenant_id=TENANT_ID)
    else:
        with pytest.raises(ValueError, match="MCP tool not found"):
            service.get_provider_by_persisted_reference(
                id_or_server_identifier=PROVIDER_UUID if lookup == "persisted_id" else SERVER_IDENTIFIER,
                tenant_id=TENANT_ID,
            )


def test_server_identifier_can_be_reused_across_tenants(service: MCPToolManageService, sqlite_session: Session) -> None:
    foreign = _provider(tenant_id=OTHER_TENANT_ID)
    provider = _provider(provider_id=OTHER_PROVIDER_UUID)
    _persist(sqlite_session, foreign, provider)

    assert (
        service.get_provider_by_server_identifier(server_identifier=SERVER_IDENTIFIER, tenant_id=TENANT_ID).id
        == provider.id
    )


@pytest.mark.usefixtures("reversible_encrypter")
def test_update_with_masked_credentials_preserves_stored_client(
    service: MCPToolManageService, sqlite_session: Session
) -> None:
    """A masked echo of unchanged credentials must not overwrite the stored client.

    The console always sends authentication values, masked when untouched, so
    editing e.g. only the name must keep the real client_id/client_secret that
    the OAuth authorization flow depends on (issue #45210).
    """
    provider = _oauth_provider(sqlite_session, credentials=_manual_client_credentials())
    authentication = _echo_masked_authentication(provider)

    _update_provider(service, authentication=authentication)

    stored = _stored_client_information(service)
    assert stored["client_id"] == MANUAL_CLIENT_ID
    assert stored["encrypted_client_secret"] == "enc::" + MANUAL_CLIENT_SECRET
    assert stored["is_dynamic_registration"] is False
    # The stored form keeps only the encrypted secret; a decrypted client_secret
    # key here means plaintext material was persisted to the database.
    assert "client_secret" not in stored


@pytest.mark.usefixtures("reversible_encrypter")
def test_update_with_masked_credentials_keeps_working_oauth_client_identity(
    service: MCPToolManageService, sqlite_session: Session
) -> None:
    """The client identity read by the authorization flow must survive the update.

    retrieve_client_information() is what auth() puts into the authorization
    URL's client_id parameter; a masked value here is what produced the
    "Client not found" error in issue #45210.
    """
    provider = _oauth_provider(sqlite_session, credentials=_manual_client_credentials())
    authentication = _echo_masked_authentication(provider)

    _update_provider(service, authentication=authentication)

    stored_provider = service.get_provider_by_id(provider_id=PROVIDER_UUID, tenant_id=TENANT_ID)
    client_information = stored_provider.to_entity().retrieve_client_information()
    assert client_information is not None
    assert client_information.client_id == MANUAL_CLIENT_ID
    assert client_information.client_secret == MANUAL_CLIENT_SECRET


@pytest.mark.usefixtures("reversible_encrypter")
def test_update_with_masked_credentials_preserves_active_oauth_tokens(
    service: MCPToolManageService, sqlite_session: Session
) -> None:
    """Editing an authenticated provider without retyping credentials keeps the OAuth tokens.

    The stored payload must survive verbatim: re-serializing only client_information
    would drop access_token/refresh_token and silently de-authenticate the provider
    (retrieve_tokens() returns None while authed stays True).
    """
    provider = _oauth_provider(sqlite_session, credentials=_authenticated_client_credentials())
    authentication = _echo_masked_authentication(provider)

    _update_provider(service, authentication=authentication)

    stored_provider = service.get_provider_by_id(provider_id=PROVIDER_UUID, tenant_id=TENANT_ID)
    stored_credentials = json.loads(stored_provider.encrypted_credentials or "{}")
    assert stored_credentials["access_token"] == "access-token-123456"
    assert stored_credentials["refresh_token"] == "refresh-token-654321"
    assert stored_provider.to_entity().retrieve_tokens() is not None

    stored_client = stored_credentials["client_information"]
    assert stored_client["client_id"] == MANUAL_CLIENT_ID
    assert stored_client["encrypted_client_secret"] == "enc::" + MANUAL_CLIENT_SECRET
    assert "client_secret" not in stored_client


@pytest.mark.usefixtures("reversible_encrypter")
def test_update_with_new_client_credentials_rebuilds_client_information_on_authenticated_provider(
    service: MCPToolManageService, sqlite_session: Session
) -> None:
    """Genuinely new credentials replace the stored client record on an authenticated provider.

    The contrast to the masked-echo case: values the user actually typed are stored as
    a fresh manually-registered record, dropping the previous registration metadata.
    """
    _oauth_provider(sqlite_session, credentials=_authenticated_client_credentials())

    _update_provider(
        service,
        authentication=MCPAuthentication(client_id="rotated-client-id", client_secret="rotated-secret"),
    )

    stored = _stored_client_information(service)
    assert stored["client_id"] == "rotated-client-id"
    assert stored["encrypted_client_secret"] == "enc::rotated-secret"
    assert stored["is_dynamic_registration"] is False
    assert "grant_types" not in stored
    assert "redirect_uris" not in stored


@pytest.mark.usefixtures("reversible_encrypter")
def test_update_with_masked_dcr_credentials_preserves_registration_metadata(
    service: MCPToolManageService, sqlite_session: Session
) -> None:
    """An untouched masked echo on a dynamically registered client changes nothing.

    The registration record must stay verbatim: grant_types, redirect_uris and
    the dynamic-registration marker must not be rewritten by an unrelated edit.
    """
    provider = _oauth_provider(sqlite_session, credentials=_dcr_client_credentials())
    authentication = _echo_masked_authentication(provider)

    _update_provider(service, authentication=authentication)

    stored = _stored_client_information(service)
    assert stored["client_id"] == DCR_CLIENT_ID
    assert stored["client_secret"] == DCR_CLIENT_SECRET
    assert stored["grant_types"] == DCR_GRANT_TYPES
    assert stored["redirect_uris"] == DCR_REDIRECT_URIS
    assert stored["token_endpoint_auth_method"] == "none"
    assert stored.get("is_dynamic_registration", True) is True


@pytest.mark.usefixtures("reversible_encrypter")
def test_update_with_empty_client_secret_preserves_dcr_client_without_secret(
    service: MCPToolManageService, sqlite_session: Session
) -> None:
    """The console sends client_secret="" when a client has no secret.

    That empty string means "no secret", not "change the secret to empty": the
    stored client must be preserved as-is and no encrypted empty secret may be
    introduced.
    """
    provider = _oauth_provider(sqlite_session, credentials=_dcr_client_credentials(with_secret=False))
    masked = provider.to_entity().masked_credentials()

    _update_provider(service, authentication=MCPAuthentication(client_id=masked["client_id"], client_secret=""))

    stored = _stored_client_information(service)
    assert stored["client_id"] == DCR_CLIENT_ID
    assert "encrypted_client_secret" not in stored
    assert "client_secret" not in stored
    assert stored.get("is_dynamic_registration", True) is True


@pytest.mark.usefixtures("reversible_encrypter")
def test_update_with_new_client_credentials_replaces_stored_client(
    service: MCPToolManageService, sqlite_session: Session
) -> None:
    """Genuinely new values must be stored as a fresh manually-registered client."""
    _oauth_provider(sqlite_session, credentials=_dcr_client_credentials())

    _update_provider(
        service,
        authentication=MCPAuthentication(client_id="brand-new-client-id", client_secret="brand-new-secret"),
    )

    stored = _stored_client_information(service)
    assert stored["client_id"] == "brand-new-client-id"
    assert stored["encrypted_client_secret"] == "enc::brand-new-secret"
    assert stored["is_dynamic_registration"] is False
    assert stored["client_name"] == "Dify"


@pytest.mark.usefixtures("reversible_encrypter")
def test_update_with_new_secret_restores_masked_client_id(
    service: MCPToolManageService, sqlite_session: Session
) -> None:
    """A new secret alongside an unchanged masked client_id keeps the real client_id."""
    provider = _oauth_provider(sqlite_session, credentials=_manual_client_credentials())
    masked = provider.to_entity().masked_credentials()

    _update_provider(
        service,
        authentication=MCPAuthentication(client_id=masked["client_id"], client_secret="rotated-secret"),
    )

    stored = _stored_client_information(service)
    assert stored["client_id"] == MANUAL_CLIENT_ID
    assert stored["encrypted_client_secret"] == "enc::rotated-secret"


@pytest.mark.usefixtures("reversible_encrypter")
def test_update_with_new_client_id_restores_masked_client_secret(
    service: MCPToolManageService, sqlite_session: Session
) -> None:
    """A new client_id alongside an unchanged masked client_secret keeps the real secret."""
    provider = _oauth_provider(sqlite_session, credentials=_manual_client_credentials())
    masked = provider.to_entity().masked_credentials()

    _update_provider(
        service,
        authentication=MCPAuthentication(client_id="corrected-client-id", client_secret=masked["client_secret"]),
    )

    stored = _stored_client_information(service)
    assert stored["client_id"] == "corrected-client-id"
    assert stored["encrypted_client_secret"] == "enc::" + MANUAL_CLIENT_SECRET


@pytest.mark.usefixtures("reversible_encrypter")
def test_update_without_stored_client_information_builds_manual_record(
    service: MCPToolManageService, sqlite_session: Session
) -> None:
    """Credentials entered for a provider without stored client_information are built fresh."""
    _oauth_provider(sqlite_session, credentials={})

    _update_provider(service, authentication=MCPAuthentication(client_id="fresh-client-id", client_secret=None))

    stored = _stored_client_information(service)
    assert stored["client_id"] == "fresh-client-id"
    assert "encrypted_client_secret" not in stored
    assert stored["is_dynamic_registration"] is False
