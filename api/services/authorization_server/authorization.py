"""The OAuth 2.1 authorization server for one protected resource: consent, codes, the token endpoint.

PKCE S256 only, public clients, resource-bound tokens. Resources share the tables and Redis, so
every code and grant is looked up together with the resource it was issued for. The consent page
lives in the Console; the token and revocation endpoints are called by the agent itself.
"""

from __future__ import annotations

import json
import secrets
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from libs.uuid_utils import uuidv7
from models.account import Tenant
from models.oauth import OAuthAccessToken, OAuthClient, OAuthGrant, OAuthRefreshToken
from services.authorization_server.clients import ClientRegistry
from services.authorization_server.contracts import (
    AccessError,
    AuthorizationRedis,
    AuthorizationUrls,
    Clock,
    access_unavailable,
    aware,
)
from services.authorization_server.oauth import (
    AUTHORIZATION_CODE_TTL_SECONDS,
    OAuthError,
    is_pkce_challenge,
    parse_requested_scopes,
    redirect_uri_matches,
    same_resource,
    sha256_hex,
    verify_pkce,
)
from services.authorization_server.profile import ResourcePolicy, ResourceSpec
from services.authorization_server.tokens import GrantStore, account_member_active, member_active

CODE_REPLAY_MEMORY_SECONDS = 600
_CODE_KEY = "authorization_server:code:{ref}"
_CODE_USED_KEY = "authorization_server:code_used:{ref}"
_CODE_REPLAYED_KEY = "authorization_server:code_replayed:{ref}"


def protected_resource_metadata(spec: ResourceSpec, urls: AuthorizationUrls) -> dict[str, Any]:
    """RFC 9728 metadata for the resource."""
    return {
        "resource": urls.resource,
        "authorization_servers": [urls.issuer],
        "bearer_methods_supported": ["header"],
        "resource_name": spec.name,
        "scopes_supported": list(spec.scopes),
    }


def authorization_server_metadata(spec: ResourceSpec, urls: AuthorizationUrls) -> dict[str, Any]:
    """RFC 8414 metadata: PKCE S256 only, public clients, metadata documents and registration."""
    return {
        "issuer": urls.issuer,
        "authorization_endpoint": urls.authorize,
        "token_endpoint": urls.token,
        "registration_endpoint": urls.register,
        "revocation_endpoint": urls.revocation,
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "revocation_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": list(spec.scopes),
        "client_id_metadata_document_supported": True,
        "authorization_response_iss_parameter_supported": True,
    }


class AuthorizationServer:
    """Validates authorization requests, mints single-use codes and redeems codes and refresh tokens."""

    def __init__(
        self,
        *,
        spec: ResourceSpec,
        policy: ResourcePolicy,
        session_maker: sessionmaker[Session],
        redis_client: AuthorizationRedis,
        clients: ClientRegistry,
        tokens: GrantStore,
        clock: Clock,
    ) -> None:
        self._spec = spec
        self._policy = policy
        self._sessions = session_maker
        self._redis = redis_client
        self._clients = clients
        self._tokens = tokens
        self._now = clock

    # -- Consent page ---------------------------------------------------------------------------

    def describe(
        self, *, account_id: str, tenant_id: str, params: dict[str, Any], urls: AuthorizationUrls
    ) -> dict[str, Any]:
        """What the consent page shows for a valid request: the resource's own fields, client, scopes, workspace."""
        self._require_enabled()
        request = self._parse_request(params, urls)
        with self._sessions() as session:
            tenant_name = session.scalar(sa.select(Tenant.name).where(Tenant.id == tenant_id)) or ""
        return {
            **self._policy.describe_consent(account_id=account_id, tenant_id=tenant_id),
            "client": {
                "kind": request["client"].kind,
                "name": request["client"].name,
                "redirect_host": urlsplit(request["redirect_uri"]).netloc,
            },
            "scopes": request["scopes"],
            "workspace": {"id": tenant_id, "name": tenant_name},
        }

    def decide(
        self, *, account_id: str, tenant_id: str, body: dict[str, Any], urls: AuthorizationUrls
    ) -> dict[str, str]:
        """The member's answer: where the browser goes next, with a code on approval or `access_denied`."""
        self._require_enabled()
        request = self._parse_request(body, urls)
        redirect = _with_query(
            request["redirect_uri"], {"iss": urls.issuer, **({"state": request["state"]} if request["state"] else {})}
        )
        if body.get("approve") is not True:
            return {"redirect_to": _with_query(redirect, {"error": "access_denied"})}
        limits = self._policy.check_consent(account_id=account_id, tenant_id=tenant_id, body=body)
        code = secrets.token_urlsafe(32)
        payload = {
            "client_ref": request["client"].id,
            "client_id": request["client"].client_id,
            "client_name": request["client"].name,
            "account_id": account_id,
            "tenant_id": tenant_id,
            "scopes": request["scopes"],
            "limits": limits,
            "redirect_uri": request["redirect_uri"],
            "code_challenge": request["code_challenge"],
            "resource": urls.resource,
        }
        self._redis.setex(
            _CODE_KEY.format(ref=self._code_ref(code)), AUTHORIZATION_CODE_TTL_SECONDS, json.dumps(payload)
        )
        return {"redirect_to": _with_query(redirect, {"code": code})}

    def _require_enabled(self) -> None:
        if not self._policy.enabled():
            raise access_unavailable()

    def _code_ref(self, code: str) -> str:
        """The Redis key part of a code; it names the resource, so no other resource can redeem the code."""
        return f"{self._spec.path}:{sha256_hex(code)}"

    def _parse_request(self, params: dict[str, Any], urls: AuthorizationUrls) -> dict[str, Any]:
        if params.get("response_type") != "code":
            raise AccessError(422, "unsupported_response_type", "response_type must be code")
        client = self._clients.resolve(params.get("client_id"))
        redirect_uri = params.get("redirect_uri")
        if not isinstance(redirect_uri, str) or not redirect_uri_matches(list(client.redirect_uris), redirect_uri):
            raise AccessError(422, "invalid_redirect_uri", "redirect_uri is not registered for this client")
        if params.get("code_challenge_method") != "S256" or not is_pkce_challenge(params.get("code_challenge")):
            raise AccessError(422, "invalid_request", "PKCE with code_challenge_method=S256 is required")
        resource = params.get("resource")
        if resource not in (None, "") and (not isinstance(resource, str) or not same_resource(resource, urls.resource)):
            raise AccessError(422, "invalid_target", "resource must be this server's MCP endpoint")
        state = params.get("state") if isinstance(params.get("state"), str) and params.get("state") else None
        if state and len(state) > 1024:
            raise AccessError(422, "invalid_request", "state is too long")
        scope = params.get("scope")
        return {
            "client": client,
            "redirect_uri": redirect_uri,
            "code_challenge": params["code_challenge"],
            "state": state,
            "scopes": parse_requested_scopes(
                scope if isinstance(scope, str) else None, self._spec.scopes, self._spec.default_scope
            ),
        }

    # -- Token endpoint -------------------------------------------------------------------------

    def exchange_token(self, form: dict[str, Any], urls: AuthorizationUrls) -> dict[str, Any]:
        """RFC 6749 token endpoint: redeem an authorization code or rotate a refresh token."""
        if not self._policy.enabled():
            raise OAuthError("invalid_request", "Agent connections are not enabled", 400)
        grant_type = form.get("grant_type")
        if grant_type == "authorization_code":
            outcome = self._exchange_code(form, urls)
        elif grant_type == "refresh_token":
            outcome = self._refresh(form)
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
        code_ref = self._code_ref(code)
        used_key = _CODE_USED_KEY.format(ref=code_ref)
        raw = self._redis.get(_CODE_KEY.format(ref=code_ref))
        # Single use. The id of the connection this redemption will create is reserved under the
        # "used" marker atomically, and before the code itself goes away: any other presentation
        # of the code, however it interleaves with this one, finds the marker and so the grant.
        grant_id = str(uuidv7())
        if raw is None or not self._redis.set(used_key, grant_id, ex=CODE_REPLAY_MEMORY_SECONDS, nx=True):
            return self._refuse_spent_code(code_ref)
        self._redis.delete(_CODE_KEY.format(ref=code_ref))
        payload = json.loads(raw)
        rejection = _check_redemption(form, payload, client_id)
        if rejection is not None:
            # The code is burnt but nothing was issued for it: it is simply invalid from now on.
            self._redis.delete(used_key)
            return rejection
        with self._sessions.begin() as session:
            if not account_member_active(session, account_id=payload["account_id"], tenant_id=payload["tenant_id"]):
                self._redis.delete(used_key)
                return OAuthError("invalid_grant", "The workspace membership is no longer active")
            # Connecting the same client again in the same workspace replaces the earlier connection.
            previous = session.scalars(
                sa.select(OAuthGrant.id).where(
                    OAuthGrant.resource == self._spec.path,
                    OAuthGrant.account_id == payload["account_id"],
                    OAuthGrant.tenant_id == payload["tenant_id"],
                    OAuthGrant.client_ref == payload["client_ref"],
                    OAuthGrant.revoked_at.is_(None),
                )
            ).all()
            for previous_id in previous:
                self._tokens.revoke_grant(session, previous_id, reason="replaced")
            grant = self._tokens.create_grant(
                session,
                account_id=payload["account_id"],
                tenant_id=payload["tenant_id"],
                kind="oauth",
                name=payload["client_name"],
                scopes=payload["scopes"],
                client_ref=payload["client_ref"],
                expires_at=None,
                grant_id=grant_id,
            )
            self._policy.on_grant_created(session, grant, payload["limits"])
            self._clients.mark_used(session, payload["client_ref"])
            tokens = self._tokens.issue_tokens(session, grant)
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
            self._tokens.revoke_grant(session, grant_id, reason="authorization_code_replayed")
        return OAuthError("invalid_grant", "The authorization code was already used")

    def _refresh(self, form: dict[str, Any]) -> dict[str, Any] | OAuthError:
        refresh_token = form.get("refresh_token") if isinstance(form.get("refresh_token"), str) else ""
        # Clients are public (no client authentication), so RFC 6749 §6 binds the refresh token to
        # the client it was issued to: the client must name itself, as it does when redeeming a code.
        client_id = form.get("client_id")
        if not isinstance(client_id, str) or not client_id:
            raise OAuthError("invalid_request", "refresh_token and client_id are required")
        if not refresh_token.startswith(self._spec.refresh_token_prefix):
            return OAuthError("invalid_grant", "The refresh token is invalid")
        with self._sessions.begin() as session:
            row = session.scalar(
                sa.select(OAuthRefreshToken)
                .where(OAuthRefreshToken.token_hash == sha256_hex(refresh_token))
                .with_for_update()
            )
            grant = (
                session.scalar(
                    sa.select(OAuthGrant).where(OAuthGrant.id == row.grant_id, OAuthGrant.resource == self._spec.path)
                )
                if row
                else None
            )
            if row is None or grant is None or grant.revoked_at is not None:
                return OAuthError("invalid_grant", "The refresh token is invalid")
            client = session.get(OAuthClient, grant.client_ref) if grant.client_ref else None
            if client is None or client_id != client.client_id:
                return OAuthError("invalid_grant", "The refresh token belongs to another client")
            if row.rotated_at is not None:
                # Refresh tokens rotate: a second use means a copy leaked. End the whole connection.
                self._tokens.revoke_grant(session, grant.id, reason="refresh_token_reused")
                return OAuthError("invalid_grant", "The refresh token was already used")
            if aware(row.expires_at) <= self._now() or not member_active(session, grant):
                return OAuthError("invalid_grant", "The refresh token is no longer valid")
            row.rotated_at = self._now()
            return self._tokens.issue_tokens(session, grant)

    def revoke_token(self, form: dict[str, Any]) -> None:
        """RFC 7009: revoking any token of a connection ends the connection; unknown tokens are fine."""
        token = form.get("token") if isinstance(form.get("token"), str) else ""
        if not token:
            raise OAuthError("invalid_request", "token is required")
        token_hash = sha256_hex(token)
        with self._sessions.begin() as session:
            grants = sa.select(OAuthGrant.id).where(OAuthGrant.resource == self._spec.path)
            grant_id = session.scalar(
                grants.join(OAuthAccessToken, OAuthAccessToken.grant_id == OAuthGrant.id).where(
                    OAuthAccessToken.token_hash == token_hash
                )
            ) or session.scalar(
                grants.join(OAuthRefreshToken, OAuthRefreshToken.grant_id == OAuthGrant.id).where(
                    OAuthRefreshToken.token_hash == token_hash
                )
            )
            if grant_id:
                self._tokens.revoke_grant(session, grant_id, reason="client_revocation")


def _check_redemption(form: dict[str, Any], payload: dict[str, Any], client_id: str) -> OAuthError | None:
    """Why this token request may not redeem the code it presented, if it may not."""
    if payload["client_id"] != client_id:
        return OAuthError("invalid_grant", "The authorization code is invalid")
    if form.get("redirect_uri") not in (None, payload["redirect_uri"]):
        return OAuthError("invalid_grant", "redirect_uri does not match the authorization")
    resource = form.get("resource")
    if isinstance(resource, str) and resource and not same_resource(resource, payload["resource"]):
        return OAuthError("invalid_target", "resource does not match the authorization")
    if not verify_pkce(form.get("code_verifier"), payload["code_challenge"]):
        return OAuthError("invalid_grant", "PKCE verification failed")
    return None


def _with_query(url: str, params: dict[str, str]) -> str:
    parts = urlsplit(url)
    query = [*parse_qsl(parts.query, keep_blank_values=True), *params.items()]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))
