"""The OAuth client registry: dynamic registration (RFC 7591) and client ID metadata documents.

Registration is unauthenticated, so it is bounded twice per fixed one-hour window: per caller
address and, because that address can be shared behind a proxy that does not forward it or
rotated by an attacker, for the whole deployment. Idle registrations are purged on every
successful registration, so the deployment-wide limit also bounds how many unused clients can
exist: at most that many per hour of the ``_DCR_IDLE_RETENTION`` window.

The deployment can turn registration off and limit which hosts metadata documents come from. Both
are checked when a client asks for consent; connections that already exist are not affected.
"""

from __future__ import annotations

import json
import logging
import secrets
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

from services.authorization_server.contracts import (
    AuthorizationServerSettings,
    ClientKind,
    ClientMetadataFetcher,
    Clock,
)
from services.authorization_server.errors import (
    InvalidAuthorizationRequestError,
    OAuthError,
    OAuthErrorCode,
    RegistrationClosedError,
    RegistrationThrottledError,
)
from services.authorization_server.oauth import (
    client_display_name,
    is_client_metadata_url,
    validate_redirect_uri,
)
from services.authorization_server.ports import ClientRecord, ClientStore, RegistrationRateLimit

logger = logging.getLogger(__name__)

_CLIENT_METADATA_TTL = timedelta(hours=24)
# Caps a client's metadata document or registration body, and so what one client can make us store;
# redirect URIs are not counted. 5 KiB is the client ID metadata document draft's maximum (section 6.6).
CLIENT_METADATA_MAX_BYTES = 5 * 1024
_DCR_IDLE_RETENTION = timedelta(days=30)
# Prefix of the client ids that dynamic registration issues.
DCR_CLIENT_ID_PREFIX = "dfokc_"


class ClientRegistry:
    """Public OAuth clients: registered dynamically (``dcr``) or known by a metadata URL (``cimd``)."""

    def __init__(
        self,
        *,
        settings: AuthorizationServerSettings,
        clients: ClientStore,
        rate_limit: RegistrationRateLimit,
        fetch_client_metadata: ClientMetadataFetcher | None,
        clock: Clock,
    ) -> None:
        self._settings = settings
        self._clients = clients
        self._rate_limit = rate_limit
        self._fetch_client_metadata = fetch_client_metadata
        self._now = clock

    def register(self, body: dict[str, Any], *, ip_address: str | None) -> dict[str, Any]:
        """RFC 7591 registration of a public client (secret-based methods are replaced, §3.2.1).

        Every attempt, valid or not, counts against the caller address; attempts the address
        limit lets through count against the deployment-wide ceiling. Both refusals are
        ``RegistrationThrottledError`` and carry the seconds until the window reopens: ``slow_down``
        for the address, ``temporarily_unavailable`` for the deployment.
        """
        if not self._settings.client_registration_enabled:
            raise RegistrationClosedError()
        attempts = self._rate_limit.count_from(ip_address)
        if attempts.count > self._settings.client_registrations_per_ip_per_hour:
            raise RegistrationThrottledError(
                OAuthErrorCode.SLOW_DOWN,
                "Too many client registrations; try again later",
                retry_after=attempts.retry_after,
            )
        attempts = self._rate_limit.count_all()
        if attempts.count > self._settings.client_registrations_per_hour:
            raise RegistrationThrottledError(
                OAuthErrorCode.TEMPORARILY_UNAVAILABLE,
                "Client registration is temporarily unavailable; try again later",
                retry_after=attempts.retry_after,
            )
        raw_uris = body.get("redirect_uris")
        uris = [validate_redirect_uri(uri) for uri in raw_uris] if isinstance(raw_uris, list) else []
        if not uris or any(uri is None for uri in uris):
            raise OAuthError(OAuthErrorCode.INVALID_REDIRECT_URI, "redirect_uris must list HTTPS or loopback HTTP URLs")
        grant_types = body.get("grant_types")
        if grant_types is not None and (not isinstance(grant_types, list) or "authorization_code" not in grant_types):
            raise OAuthError(OAuthErrorCode.INVALID_CLIENT_METADATA, "grant_types must include authorization_code")
        name = client_display_name(body.get("client_name"), "MCP client")
        client_id = f"{DCR_CLIENT_ID_PREFIX}{secrets.token_urlsafe(18)}"
        now = self._now()
        # Registrations nobody used within the retention window are garbage.
        self._clients.register_dynamic(
            client_id=client_id,
            name=name,
            redirect_uris=[uri for uri in uris if uri],
            purge_idle_before=now - _DCR_IDLE_RETENTION,
        )
        return {
            "client_id": client_id,
            "client_id_issued_at": int(now.timestamp()),
            "client_name": name,
            "redirect_uris": uris,
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        }

    def resolve(self, raw_client_id: object) -> ClientRecord:
        """The client an authorization request names.

        Registered ids must exist, and registration must be on. Metadata URLs must be on an allowed
        host; they are fetched, validated and cached for a day, and a stale copy keeps a known
        client working while its metadata host is down.
        """
        if not isinstance(raw_client_id, str) or not raw_client_id:
            raise InvalidAuthorizationRequestError(OAuthErrorCode.INVALID_CLIENT, "client_id is required")
        cached = self._clients.find(raw_client_id)
        if not is_client_metadata_url(raw_client_id):
            if cached is None or cached.kind != ClientKind.DCR or not self._settings.client_registration_enabled:
                raise InvalidAuthorizationRequestError(OAuthErrorCode.INVALID_CLIENT, "Unknown client")
            return cached
        allowed_hosts = self._settings.client_metadata_hosts
        if allowed_hosts and urlsplit(raw_client_id).hostname not in allowed_hosts:
            raise InvalidAuthorizationRequestError(
                OAuthErrorCode.INVALID_CLIENT, "Clients from this host are not allowed"
            )
        fetched_at = cached.metadata_fetched_at if cached else None
        if cached is not None and fetched_at is not None and self._now() - fetched_at < _CLIENT_METADATA_TTL:
            return cached
        try:
            name, uris = self._fetch_metadata_document(raw_client_id)
        except InvalidAuthorizationRequestError:
            # A stale copy keeps known clients working through a metadata host outage.
            if cached is not None:
                return cached
            raise
        return self._clients.save_metadata(
            client_id=raw_client_id, name=name, redirect_uris=uris, fetched_at=self._now()
        )

    def _fetch_metadata_document(self, client_id: str) -> tuple[str, list[str]]:
        if self._fetch_client_metadata is None:
            raise InvalidAuthorizationRequestError(
                OAuthErrorCode.INVALID_CLIENT, "Client metadata documents are not supported"
            )
        try:
            status, body = self._fetch_client_metadata(client_id)
        except Exception:
            logger.info("OAuth client metadata fetch failed", exc_info=True)
            raise InvalidAuthorizationRequestError(
                OAuthErrorCode.INVALID_CLIENT, "The client metadata document could not be fetched"
            ) from None
        if status != 200 or len(body) > CLIENT_METADATA_MAX_BYTES:
            raise InvalidAuthorizationRequestError(
                OAuthErrorCode.INVALID_CLIENT, "The client metadata document could not be fetched"
            )
        try:
            document = json.loads(body)
        except ValueError:
            raise InvalidAuthorizationRequestError(
                OAuthErrorCode.INVALID_CLIENT, "The client metadata document is not valid JSON"
            ) from None
        if not isinstance(document, dict) or document.get("client_id") != client_id:
            raise InvalidAuthorizationRequestError(
                OAuthErrorCode.INVALID_CLIENT, "The client metadata document names a different client"
            )
        raw_uris = document.get("redirect_uris")
        uris = [validate_redirect_uri(uri) for uri in raw_uris] if isinstance(raw_uris, list) else []
        if not uris or any(uri is None for uri in uris):
            raise InvalidAuthorizationRequestError(
                OAuthErrorCode.INVALID_CLIENT, "The client metadata document has invalid redirect URIs"
            )
        hostname = urlsplit(client_id).hostname or "MCP client"
        return client_display_name(document.get("client_name"), hostname), [uri for uri in uris if uri]
