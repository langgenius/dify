"""The deployment's OAuth 2.1 authorization server: discovery, consent, codes, the token endpoint.

PKCE S256 only, public clients, resource-bound tokens. One server issues the tokens of every
registered resource: the ``resource`` parameter, else the requested scopes, picks it at consent, and
from then on the code and the grant say which resource they are for. The consent page lives in the
Console; the token and revocation endpoints are called by the agent itself.
"""

from __future__ import annotations

import secrets
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from constants.oauth_bearer import REFRESH_TOKEN_PREFIX, TokenType
from libs.hashing import sha256_hex
from libs.uuid_utils import uuidv7
from services.authorization_server.clients import ClientRegistry
from services.authorization_server.contracts import (
    AuthorizationServerSettings,
    AuthorizationUrls,
    Clock,
    ConsentSection,
    GrantKind,
    Reach,
    ResourceSpec,
    RevocationReason,
)
from services.authorization_server.errors import (
    CONNECTIONS_UNAVAILABLE,
    InvalidAuthorizationRequestError,
    OAuthError,
    OAuthErrorCode,
    ResourceUnavailableError,
)
from services.authorization_server.oauth import (
    ACCESS_TOKEN_TTL_SECONDS,
    is_pkce_challenge,
    parse_requested_scopes,
    redirect_uri_matches,
    verify_pkce,
)
from services.authorization_server.ports import (
    AuthorizationCodeStore,
    GrantRepository,
    NewGrant,
    OAuthConnection,
    RefreshRefusal,
    RefreshRotation,
    StoredSecret,
    WorkspaceNames,
)
from services.authorization_server.registry import ProtectedResource, ResourceRegistry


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
        grants: GrantRepository,
        codes: AuthorizationCodeStore,
        clients: ClientRegistry,
        workspaces: WorkspaceNames,
        clock: Clock,
    ) -> None:
        self._settings = settings
        self._resources = resources
        self._grants = grants
        self._codes = codes
        self._clients = clients
        self._workspaces = workspaces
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
        """Raise ``ResourceUnavailableError`` when this deployment offers no resource at all."""
        if not self._resources.enabled():
            raise ResourceUnavailableError()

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
        tenant_name = self._workspaces.names_by_ids([tenant_id]).get(tenant_id) or ""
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
            "resource_path": entry.spec.path,
        }
        self._codes.save(sha256_hex(code), payload)
        return {"redirect_to": _with_query(redirect, {"code": code})}

    def _parse_request(self, params: dict[str, Any], urls: AuthorizationUrls) -> dict[str, Any]:
        self.require_enabled()
        if params.get("response_type") != "code":
            raise InvalidAuthorizationRequestError(
                OAuthErrorCode.UNSUPPORTED_RESPONSE_TYPE, "response_type must be code"
            )
        client = self._clients.resolve(params.get("client_id"))
        redirect_uri = params.get("redirect_uri")
        if not isinstance(redirect_uri, str) or not redirect_uri_matches(list(client.redirect_uris), redirect_uri):
            raise InvalidAuthorizationRequestError(
                OAuthErrorCode.INVALID_REDIRECT_URI, "redirect_uri is not registered for this client"
            )
        if params.get("code_challenge_method") != "S256" or not is_pkce_challenge(params.get("code_challenge")):
            raise InvalidAuthorizationRequestError(
                OAuthErrorCode.INVALID_REQUEST, "PKCE with code_challenge_method=S256 is required"
            )
        scope = params.get("scope")
        entry = self._resources.requested(resource=params.get("resource"), scope=scope, urls=urls)
        if not entry.policy.enabled():
            raise ResourceUnavailableError()
        state = params.get("state") if isinstance(params.get("state"), str) and params.get("state") else None
        if state and len(state) > 1024:
            raise InvalidAuthorizationRequestError(OAuthErrorCode.INVALID_REQUEST, "state is too long")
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
            return self._exchange_code(form, urls)
        if grant_type == "refresh_token":
            return self._refresh(form, urls)
        raise OAuthError(
            OAuthErrorCode.UNSUPPORTED_GRANT_TYPE, "grant_type must be authorization_code or refresh_token"
        )

    def _exchange_code(self, form: dict[str, Any], urls: AuthorizationUrls) -> dict[str, Any]:
        code = form.get("code") if isinstance(form.get("code"), str) else ""
        client_id = form.get("client_id")
        if not code or not isinstance(client_id, str):
            raise OAuthError(OAuthErrorCode.INVALID_REQUEST, "code and client_id are required")
        code_ref = sha256_hex(code)
        payload = self._codes.load(code_ref)
        if payload is None:
            raise self._refuse_spent_code(code_ref)
        entry = self._resources.by_path(payload["resource_path"])
        if entry is None or not entry.policy.enabled():
            raise _unavailable()
        # Single use. The id of the connection this redemption will create is reserved under the
        # "used" marker atomically, and before the code itself goes away: any other presentation
        # of the code, however it interleaves with this one, finds the marker and so the grant.
        grant_id = str(uuidv7())
        if not self._codes.reserve(code_ref, grant_id):
            raise self._refuse_spent_code(code_ref)
        self._codes.discard(code_ref)
        rejection = _check_redemption(form, payload, client_id=client_id, entry=entry, urls=urls)
        if rejection is not None:
            # The code is burnt but nothing was issued for it: it is simply invalid from now on.
            self._codes.release(code_ref)
            raise rejection
        now = self._now()
        tokens = self._mint(now)
        scope = " ".join(payload["scopes"]) or entry.spec.default_scope
        # Three transactions, in this order: the new grant with its tokens, then the resource's
        # limits in their own (a failure there ends only the new grant), then the end of the
        # connections it replaces. Connecting the same client again with the same reach (one
        # workspace, or all of them) replaces the earlier connection once the new one has its limits.
        previous = self._grants.connect(
            OAuthConnection(
                spec=entry.spec,
                grant=NewGrant(
                    grant_id=grant_id,
                    account_id=payload["account_id"],
                    tenant_id=payload["tenant_id"],
                    kind=GrantKind.OAUTH,
                    name=payload["client_name"],
                    scope=scope,
                    client_ref=payload["client_ref"],
                    expires_at=None,
                ),
                access=tokens.access,
                refresh=tokens.refresh,
                used_at=now,
            )
        )
        entry.store_limits(self._grants, grant_id=grant_id, tenant_id=payload["tenant_id"], limits=payload["limits"])
        self._grants.revoke(previous, resources=(entry.spec,), reason=RevocationReason.REPLACED)
        if self._codes.was_replayed(code_ref):
            # The code was presented again while this redemption was in flight, before there was a
            # committed connection for that caller to revoke. End it here instead.
            raise self._revoke_replayed(grant_id)
        return tokens.response(scope)

    def _refuse_spent_code(self, code_ref: str) -> OAuthError:
        """Answer for a code that is gone; if it was redeemed, also end what that redemption issued."""
        used = self._codes.redeemed_grant(code_ref)
        if used is None:
            return OAuthError(OAuthErrorCode.INVALID_GRANT, "The authorization code is invalid or expired")
        # Tell a redemption that has not committed yet (its grant cannot be revoked here) to undo itself.
        self._codes.mark_replayed(code_ref)
        return self._revoke_replayed(used)

    def _revoke_replayed(self, grant_id: str) -> OAuthError:
        # A replayed code may be stolen: end what the first exchange issued (RFC 6749 §4.1.2).
        # A redemption that has not committed has no row yet; it finds the replay marker and ends itself.
        self._grants.revoke(
            (grant_id,), resources=self._resources.specs(), reason=RevocationReason.AUTHORIZATION_CODE_REPLAYED
        )
        return OAuthError(OAuthErrorCode.INVALID_GRANT, "The authorization code was already used")

    def _refresh(self, form: dict[str, Any], urls: AuthorizationUrls) -> dict[str, Any]:
        refresh_token = form.get("refresh_token") if isinstance(form.get("refresh_token"), str) else ""
        # Clients are public (no client authentication), so RFC 6749 §6 binds the refresh token to
        # the client it was issued to: the client must name itself, as it does when redeeming a code.
        client_id = form.get("client_id")
        if not isinstance(client_id, str) or not client_id:
            raise OAuthError(OAuthErrorCode.INVALID_REQUEST, "refresh_token and client_id are required")
        token_hash = sha256_hex(refresh_token)
        # A grant's resource never changes, so which server it is for is read before the row lock.
        path = self._grants.refresh_token_resource(token_hash)
        entry = self._resources.by_path(path) if path else None
        if entry is None:
            raise RefreshRefusal.INVALID.oauth_error()
        if not entry.policy.enabled():
            raise _unavailable()
        now = self._now()
        tokens = self._mint(now)
        outcome = self._grants.rotate_refresh(
            RefreshRotation(
                spec=entry.spec,
                token_hash=token_hash,
                client_id=client_id,
                names_resource=_names_resource(form, entry, urls),
                access=tokens.access,
                refresh=tokens.refresh,
                now=now,
            )
        )
        if isinstance(outcome, RefreshRefusal):
            raise outcome.oauth_error()
        return tokens.response(outcome.scope)

    def revoke_token(self, form: dict[str, Any]) -> None:
        """RFC 7009: revoking any token of a connection ends the connection; unknown tokens are fine."""
        token = form.get("token") if isinstance(form.get("token"), str) else ""
        if not token:
            raise OAuthError(OAuthErrorCode.INVALID_REQUEST, "token is required")
        self._grants.revoke_by_token(
            sha256_hex(token), resources=self._resources.specs(), reason=RevocationReason.CLIENT_REVOCATION
        )

    def _mint(self, now: datetime) -> _TokenPair:
        access_token = f"{TokenType.OAUTH_ACCOUNT.prefix}{secrets.token_urlsafe(32)}"
        refresh_token = f"{REFRESH_TOKEN_PREFIX}{secrets.token_urlsafe(32)}"
        return _TokenPair(
            access_token=access_token,
            refresh_token=refresh_token,
            access=StoredSecret(
                token_hash=sha256_hex(access_token), expires_at=now + timedelta(seconds=ACCESS_TOKEN_TTL_SECONDS)
            ),
            refresh=StoredSecret(
                token_hash=sha256_hex(refresh_token), expires_at=now + self._settings.refresh_token_ttl
            ),
        )


@dataclass(frozen=True, slots=True)
class _TokenPair:
    """A fresh access and refresh token, and what storage keeps of each."""

    access_token: str
    refresh_token: str
    access: StoredSecret
    refresh: StoredSecret

    def response(self, scope: str) -> dict[str, Any]:
        """The RFC 6749 token response."""
        return {
            "access_token": self.access_token,
            "token_type": "Bearer",
            "expires_in": ACCESS_TOKEN_TTL_SECONDS,
            "refresh_token": self.refresh_token,
            "scope": scope,
        }


def _unavailable() -> OAuthError:
    """The token endpoint's refusal while the deployment does not offer the resource."""
    return OAuthError(OAuthErrorCode.INVALID_REQUEST, CONNECTIONS_UNAVAILABLE)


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
        return OAuthError(OAuthErrorCode.INVALID_GRANT, "The authorization code is invalid")
    if form.get("redirect_uri") not in (None, payload["redirect_uri"]):
        return OAuthError(OAuthErrorCode.INVALID_GRANT, "redirect_uri does not match the authorization")
    if not _names_resource(form, entry, urls):
        return OAuthError(OAuthErrorCode.INVALID_TARGET, "resource does not match the authorization")
    if not verify_pkce(form.get("code_verifier"), payload["code_challenge"]):
        return OAuthError(OAuthErrorCode.INVALID_GRANT, "PKCE verification failed")
    return None


def _offered[Option: StrEnum](raw: object, options: tuple[Option, ...], *, field: str) -> Option:
    """The option of the consent form that ``raw`` names; anything else is refused, never widened."""
    chosen = next((option for option in options if option == raw), None)
    if chosen is None:
        raise InvalidAuthorizationRequestError(
            OAuthErrorCode.INVALID_REQUEST, f"{field} is not one this resource offers"
        )
    return chosen


def _chosen_reach(raw: object, spec: ResourceSpec) -> Reach:
    """The reach the member picked; none picked means this workspace."""
    return _offered(Reach.WORKSPACE if raw is None else raw, spec.consent.reaches, field="reach")


def _chosen_scopes(raw: object, spec: ResourceSpec) -> list[str]:
    """The scopes the member picked, in the resource's order; none picked means the least access."""
    if raw is None:
        return [spec.default_scope]
    if not isinstance(raw, list):
        raise InvalidAuthorizationRequestError(OAuthErrorCode.INVALID_SCOPE, "scopes must be a list")
    if not raw:
        raise InvalidAuthorizationRequestError(OAuthErrorCode.INVALID_SCOPE, "Choose at least one scope")
    if any(scope not in spec.scopes for scope in raw):
        raise InvalidAuthorizationRequestError(OAuthErrorCode.INVALID_SCOPE, "scopes must be scopes of this resource")
    return [scope for scope in spec.scopes if scope in raw]


def _consent_limits(
    entry: ProtectedResource, raw: object, *, account_id: str, tenant_id: str
) -> dict[ConsentSection, object]:
    """What the resource's policy made of the answer to each section of its consent form."""
    if raw is None:
        raw = {}
    if not isinstance(raw, Mapping):
        raise InvalidAuthorizationRequestError(
            OAuthErrorCode.INVALID_REQUEST, "sections must map each section to its answer"
        )
    declared = entry.spec.consent.sections
    answers = {_offered(key, declared, field="section"): answer for key, answer in raw.items()}
    if set(answers) != set(declared):
        raise InvalidAuthorizationRequestError(
            OAuthErrorCode.INVALID_REQUEST, "sections must answer every section of the consent form"
        )
    return {
        section: entry.policy.check_consent(account_id=account_id, tenant_id=tenant_id, section=section, answer=answer)
        for section, answer in answers.items()
    }


def _with_query(url: str, params: dict[str, str]) -> str:
    parts = urlsplit(url)
    query = [*parse_qsl(parts.query, keep_blank_values=True), *params.items()]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))
