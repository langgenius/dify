"""The deployment's OAuth 2.1 authorization server: discovery, consent, codes, the token endpoint.

PKCE S256 only, public clients, resource-bound tokens. One server issues the tokens of every
registered resource: the ``resource`` parameter, else the requested scopes, picks it at consent, and
from then on the code and the grant say which resource they are for. The consent page lives in the
Console; the token and revocation endpoints are called by the agent itself.
"""

from __future__ import annotations

import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from constants.oauth_bearer import REFRESH_TOKEN_PREFIX, TokenType
from libs.hashing import sha256_hex
from libs.uuid_utils import uuidv7
from machinery.context import RequestContext
from services.authorization_server.clients import ClientRegistry
from services.authorization_server.contracts import (
    MAX_SIGN_INS_PER_SERVER,
    AuthorizationRequest,
    AuthorizationServerSettings,
    AuthorizationUrls,
    Clock,
    ConsentAnswer,
    ConsentClient,
    ConsentPage,
    ConsentSection,
    ConsentWorkspace,
    GrantKind,
    OAuthTokens,
    Reach,
    RegisteredClient,
    ResourceMetadata,
    ResourceSpec,
    RevocationReason,
    ServerMetadata,
)
from services.authorization_server.errors import (
    CONNECTIONS_UNAVAILABLE,
    InvalidAuthorizationRequestError,
    OAuthError,
    OAuthErrorCode,
    ResourceUnavailableError,
    SignInLimitReachedError,
    WorkspaceChangedError,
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
    ClientRecord,
    GrantRepository,
    NewGrant,
    OAuthConnection,
    RefreshRotation,
    StoredSecret,
    TokenRefusal,
    WorkspaceNames,
)
from services.authorization_server.registry import ProtectedResource, ResourceRegistry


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

    def resource_metadata(self, path: str, urls: AuthorizationUrls) -> ResourceMetadata | None:
        """The RFC 9728 document of the resource at ``path``, if this deployment offers one there.

        ``path`` is the resource's path or an alias; the document's ``resource`` is the URL of ``path``.
        """
        entry = self._resources.by_path(path)
        if entry is None or not entry.policy.enabled():
            return None
        spec = entry.spec
        return ResourceMetadata(
            resource=urls.resource_url(path), issuer=urls.issuer, name=spec.name, scopes=spec.scopes
        )

    def root_resource_metadata(self, urls: AuthorizationUrls) -> ResourceMetadata | None:
        """The RFC 9728 document clients saved at the root, if the registry serves one there and it is on."""
        root_path = self._resources.root_path
        if root_path is None:
            return None
        return self.resource_metadata(root_path, urls)

    def server_metadata(self, urls: AuthorizationUrls) -> ServerMetadata | None:
        """The RFC 8414 document, unless this deployment offers no resource at all."""
        enabled = self._resources.enabled()
        if not enabled:
            return None
        return ServerMetadata(
            urls=urls,
            registration_enabled=self._settings.client_registration_enabled,
            scopes=tuple(dict.fromkeys(scope for entry in enabled for scope in entry.spec.scopes)),
        )

    def require_enabled(self) -> None:
        if not self._resources.enabled():
            raise ResourceUnavailableError()

    def register_client(self, body: Mapping[str, object], *, ip_address: str | None) -> RegisteredClient:
        """Dynamic client registration (RFC 7591); a client may then ask for any resource."""
        self.require_enabled()
        return self._clients.register(body, ip_address=ip_address)

    # -- Consent page ---------------------------------------------------------------------------

    def describe(
        self, context: RequestContext, request: AuthorizationRequest, *, urls: AuthorizationUrls
    ) -> ConsentPage:
        """What the consent page shows for a valid request: the resource's own fields, client, scopes, workspace."""
        valid = self._validate(request, urls)
        tenant_id = context.active_workspace_id
        return ConsentPage(
            resource=valid.entry.spec,
            client=ConsentClient(
                kind=valid.client.kind, name=valid.client.name, redirect_host=urlsplit(valid.redirect_uri).netloc
            ),
            scopes=tuple(valid.scopes),
            workspace=ConsentWorkspace(
                id=tenant_id, name=self._workspaces.names_by_ids([tenant_id]).get(tenant_id) or ""
            ),
            sections=valid.entry.policy.describe_consent(account_id=context.account_id, tenant_id=tenant_id),
        )

    def decide(
        self, context: RequestContext, request: AuthorizationRequest, answer: ConsentAnswer, *, urls: AuthorizationUrls
    ) -> str:
        """Where the browser goes after the member's answer: the redirect URI with a code, or `access_denied`."""
        valid = self._validate(request, urls)
        entry = valid.entry
        redirect = _with_query(
            valid.redirect_uri, {"iss": urls.issuer, **({"state": valid.state} if valid.state else {})}
        )
        if not answer.approve:
            return _with_query(redirect, {"error": "access_denied"})
        account_id = context.account_id
        tenant_id = context.active_workspace_id
        if answer.workspace_id != tenant_id:
            raise WorkspaceChangedError()
        reach = _chosen_reach(answer.reach, entry.spec)
        grant_tenant_id = reach.grant_tenant_id(tenant_id)
        kept = self._grants.count_other_sign_ins(
            spec=entry.spec,
            account_id=account_id,
            tenant_id=grant_tenant_id,
            client_ref=valid.client.id,
            now=self._now(),
        )
        if kept >= MAX_SIGN_INS_PER_SERVER:
            raise SignInLimitReachedError(MAX_SIGN_INS_PER_SERVER)
        scopes = _chosen_scopes(answer.scopes, entry.spec)
        limits = _consent_limits(entry, answer.sections, account_id=account_id, tenant_id=tenant_id)
        code = secrets.token_urlsafe(32)
        payload = {
            "client_ref": valid.client.id,
            "client_id": valid.client.client_id,
            "client_name": valid.client.name,
            "account_id": account_id,
            "tenant_id": grant_tenant_id,
            "scopes": scopes,
            "limits": limits,
            "redirect_uri": valid.redirect_uri,
            "code_challenge": valid.code_challenge,
            "resource_path": entry.spec.path,
        }
        self._codes.save(sha256_hex(code), payload)
        return _with_query(redirect, {"code": code})

    def _validate(self, request: AuthorizationRequest, urls: AuthorizationUrls) -> _ValidRequest:
        self.require_enabled()
        if request.response_type != "code":
            raise InvalidAuthorizationRequestError(
                OAuthErrorCode.UNSUPPORTED_RESPONSE_TYPE, "response_type must be code"
            )
        client = self._clients.resolve(request.client_id)
        redirect_uri = request.redirect_uri
        if redirect_uri is None or not redirect_uri_matches(list(client.redirect_uris), redirect_uri):
            raise InvalidAuthorizationRequestError(
                OAuthErrorCode.INVALID_REDIRECT_URI, "redirect_uri is not registered for this client"
            )
        code_challenge = request.code_challenge
        if request.code_challenge_method != "S256" or code_challenge is None or not is_pkce_challenge(code_challenge):
            raise InvalidAuthorizationRequestError(
                OAuthErrorCode.INVALID_REQUEST, "PKCE with code_challenge_method=S256 is required"
            )
        entry = self._resources.requested(resource=request.resource, scope=request.scope, urls=urls)
        if not entry.policy.enabled():
            raise ResourceUnavailableError()
        state = request.state or None
        if state and len(state) > 1024:
            raise InvalidAuthorizationRequestError(OAuthErrorCode.INVALID_REQUEST, "state is too long")
        return _ValidRequest(
            entry=entry,
            client=client,
            redirect_uri=redirect_uri,
            code_challenge=code_challenge,
            state=state,
            scopes=parse_requested_scopes(request.scope, entry.spec.scopes, entry.spec.default_scope),
        )

    # -- Token endpoint -------------------------------------------------------------------------

    def exchange_token(self, form: dict[str, Any], urls: AuthorizationUrls) -> OAuthTokens:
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

    def _exchange_code(self, form: dict[str, Any], urls: AuthorizationUrls) -> OAuthTokens:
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
                    # A sign-in lasts while its refresh token does; each refresh extends both.
                    expires_at=tokens.refresh.expires_at,
                ),
                access=tokens.access,
                refresh=tokens.refresh,
                used_at=now,
                sign_in_limit=MAX_SIGN_INS_PER_SERVER,
            )
        )
        if isinstance(previous, TokenRefusal):
            # Consent let it through, but sign-ins approved at the same time filled the account first.
            self._codes.release(code_ref)
            raise previous.oauth_error()
        entry.store_limits(self._grants, grant_id=grant_id, tenant_id=payload["tenant_id"], limits=payload["limits"])
        self._grants.revoke(previous, resources=(entry.spec,), reason=RevocationReason.REPLACED)
        if self._codes.was_replayed(code_ref):
            # The code was presented again while this redemption was in flight, before there was a
            # committed connection for that caller to revoke. End it here instead.
            raise self._revoke_replayed(grant_id)
        return tokens.issued(scope)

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

    def _refresh(self, form: dict[str, Any], urls: AuthorizationUrls) -> OAuthTokens:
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
            raise TokenRefusal.INVALID.oauth_error()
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
        if isinstance(outcome, TokenRefusal):
            raise outcome.oauth_error()
        return tokens.issued(outcome)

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
class _ValidRequest:
    """An authorization request that passed validation, with the resource and client it names."""

    entry: ProtectedResource
    client: ClientRecord
    redirect_uri: str
    code_challenge: str
    # None when the request carried no state, or an empty one.
    state: str | None
    scopes: list[str]


@dataclass(frozen=True, slots=True)
class _TokenPair:
    """A fresh access and refresh token, and what storage keeps of each."""

    access_token: str
    refresh_token: str
    access: StoredSecret
    refresh: StoredSecret

    def issued(self, scope: str) -> OAuthTokens:
        return OAuthTokens(
            access_token=self.access_token,
            refresh_token=self.refresh_token,
            expires_in=ACCESS_TOKEN_TTL_SECONDS,
            scope=scope,
        )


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


def _offered[Option: StrEnum](raw: str, options: tuple[Option, ...], *, field: str) -> Option:
    """The option of the consent form that ``raw`` names; anything else is refused, never widened."""
    chosen = next((option for option in options if option == raw), None)
    if chosen is None:
        raise InvalidAuthorizationRequestError(
            OAuthErrorCode.INVALID_REQUEST, f"{field} is not one this resource offers"
        )
    return chosen


def _chosen_reach(raw: Reach | None, spec: ResourceSpec) -> Reach:
    """The reach the member picked; none picked means this workspace."""
    return _offered(Reach.WORKSPACE if raw is None else raw, spec.consent.reaches, field="reach")


def _chosen_scopes(raw: tuple[str, ...] | None, spec: ResourceSpec) -> list[str]:
    """The scopes the member picked, in the resource's order; none picked means the least access."""
    if raw is None:
        return [spec.default_scope]
    if not raw:
        raise InvalidAuthorizationRequestError(OAuthErrorCode.INVALID_SCOPE, "Choose at least one scope")
    if any(scope not in spec.scopes for scope in raw):
        raise InvalidAuthorizationRequestError(OAuthErrorCode.INVALID_SCOPE, "scopes must be scopes of this resource")
    return [scope for scope in spec.scopes if scope in raw]


def _consent_limits(
    entry: ProtectedResource, raw: Mapping[ConsentSection, object], *, account_id: str, tenant_id: str
) -> dict[ConsentSection, object]:
    """What the resource's policy made of the answer to each section of its consent form."""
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
