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

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from libs.helper import sha256_hex
from models.oauth import OAuthClient, OAuthGrant
from services.authorization_server.contracts import (
    AccessError,
    AuthorizationRedis,
    AuthorizationServerSettings,
    ClientKind,
    ClientMetadataFetcher,
    Clock,
    OAuthError,
    aware,
)
from services.authorization_server.oauth import (
    client_display_name,
    is_client_metadata_url,
    validate_redirect_uri,
)

logger = logging.getLogger(__name__)

_CLIENT_METADATA_TTL = timedelta(hours=24)
# Caps a client's metadata document or registration body, and so what one client can make us store;
# redirect URIs are not counted. 5 KiB is the client ID metadata document draft's maximum (section 6.6).
CLIENT_METADATA_MAX_BYTES = 5 * 1024
_DCR_IDLE_RETENTION = timedelta(days=30)
DCR_RATE_WINDOW_SECONDS = 3600
_DCR_RATE_KEY = "authorization_server:dcr:{ip}"
# Not an address, so no caller's per-address key can collide with it.
_DCR_GLOBAL_RATE_KEY = "authorization_server:dcr-global"
# Prefix of the client ids that dynamic registration issues.
DCR_CLIENT_ID_PREFIX = "dfokc_"


class ClientRegistry:
    """Public OAuth clients: registered dynamically (``dcr``) or known by a metadata URL (``cimd``)."""

    def __init__(
        self,
        *,
        settings: AuthorizationServerSettings,
        session_maker: sessionmaker[Session],
        redis_client: AuthorizationRedis,
        fetch_client_metadata: ClientMetadataFetcher | None,
        clock: Clock,
    ) -> None:
        self._settings = settings
        self._sessions = session_maker
        self._redis = redis_client
        self._fetch_client_metadata = fetch_client_metadata
        self._now = clock

    def register(self, body: dict[str, Any], *, ip_address: str | None) -> dict[str, Any]:
        """RFC 7591 registration of a public client (secret-based methods are replaced, §3.2.1).

        Every attempt, valid or not, counts against the caller address; attempts the address
        limit lets through count against the deployment-wide ceiling. Both refusals are 429 and
        carry the seconds until the window reopens: ``slow_down`` for the address,
        ``temporarily_unavailable`` for the deployment.
        """
        if not self._settings.client_registration_enabled:
            raise OAuthError("access_denied", "Client registration is turned off", 403)
        count, retry_after = self._count_attempt(_DCR_RATE_KEY.format(ip=ip_address or "unknown"))
        if count > self._settings.client_registrations_per_ip_per_hour:
            raise OAuthError(
                "slow_down", "Too many client registrations; try again later", 429, retry_after=retry_after
            )
        count, retry_after = self._count_attempt(_DCR_GLOBAL_RATE_KEY)
        if count > self._settings.client_registrations_per_hour:
            raise OAuthError(
                "temporarily_unavailable",
                "Client registration is temporarily unavailable; try again later",
                429,
                retry_after=retry_after,
            )
        raw_uris = body.get("redirect_uris")
        uris = [validate_redirect_uri(uri) for uri in raw_uris] if isinstance(raw_uris, list) else []
        if not uris or any(uri is None for uri in uris):
            raise OAuthError("invalid_redirect_uri", "redirect_uris must list HTTPS or loopback HTTP URLs")
        grant_types = body.get("grant_types")
        if grant_types is not None and (not isinstance(grant_types, list) or "authorization_code" not in grant_types):
            raise OAuthError("invalid_client_metadata", "grant_types must include authorization_code")
        name = client_display_name(body.get("client_name"), "MCP client")
        client_id = f"{DCR_CLIENT_ID_PREFIX}{secrets.token_urlsafe(18)}"
        now = self._now()
        with self._sessions.begin() as session:
            session.add(
                OAuthClient(
                    client_id=client_id,
                    client_id_hash=sha256_hex(client_id),
                    kind=ClientKind.DCR,
                    name=name,
                    redirect_uris=[uri for uri in uris if uri],
                )
            )
            # Registrations nobody used within the retention window are garbage.
            active_grant = sa.exists().where(
                OAuthGrant.client_ref == OAuthClient.id,
                OAuthGrant.revoked_at.is_(None),
            )
            session.execute(
                sa.delete(OAuthClient)
                .where(
                    OAuthClient.kind == ClientKind.DCR,
                    sa.func.coalesce(OAuthClient.last_used_at, OAuthClient.created_at) < now - _DCR_IDLE_RETENTION,
                    ~active_grant,
                )
                .execution_options(synchronize_session=False)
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

    def _count_attempt(self, key: str) -> tuple[int, int]:
        """Count one attempt in the key's fixed window; returns the count and the seconds left.

        ``SET NX EX`` creates the counter together with its expiry, so a crash between commands
        cannot leave a counter that blocks its key forever. A counter still found without an
        expiry (it lapsed between the two commands, or predates this scheme) is given one.
        """
        self._redis.set(key, "0", ex=DCR_RATE_WINDOW_SECONDS, nx=True)
        count = self._redis.incr(key)
        remaining = self._redis.ttl(key)
        if remaining < 0:
            self._redis.expire(key, DCR_RATE_WINDOW_SECONDS)
            remaining = DCR_RATE_WINDOW_SECONDS
        return count, max(remaining, 1)

    def resolve(self, raw_client_id: object) -> OAuthClient:
        """The client an authorization request names, as a detached row.

        Registered ids must exist, and registration must be on. Metadata URLs must be on an allowed
        host; they are fetched, validated and cached for a day, and a stale copy keeps a known
        client working while its metadata host is down.
        """
        if not isinstance(raw_client_id, str) or not raw_client_id:
            raise AccessError(422, "invalid_client", "client_id is required")
        with self._sessions() as session:
            cached = self._load(session, raw_client_id)
            if cached is not None:
                session.expunge(cached)
        if not is_client_metadata_url(raw_client_id):
            if cached is None or cached.kind != ClientKind.DCR or not self._settings.client_registration_enabled:
                raise AccessError(422, "invalid_client", "Unknown client")
            return cached
        allowed_hosts = self._settings.client_metadata_hosts
        if allowed_hosts and urlsplit(raw_client_id).hostname not in allowed_hosts:
            raise AccessError(422, "invalid_client", "Clients from this host are not allowed")
        fetched_at = aware(cached.metadata_fetched_at) if cached else None
        if cached is not None and fetched_at is not None and self._now() - fetched_at < _CLIENT_METADATA_TTL:
            return cached
        try:
            name, uris = self._fetch_metadata_document(raw_client_id)
        except AccessError:
            # A stale copy keeps known clients working through a metadata host outage.
            if cached is not None:
                return cached
            raise
        with self._sessions.begin() as session:
            row = self._load(session, raw_client_id)
            if row is None:
                row = OAuthClient(
                    client_id=raw_client_id,
                    client_id_hash=sha256_hex(raw_client_id),
                    kind=ClientKind.CIMD,
                    name=name,
                    redirect_uris=uris,
                )
                session.add(row)
            row.name = name
            row.redirect_uris = uris
            row.metadata_fetched_at = self._now()
            session.flush()
            session.expunge(row)
            return row

    def mark_used(self, session: Session, client_ref: str) -> None:
        """Record that the client just completed a sign-in, which keeps its registration alive."""
        session.execute(
            sa.update(OAuthClient)
            .where(OAuthClient.id == client_ref)
            .values(last_used_at=self._now())
            .execution_options(synchronize_session=False)
        )

    @staticmethod
    def _load(session: Session, client_id: str) -> OAuthClient | None:
        return session.scalar(sa.select(OAuthClient).where(OAuthClient.client_id_hash == sha256_hex(client_id)))

    def _fetch_metadata_document(self, client_id: str) -> tuple[str, list[str]]:
        if self._fetch_client_metadata is None:
            raise AccessError(422, "invalid_client", "Client metadata documents are not supported")
        try:
            status, body = self._fetch_client_metadata(client_id)
        except Exception:
            logger.info("OAuth client metadata fetch failed", exc_info=True)
            raise AccessError(422, "invalid_client", "The client metadata document could not be fetched") from None
        if status != 200 or len(body) > CLIENT_METADATA_MAX_BYTES:
            raise AccessError(422, "invalid_client", "The client metadata document could not be fetched")
        try:
            document = json.loads(body)
        except ValueError:
            raise AccessError(422, "invalid_client", "The client metadata document is not valid JSON") from None
        if not isinstance(document, dict) or document.get("client_id") != client_id:
            raise AccessError(422, "invalid_client", "The client metadata document names a different client")
        raw_uris = document.get("redirect_uris")
        uris = [validate_redirect_uri(uri) for uri in raw_uris] if isinstance(raw_uris, list) else []
        if not uris or any(uri is None for uri in uris):
            raise AccessError(422, "invalid_client", "The client metadata document has invalid redirect URIs")
        hostname = urlsplit(client_id).hostname or "MCP client"
        return client_display_name(document.get("client_name"), hostname), [uri for uri in uris if uri]
