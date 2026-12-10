"""The deployment's OAuth 2.1 authorization server: discovery, consent, codes, the token endpoint.

PKCE S256 only, public clients, resource-bound tokens. One server issues the tokens of every
registered resource: the ``resource`` parameter, else the requested scopes, picks it at consent, and
from then on the code and the grant say which resource they are for. The consent page lives in the
Console; the token and revocation endpoints are called by the agent itself.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Iterable, Mapping
from enum import StrEnum
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from libs.uuid_utils import uuidv7
from models.account import Tenant
from models.oauth import OAuthAccessToken, OAuthClient, OAuthGrant, OAuthRefreshToken
from services.authorization_server.clients import ClientRegistry
from services.authorization_server.contracts import (
    CONNECTIONS_UNAVAILABLE,
    AccessError,
    AuthorizationRedis,
    AuthorizationServerSettings,
    AuthorizationUrls,
    Clock,
    ConsentSection,
    GrantKind,
    Reach,
    ResourceSpec,
    access_unavailable,
    aware,
    sha256_hex,
)
from services.authorization_server.oauth import (
    AUTHORIZATION_CODE_TTL_SECONDS,
    OAuthError,
    is_pkce_challenge,
    parse_requested_scopes,
    redirect_uri_matches,
    verify_pkce,
)
from services.authorization_server.registry import ProtectedResource, ResourceRegistry
from services.authorization_server.tokens import member_active

CODE_REPLAY_MEMORY_SECONDS = 600
_CODE_KEY = "authorization_server:code:{ref}"
_CODE_USED_KEY = "authorization_server:code_used:{ref}"
_CODE_REPLAYED_KEY = "authorization_server:code_replayed:{ref}"


def protected_resource_metadata(spec: ResourceSpec, urls: AuthorizationUrls, *, served_path: str) -> dict[str, Any]:
    """RFC 9728 metadata for the resource as served at ``served_path``, its path or an alias."""
    return {
        "resource": urls.resource_url(served_path),
        "authorization_servers": [urls.issuer],
        "bearer_methods_supported": ["header"],
        "resource_name": spec.name,
        "scopes_supported": list(spec.scopes),
    }


def authorization_server_metadata(
    specs: Iterable[ResourceSpec], urls: AuthorizationUrls, settings: AuthorizationServerSettings
) -> dict[str, Any]:
    """RFC 8414 metadata: PKCE S256 only, public clients, metadata documents and, if enabled, registration."""
    return {
        "issuer": urls.issuer,
        "authorization_endpoint": urls.authorize,
        "token_endpoint": urls.token,
        **({"registration_endpoint": urls.register} if settings.client_registration_enabled else {}),
        "revocation_endpoint": urls.revocation,
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "revocation_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": list(dict.fromkeys(scope for spec in specs for scope in spec.scopes)),
        "client_id_metadata_document_supported": True,
        "authorization_response_iss_parameter_supported": True,
    }


class AuthorizationServer:
    """Validates authorization requests, mints single-use codes and redeems codes and refresh tokens."""

    def __init__(
        self,
        *,
        settings: AuthorizationServerSettings,
        resources: ResourceRegistry,
        session_maker: sessionmaker[Session],
        redis_client: AuthorizationRedis,
        clients: ClientRegistry,
        clock: Clock,
    ) -> None:
        self._settings = settings
        self._resources = resources
        self._sessions = session_maker
        self._redis = redis_client
        self._clients = clients
        self._now = clock

    # -- Discovery and registration ---------------------------------------------------------------

    def resource_metadata(self, path: str, urls: AuthorizationUrls) -> dict[str, Any] | None:
        """The RFC 9728 document of the resource at ``path``, if this deployment offers one there.

        ``path`` is the resource's path or an alias; the document's ``resource`` is the URL of ``path``.
        """
        entry = self._resources.by_path(path)
        if entry is None or not entry.policy.enabled():
            return None
        return protected_resource_metadata(entry.spec, urls, served_path=path)

    def server_metadata(self, urls: AuthorizationUrls) -> dict[str, Any] | None:
        """The RFC 8414 document, unless this deployment offers no resource at all."""
        enabled = self._resources.enabled()
        if not enabled:
            return None
        return authorization_server_metadata([entry.spec for entry in enabled], urls, self._settings)

    def require_enabled(self) -> None:
        """Raise the 404 access error when this deployment offers no resource at all."""
        if not self._resources.enabled():
            raise access_unavailable()

    def register_client(self, body: dict[str, Any], *, ip_address: str | None) -> dict[str, Any]:
        """Dynamic client registration (RFC 7591); a client may then ask for any resource."""
        self.require_enabled()
        return self._clients.register(body, ip_address=ip_address)

    # -- Consent page ---------------------------------------------------------------------------

    def describe(
        self, *, account_id: str, tenant_id: str, params: dict[str, Any], urls: AuthorizationUrls
    ) -> dict[str, Any]:
        """What the consent page shows for a valid request: the resource's own fields, client, scopes, workspace."""
        request = self._parse_request(params, urls)
        entry: ProtectedResource = request["entry"]
        with self._sessions() as session:
            tenant_name = session.scalar(sa.select(Tenant.name).where(Tenant.id == tenant_id)) or ""
        spec = entry.spec
        return {
            "resource": {"path": spec.path, "name": spec.name, "scopes": list(spec.scopes)},
            "form": {"reaches": list(spec.consent.reaches), "sections": list(spec.consent.sections)},
            "client": {
                "kind": request["client"].kind,
                "name": request["client"].name,
                "redirect_host": urlsplit(request["redirect_uri"]).netloc,
            },
            "scopes": request["scopes"],
            "workspace": {"id": tenant_id, "name": tenant_name},
            "sections": entry.policy.describe_consent(account_id=account_id, tenant_id=tenant_id),
        }

    def decide(
        self, *, account_id: str, tenant_id: str, body: dict[str, Any], urls: AuthorizationUrls
    ) -> dict[str, str]:
        """The member's answer: where the browser goes next, with a code on approval or `access_denied`.

        The answer is ``reach`` (absent: this workspace), ``scopes`` (absent: the resource's least
        access) and ``sections``, one answer per section of the resource's consent form.
        """
        request = self._parse_request(body, urls)
        entry: ProtectedResource = request["entry"]
        redirect = _with_query(
            request["redirect_uri"], {"iss": urls.issuer, **({"state": request["state"]} if request["state"] else {})}
        )
        if body.get("approve") is not True:
            return {"redirect_to": _with_query(redirect, {"error": "access_denied"})}
        reach = _chosen_reach(body.get("reach"), entry.spec)
        scopes = _chosen_scopes(body.get("scopes"), entry.spec)
        limits = _consent_limits(entry, body.get("sections"), account_id=account_id, tenant_id=tenant_id)
        code = secrets.token_urlsafe(32)
        payload = {
            "client_ref": request["client"].id,
            "client_id": request["client"].client_id,
            "client_name": request["client"].name,
            "account_id": account_id,
            "tenant_id": reach.grant_tenant_id(tenant_id),
            "scopes": scopes,
            "limits": limits,
            "redirect_uri": request["redirect_uri"],
            "code_challenge": request["code_challenge"],
            # Read by pods of the previous release that redeem a code issued here.
            "resource": urls.resource_url(entry.spec.path),
            "resource_path": entry.spec.path,
        }
        self._redis.setex(_CODE_KEY.format(ref=sha256_hex(code)), AUTHORIZATION_CODE_TTL_SECONDS, json.dumps(payload))
        return {"redirect_to": _with_query(redirect, {"code": code})}

    def _parse_request(self, params: dict[str, Any], urls: AuthorizationUrls) -> dict[str, Any]:
        self.require_enabled()
        if params.get("response_type") != "code":
            raise AccessError(422, "unsupported_response_type", "response_type must be code")
        client = self._clients.resolve(params.get("client_id"))
        redirect_uri = params.get("redirect_uri")
        if not isinstance(redirect_uri, str) or not redirect_uri_matches(list(client.redirect_uris), redirect_uri):
            raise AccessError(422, "invalid_redirect_uri", "redirect_uri is not registered for this client")
        if params.get("code_challenge_method") != "S256" or not is_pkce_challenge(params.get("code_challenge")):
            raise AccessError(422, "invalid_request", "PKCE with code_challenge_method=S256 is required")
        scope = params.get("scope")
        entry = self._resources.requested(resource=params.get("resource"), scope=scope, urls=urls)
        if not entry.policy.enabled():
            raise access_unavailable()
        state = params.get("state") if isinstance(params.get("state"), str) and params.get("state") else None
        if state and len(state) > 1024:
            raise AccessError(422, "invalid_request", "state is too long")
        return {
            "entry": entry,
            "client": client,
            "redirect_uri": redirect_uri,
            "code_challenge": params["code_challenge"],
            "state": state,
            "scopes": parse_requested_scopes(
                scope if isinstance(scope, str) else None, entry.spec.scopes, entry.spec.default_scope
            ),
        }

    # -- Token endpoint -------------------------------------------------------------------------

    def exchange_token(self, form: dict[str, Any], urls: AuthorizationUrls) -> dict[str, Any]:
        """RFC 6749 token endpoint: redeem an authorization code or rotate a refresh token."""
        if not self._resources.enabled():
            raise _unavailable()
        grant_type = form.get("grant_type")
        if grant_type == "authorization_code":
            outcome = self._exchange_code(form, urls)
        elif grant_type == "refresh_token":
            outcome = self._refresh(form, urls)
        else:
            raise OAuthError("unsupported_grant_type", "grant_type must be authorization_code or refresh_token")
        # Refusals are returned, not raised, inside the transactions above so revocations commit.
        if isinstance(outcome, OAuthError):
            raise outcome
        return outcome

    def _exchange_code(self, form: dict[str, Any], urls: AuthorizationUrls) -> dict[str, Any] | OAuthError:
        code = form.get("code") if isinstance(form.get("code"), str) else ""
        client_id = form.get("client_id")
        if not code or not isinstance(client_id, str):
            raise OAuthError("invalid_request", "code and client_id are required")
        code_ref = sha256_hex(code)
        used_key = _CODE_USED_KEY.format(ref=code_ref)
        raw = self._redis.get(_CODE_KEY.format(ref=code_ref))
        if raw is None:
            return self._refuse_spent_code(code_ref)
        payload = json.loads(raw)
        entry = self._resources.by_path(payload["resource_path"])
        if entry is None or not entry.policy.enabled():
            return _unavailable()
        # Single use. The id of the connection this redemption will create is reserved under the
        # "used" marker atomically, and before the code itself goes away: any other presentation
        # of the code, however it interleaves with this one, finds the marker and so the grant.
        grant_id = str(uuidv7())
        if not self._redis.set(used_key, grant_id, ex=CODE_REPLAY_MEMORY_SECONDS, nx=True):
            return self._refuse_spent_code(code_ref)
        self._redis.delete(_CODE_KEY.format(ref=code_ref))
        rejection = _check_redemption(form, payload, client_id=client_id, entry=entry, urls=urls)
        if rejection is not None:
            # The code is burnt but nothing was issued for it: it is simply invalid from now on.
            self._redis.delete(used_key)
            return rejection
        with self._sessions.begin() as session:
            # Connecting the same client again with the same reach (one workspace, or all of them)
            # replaces the earlier connection, once the new one has its limits.
            previous = session.scalars(
                sa.select(OAuthGrant.id).where(
                    OAuthGrant.resource.in_(entry.spec.paths),
                    OAuthGrant.account_id == payload["account_id"],
                    OAuthGrant.tenant_id.is_not_distinct_from(payload["tenant_id"]),
                    OAuthGrant.client_ref == payload["client_ref"],
                    OAuthGrant.revoked_at.is_(None),
                )
            ).all()
            grant = entry.tokens.create_grant(
                session,
                account_id=payload["account_id"],
                tenant_id=payload["tenant_id"],
                kind=GrantKind.OAUTH,
                name=payload["client_name"],
                scopes=payload["scopes"],
                client_ref=payload["client_ref"],
                expires_at=None,
                grant_id=grant_id,
            )
            self._clients.mark_used(session, payload["client_ref"])
            tokens = entry.tokens.issue_tokens(session, grant)
        entry.store_limits(self._sessions, grant_id=grant_id, tenant_id=payload["tenant_id"], limits=payload["limits"])
        with self._sessions.begin() as session:
            for previous_id in previous:
                entry.tokens.revoke_grant(session, previous_id, reason="replaced")
        if self._redis.get(_CODE_REPLAYED_KEY.format(ref=code_ref)) is not None:
            # The code was presented again while this redemption was in flight, before there was a
            # committed connection for that caller to revoke. End it here instead.
            return self._revoke_replayed(grant_id)
        return tokens

    def _refuse_spent_code(self, code_ref: str) -> OAuthError:
        """Answer for a code that is gone; if it was redeemed, also end what that redemption issued."""
        used = self._redis.get(_CODE_USED_KEY.format(ref=code_ref))
        if used is None:
            return OAuthError("invalid_grant", "The authorization code is invalid or expired")
        # Tell a redemption that has not committed yet (its grant cannot be revoked here) to undo itself.
        self._redis.setex(_CODE_REPLAYED_KEY.format(ref=code_ref), CODE_REPLAY_MEMORY_SECONDS, "1")
        return self._revoke_replayed(used.decode() if isinstance(used, bytes) else str(used))

    def _revoke_replayed(self, grant_id: str) -> OAuthError:
        # A replayed code may be stolen: end what the first exchange issued (RFC 6749 §4.1.2).
        with self._sessions.begin() as session:
            # A redemption that has not committed has no row yet; it finds the replay marker and ends itself.
            path = session.scalar(sa.select(OAuthGrant.resource).where(OAuthGrant.id == grant_id))
            entry = self._resources.by_path(path) if path else None
            if entry is not None:
                entry.tokens.revoke_grant(session, grant_id, reason="authorization_code_replayed")
        return OAuthError("invalid_grant", "The authorization code was already used")

    def _refresh(self, form: dict[str, Any], urls: AuthorizationUrls) -> dict[str, Any] | OAuthError:
        refresh_token = form.get("refresh_token") if isinstance(form.get("refresh_token"), str) else ""
        # Clients are public (no client authentication), so RFC 6749 §6 binds the refresh token to
        # the client it was issued to: the client must name itself, as it does when redeeming a code.
        client_id = form.get("client_id")
        if not isinstance(client_id, str) or not client_id:
            raise OAuthError("invalid_request", "refresh_token and client_id are required")
        with self._sessions.begin() as session:
            row = session.scalar(
                sa.select(OAuthRefreshToken)
                .where(OAuthRefreshToken.token_hash == sha256_hex(refresh_token))
                .with_for_update()
            )
            grant = session.get(OAuthGrant, row.grant_id) if row else None
            entry = self._resources.by_path(grant.resource) if grant else None
            if row is None or grant is None or entry is None:
                return OAuthError("invalid_grant", "The refresh token is invalid")
            if not entry.policy.enabled():
                return _unavailable()
            if grant.revoked_at is not None:
                return OAuthError("invalid_grant", "The refresh token is invalid")
            client = session.get(OAuthClient, grant.client_ref) if grant.client_ref else None
            if client is None or client_id != client.client_id:
                return OAuthError("invalid_grant", "The refresh token belongs to another client")
            if row.rotated_at is not None:
                # Refresh tokens rotate: a second use means a copy leaked. End the whole connection.
                entry.tokens.revoke_grant(session, grant.id, reason="refresh_token_reused")
                return OAuthError("invalid_grant", "The refresh token was already used")
            if aware(row.expires_at) <= self._now() or not member_active(session, grant):
                return OAuthError("invalid_grant", "The refresh token is no longer valid")
            if not _names_resource(form, entry, urls):
                return OAuthError("invalid_target", "resource does not match the authorization")
            row.rotated_at = self._now()
            return entry.tokens.issue_tokens(session, grant)

    def revoke_token(self, form: dict[str, Any]) -> None:
        """RFC 7009: revoking any token of a connection ends the connection; unknown tokens are fine."""
        token = form.get("token") if isinstance(form.get("token"), str) else ""
        if not token:
            raise OAuthError("invalid_request", "token is required")
        token_hash = sha256_hex(token)
        with self._sessions.begin() as session:
            grants = sa.select(OAuthGrant)
            grant = session.scalar(
                grants.join(OAuthAccessToken, OAuthAccessToken.grant_id == OAuthGrant.id).where(
                    OAuthAccessToken.token_hash == token_hash
                )
            ) or session.scalar(
                grants.join(OAuthRefreshToken, OAuthRefreshToken.grant_id == OAuthGrant.id).where(
                    OAuthRefreshToken.token_hash == token_hash
                )
            )
            entry = self._resources.by_path(grant.resource) if grant else None
            if grant is not None and entry is not None:
                entry.tokens.revoke_grant(session, grant.id, reason="client_revocation")


def _unavailable() -> OAuthError:
    """The token endpoint's refusal while the deployment does not offer the resource."""
    return OAuthError("invalid_request", CONNECTIONS_UNAVAILABLE)


def _names_resource(form: dict[str, Any], entry: ProtectedResource, urls: AuthorizationUrls) -> bool:
    """Whether a token request is for the resource; one without a ``resource`` parameter is."""
    resource = form.get("resource")
    return not isinstance(resource, str) or not resource or entry.names(resource, urls)


def _check_redemption(
    form: dict[str, Any],
    payload: dict[str, Any],
    *,
    client_id: str,
    entry: ProtectedResource,
    urls: AuthorizationUrls,
) -> OAuthError | None:
    """Why this token request may not redeem the code it presented, if it may not."""
    if payload["client_id"] != client_id:
        return OAuthError("invalid_grant", "The authorization code is invalid")
    if form.get("redirect_uri") not in (None, payload["redirect_uri"]):
        return OAuthError("invalid_grant", "redirect_uri does not match the authorization")
    if not _names_resource(form, entry, urls):
        return OAuthError("invalid_target", "resource does not match the authorization")
    if not verify_pkce(form.get("code_verifier"), payload["code_challenge"]):
        return OAuthError("invalid_grant", "PKCE verification failed")
    return None


def _offered[Option: StrEnum](raw: object, options: tuple[Option, ...], *, field: str) -> Option:
    """The option of the consent form that ``raw`` names; anything else is refused, never widened."""
    chosen = next((option for option in options if option == raw), None)
    if chosen is None:
        raise AccessError(422, "invalid_request", f"{field} is not one this resource offers")
    return chosen


def _chosen_reach(raw: object, spec: ResourceSpec) -> Reach:
    """The reach the member picked; none picked means this workspace."""
    return _offered(Reach.WORKSPACE if raw is None else raw, spec.consent.reaches, field="reach")


def _chosen_scopes(raw: object, spec: ResourceSpec) -> list[str]:
    """The scopes the member picked, in the resource's order; none picked means the least access."""
    if raw is None:
        return [spec.default_scope]
    if not isinstance(raw, list):
        raise AccessError(422, "invalid_scope", "scopes must be a list")
    if not raw:
        raise AccessError(422, "invalid_scope", "Choose at least one scope")
    if any(scope not in spec.scopes for scope in raw):
        raise AccessError(422, "invalid_scope", "scopes must be scopes of this resource")
    return [scope for scope in spec.scopes if scope in raw]


def _consent_limits(
    entry: ProtectedResource, raw: object, *, account_id: str, tenant_id: str
) -> dict[ConsentSection, object]:
    """What the resource's policy made of the answer to each section of its consent form."""
    if raw is None:
        raw = {}
    if not isinstance(raw, Mapping):
        raise AccessError(422, "invalid_request", "sections must map each section to its answer")
    declared = entry.spec.consent.sections
    answers = {_offered(key, declared, field="section"): answer for key, answer in raw.items()}
    if set(answers) != set(declared):
        raise AccessError(422, "invalid_request", "sections must answer every section of the consent form")
    return {
        section: entry.policy.check_consent(account_id=account_id, tenant_id=tenant_id, section=section, answer=answer)
        for section, answer in answers.items()
    }


def _with_query(url: str, params: dict[str, str]) -> str:
    parts = urlsplit(url)
    query = [*parse_qsl(parts.query, keep_blank_values=True), *params.items()]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))
