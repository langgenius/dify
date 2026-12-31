import base64
import hashlib
import json
import os
import secrets
import urllib.parse
from typing import Protocol, overload
from urllib.parse import urljoin, urlparse

import httpx
from httpx import RequestError
from pydantic import ValidationError

from core.entities.mcp_provider import MCPProviderEntity, MCPSupportGrantType
from core.helper import ssrf_proxy
from core.mcp.entities import AuthAction, AuthActionType, AuthResult, OAuthCallbackState
from core.mcp.error import MCPRefreshTokenError
from core.mcp.types import (
    LATEST_PROTOCOL_VERSION,
    OAuthClientInformation,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthMetadata,
    OAuthTokens,
    ProtectedResourceMetadata,
)
from extensions.ext_redis import redis_client

OAUTH_STATE_EXPIRY_SECONDS = 5 * 60  # 5 minutes expiry
OAUTH_STATE_REDIS_KEY_PREFIX = "oauth_state:"


class _HttpGet(Protocol):
    """The HTTP GET boundary used by OAuth discovery; ssrf_proxy.get and httpx.Client.get satisfy it."""

    def __call__(self, url: str, *, headers: dict[str, str]) -> httpx.Response: ...


class _HttpPost(Protocol):
    """OAuth HTTP POST boundary for token exchange and dynamic client registration."""

    @overload
    def __call__(self, url: str, *, data: dict[str, str]) -> httpx.Response: ...

    @overload
    def __call__(self, url: str, *, data: dict[str, str], headers: dict[str, str]) -> httpx.Response: ...

    @overload
    def __call__(self, url: str, *, json: dict[str, str | list[str]], headers: dict[str, str]) -> httpx.Response: ...


class _RedisStateClient(Protocol):
    """The Redis commands the OAuth state helpers need; RedisClientWrapper satisfies it."""

    def setex(self, name: str, time: int, value: str) -> bool: ...

    def get(self, name: str) -> bytes | str | None: ...

    def delete(self, *names: str | bytes) -> int: ...


def generate_pkce_challenge() -> tuple[str, str]:
    """Generate PKCE challenge and verifier."""
    code_verifier = base64.urlsafe_b64encode(os.urandom(40)).decode("utf-8")
    code_verifier = code_verifier.replace("=", "").replace("+", "-").replace("/", "_")

    code_challenge_hash = hashlib.sha256(code_verifier.encode("utf-8")).digest()
    code_challenge = base64.urlsafe_b64encode(code_challenge_hash).decode("utf-8")
    code_challenge = code_challenge.replace("=", "").replace("+", "-").replace("/", "_")

    return code_verifier, code_challenge


def build_protected_resource_metadata_discovery_urls(
    www_auth_resource_metadata_url: str | None, server_url: str
) -> list[str]:
    """
    Build a list of URLs to try for Protected Resource Metadata discovery.

    Per RFC 9728 Section 5.1, supports fallback when discovery fails at one URL.
    Priority order:
    1. URL from WWW-Authenticate header (if provided)
    2. Well-known URI with path: https://example.com/.well-known/oauth-protected-resource/public/mcp
    3. Well-known URI at root: https://example.com/.well-known/oauth-protected-resource
    """
    urls = []

    parsed_server_url = urlparse(server_url)
    base_url = f"{parsed_server_url.scheme}://{parsed_server_url.netloc}"
    path = parsed_server_url.path.rstrip("/")

    # First priority: URL from WWW-Authenticate header
    if www_auth_resource_metadata_url:
        parsed_metadata_url = urlparse(www_auth_resource_metadata_url)
        normalized_metadata_url = None
        if parsed_metadata_url.scheme and parsed_metadata_url.netloc:
            normalized_metadata_url = www_auth_resource_metadata_url
        elif not parsed_metadata_url.scheme and parsed_metadata_url.netloc:
            normalized_metadata_url = f"{parsed_server_url.scheme}:{www_auth_resource_metadata_url}"
        elif (
            not parsed_metadata_url.scheme
            and not parsed_metadata_url.netloc
            and parsed_metadata_url.path.startswith("/")
        ):
            first_segment = parsed_metadata_url.path.lstrip("/").split("/", 1)[0]
            if first_segment == ".well-known" or "." not in first_segment:
                normalized_metadata_url = urljoin(base_url, parsed_metadata_url.path)

        if normalized_metadata_url:
            urls.append(normalized_metadata_url)

    # Fallback: construct from server URL
    # Priority 2: With path insertion (e.g., /.well-known/oauth-protected-resource/public/mcp)
    if path:
        path_url = f"{base_url}/.well-known/oauth-protected-resource{path}"
        if path_url not in urls:
            urls.append(path_url)

    # Priority 3: At root (e.g., /.well-known/oauth-protected-resource)
    root_url = f"{base_url}/.well-known/oauth-protected-resource"
    if root_url not in urls:
        urls.append(root_url)

    return urls


def build_oauth_authorization_server_metadata_discovery_urls(auth_server_url: str | None, server_url: str) -> list[str]:
    """
    Build a list of URLs to try for OAuth Authorization Server Metadata discovery.

    Supports both OAuth 2.0 (RFC 8414) and OpenID Connect discovery.

    Per RFC 8414 section 3.1 and section 5, try all possible endpoints:
    - OAuth 2.0 with path insertion: https://example.com/.well-known/oauth-authorization-server/tenant1
    - OpenID Connect with path insertion: https://example.com/.well-known/openid-configuration/tenant1
    - OpenID Connect path appending: https://example.com/tenant1/.well-known/openid-configuration
    - OAuth 2.0 at root: https://example.com/.well-known/oauth-authorization-server
    - OpenID Connect at root: https://example.com/.well-known/openid-configuration
    """
    urls = []
    base_url = auth_server_url or server_url

    parsed = urlparse(base_url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    path = parsed.path.rstrip("/")
    # OAuth 2.0 Authorization Server Metadata at root (MCP-03-26)
    urls.extend(
        [
            f"{base}/.well-known/oauth-authorization-server",
            # OpenID Connect Discovery at root
            f"{base}/.well-known/openid-configuration",
        ]
    )

    if path:
        # OpenID Connect Discovery with path insertion
        urls.extend(
            [
                f"{base}/.well-known/openid-configuration{path}",
                # OpenID Connect Discovery path appending
                f"{base}{path}/.well-known/openid-configuration",
                # OAuth 2.0 Authorization Server Metadata with path insertion
                f"{base}/.well-known/oauth-authorization-server{path}",
            ]
        )

    return urls


def discover_protected_resource_metadata(
    prm_url: str | None,
    server_url: str,
    protocol_version: str | None = None,
    *,
    http_get: _HttpGet | None = None,
) -> ProtectedResourceMetadata | None:
    """Discover OAuth 2.0 Protected Resource Metadata (RFC 9470)."""
    urls = build_protected_resource_metadata_discovery_urls(prm_url, server_url)
    headers = {"MCP-Protocol-Version": protocol_version or LATEST_PROTOCOL_VERSION, "User-Agent": "Dify"}
    get = ssrf_proxy.get if http_get is None else http_get

    for url in urls:
        try:
            response = get(url, headers=headers)
            if response.status_code == 200:
                return ProtectedResourceMetadata.model_validate(response.json())
            elif response.status_code == 404:
                continue  # Try next URL
        except (RequestError, ValidationError, json.JSONDecodeError):
            continue  # Try next URL

    return None


def discover_oauth_authorization_server_metadata(
    auth_server_url: str | None,
    server_url: str,
    protocol_version: str | None = None,
    *,
    http_get: _HttpGet | None = None,
) -> OAuthMetadata | None:
    """Discover OAuth 2.0 Authorization Server Metadata (RFC 8414)."""
    urls = build_oauth_authorization_server_metadata_discovery_urls(auth_server_url, server_url)
    headers = {"MCP-Protocol-Version": protocol_version or LATEST_PROTOCOL_VERSION, "User-Agent": "Dify"}
    get = ssrf_proxy.get if http_get is None else http_get

    for url in urls:
        try:
            response = get(url, headers=headers)
            if response.status_code == 200:
                return OAuthMetadata.model_validate(response.json())
            elif response.status_code == 404:
                continue  # Try next URL
        except (RequestError, ValidationError, json.JSONDecodeError):
            continue  # Try next URL

    return None


def get_effective_scope(
    scope_from_www_auth: str | None,
    prm: ProtectedResourceMetadata | None,
    asm: OAuthMetadata | None,
    client_scope: str | None,
) -> str | None:
    """
    Determine effective scope using priority-based selection strategy.

    Priority order:
    1. WWW-Authenticate header scope (server explicit requirement)
    2. Protected Resource Metadata scopes
    3. OAuth Authorization Server Metadata scopes
    4. Client configured scope
    """
    if scope_from_www_auth:
        return scope_from_www_auth

    if prm and prm.scopes_supported:
        return " ".join(prm.scopes_supported)

    if asm and asm.scopes_supported:
        return " ".join(asm.scopes_supported)

    return client_scope


def _create_secure_redis_state(
    state_data: OAuthCallbackState,
    redis: _RedisStateClient | None = None,
) -> str:
    """Create a secure state parameter by storing state data in Redis and returning a random state key.

    Precondition: `state_data` is a validated callback state and `redis` is a state
    store implementing `_RedisStateClient`; `None` selects the application Redis client.
    Postcondition: the returned random key maps to the serialized state with the OAuth
    state expiry in the selected store, and no other key is touched.
    """
    state_client = redis if redis is not None else redis_client
    # Generate a secure random state key
    state_key = secrets.token_urlsafe(32)

    # Store the state data in Redis with expiration
    redis_key = f"{OAUTH_STATE_REDIS_KEY_PREFIX}{state_key}"
    state_client.setex(redis_key, OAUTH_STATE_EXPIRY_SECONDS, state_data.model_dump_json())

    return state_key


def _retrieve_redis_state(
    state_key: str,
    redis: _RedisStateClient | None = None,
) -> OAuthCallbackState:
    """Retrieve and decode OAuth state data from Redis using the state key, then delete it.

    Precondition: `state_key` is the key portion issued by `_create_secure_redis_state`
    and `redis` is a state store implementing `_RedisStateClient`; `None` selects
    the application Redis client.
    Postcondition: on success the decoded state is returned and the key no longer exists
    in the store. When the key is absent or the payload fails validation, ValueError is
    raised; a present key is deleted before the payload is validated.
    """
    state_client = redis if redis is not None else redis_client
    redis_key = f"{OAUTH_STATE_REDIS_KEY_PREFIX}{state_key}"

    # Get state data from Redis
    state_data = state_client.get(redis_key)

    if not state_data:
        raise ValueError("State parameter has expired or does not exist")

    # Delete the state data from Redis immediately after retrieval to prevent reuse
    state_client.delete(redis_key)

    try:
        # Parse and validate the state data
        oauth_state = OAuthCallbackState.model_validate_json(state_data)

        return oauth_state
    except ValidationError as e:
        raise ValueError(f"Invalid state parameter: {str(e)}") from e


def handle_callback(
    state_key: str,
    authorization_code: str,
    *,
    redis_state: _RedisStateClient | None = None,
    http_post: _HttpPost | None = None,
) -> tuple[OAuthCallbackState, OAuthTokens]:
    """Consume OAuth state and exchange its authorization code.

    Args:
        state_key: Key for an unexpired OAuth state record.
        authorization_code: Authorization code returned by the provider.
        redis_state: Optional state store; omitted selects the application Redis client.
        http_post: Optional token-request dependency; omitted selects the SSRF-safe proxy.

    Preconditions: state_key identifies a valid state record in the selected Redis store.
    Postconditions: the state is consumed before the token request, and the validated state
    and tokens are returned without persisting the tokens.
    Failure behavior: missing or invalid state and unsuccessful token responses raise
    ValueError; transport failures propagate to the caller.
    """
    full_state_data = _retrieve_redis_state(state_key, redis=redis_state)

    tokens = exchange_authorization(
        full_state_data.server_url,
        full_state_data.metadata,
        full_state_data.client_information,
        authorization_code,
        full_state_data.code_verifier,
        full_state_data.redirect_uri,
        http_post=http_post,
    )

    return full_state_data, tokens


def check_support_resource_discovery(
    server_url: str,
    *,
    http_get: _HttpGet | None = None,
) -> tuple[bool, str]:
    """Check if the server supports OAuth 2.0 Resource Discovery.

    Args:
        server_url: URL of the MCP server to probe.
        http_get: Optional HTTP GET callable; defaults to ``core.helper.ssrf_proxy.get``
            so production requests keep using the SSRF-safe client.
    """
    b_scheme, b_netloc, _, _, b_query, b_fragment = urlparse(server_url, "", True)
    url_for_resource_discovery = f"{b_scheme}://{b_netloc}/.well-known/oauth-protected-resource"
    if b_query:
        url_for_resource_discovery += f"?{b_query}"
    if b_fragment:
        url_for_resource_discovery += f"#{b_fragment}"
    try:
        headers = {"MCP-Protocol-Version": LATEST_PROTOCOL_VERSION, "User-Agent": "Dify"}
        get = ssrf_proxy.get if http_get is None else http_get
        response = get(url_for_resource_discovery, headers=headers)
        if 200 <= response.status_code < 300:
            body = response.json()
            # Support both singular and plural forms
            if body.get("authorization_servers"):
                return True, body["authorization_servers"][0]
            elif body.get("authorization_server_url"):
                return True, body["authorization_server_url"][0]
            else:
                return False, ""
        return False, ""
    except (RequestError, json.JSONDecodeError, IndexError):
        # Not support resource discovery, fall back to well-known OAuth metadata
        return False, ""


def discover_oauth_metadata(
    server_url: str,
    resource_metadata_url: str | None = None,
    scope_hint: str | None = None,
    protocol_version: str | None = None,
    *,
    http_get: _HttpGet | None = None,
) -> tuple[OAuthMetadata | None, ProtectedResourceMetadata | None, str | None]:
    """
    Discover OAuth metadata using RFC 8414/9470 standards.

    Args:
        server_url: The MCP server URL
        resource_metadata_url: Protected Resource Metadata URL from WWW-Authenticate header
        scope_hint: Scope hint from WWW-Authenticate header
        protocol_version: MCP protocol version

    Returns:
        (oauth_metadata, protected_resource_metadata, scope_hint)
    """
    # Discover Protected Resource Metadata
    prm = discover_protected_resource_metadata(resource_metadata_url, server_url, protocol_version, http_get=http_get)

    # Get authorization server URL from PRM or use server URL
    auth_server_url = None
    if prm and prm.authorization_servers:
        auth_server_url = prm.authorization_servers[0]

    # Discover OAuth Authorization Server Metadata
    asm = discover_oauth_authorization_server_metadata(auth_server_url, server_url, protocol_version, http_get=http_get)

    return asm, prm, scope_hint


def _with_query_parameters(endpoint: str, params: dict[str, str]) -> str:
    """Append ``params`` to ``endpoint`` without breaking an existing query.

    A discovered ``authorization_endpoint`` may already carry query
    parameters (Casdoor, for instance, returns
    ``https://host/login/oauth/authorize?organization=acme``). Appending
    ``?<encoded>`` unconditionally would produce a second ``?``, and per
    RFC 3986 everything after it becomes part of the previous parameter's
    value, so ``response_type`` would silently disappear.

    Pairs already present on the endpoint are kept as-is, except for the
    keys this request is about to set: the values computed here win, and
    no key is ever sent twice.

    Args:
        endpoint: Authorization endpoint, optionally carrying a query
            string and/or a fragment.
        params: OAuth request parameters to add.

    Returns:
        The merged URL, with new parameters placed ahead of any fragment.
    """
    parts = urllib.parse.urlsplit(endpoint)
    query = [
        (key, value)
        for key, value in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
        if key not in params
    ]
    query.extend(params.items())
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query)))


def start_authorization(
    server_url: str,
    metadata: OAuthMetadata | None,
    client_information: OAuthClientInformation,
    redirect_url: str,
    provider_id: str,
    tenant_id: str,
    scope: str | None = None,
    redis_state: _RedisStateClient | None = None,
) -> tuple[str, str]:
    """Begins the authorization flow with secure Redis state storage.

    Precondition: `redis_state` is a state store implementing `_RedisStateClient`; `None` selects the
    application Redis client.
    Postcondition: the returned authorization URL carries the state key stored in `redis_state`.
    """
    response_type = "code"
    code_challenge_method = "S256"

    if metadata:
        authorization_url = metadata.authorization_endpoint
        if response_type not in metadata.response_types_supported:
            raise ValueError(f"Incompatible auth server: does not support response type {response_type}")
    else:
        authorization_url = urljoin(server_url, "/authorize")

    code_verifier, code_challenge = generate_pkce_challenge()

    # Prepare state data with all necessary information
    state_data = OAuthCallbackState(
        provider_id=provider_id,
        tenant_id=tenant_id,
        server_url=server_url,
        metadata=metadata,
        client_information=client_information,
        code_verifier=code_verifier,
        redirect_uri=redirect_url,
    )

    # Store state data in Redis and generate secure state key
    state_key = _create_secure_redis_state(state_data, redis=redis_state)

    params = {
        "response_type": response_type,
        "client_id": client_information.client_id,
        "code_challenge": code_challenge,
        "code_challenge_method": code_challenge_method,
        "redirect_uri": redirect_url,
        "state": state_key,
    }

    # Add scope if provided
    if scope:
        params["scope"] = scope

    authorization_url = _with_query_parameters(authorization_url, params)
    return authorization_url, code_verifier


def _parse_token_response(response: httpx.Response) -> OAuthTokens:
    """
    Parse OAuth token response supporting both JSON and form-urlencoded formats.

    Per RFC 6749 Section 5.1, the standard format is JSON.
    However, some legacy OAuth providers (e.g., early GitHub OAuth Apps) return
    application/x-www-form-urlencoded format for backwards compatibility.

    Args:
        response: The HTTP response from token endpoint

    Returns:
        Parsed OAuth tokens

    Raises:
        ValueError: If response cannot be parsed
    """
    content_type = response.headers.get("content-type", "").lower()

    if "application/json" in content_type:
        # Standard OAuth 2.0 JSON response (RFC 6749)
        return OAuthTokens.model_validate(response.json())
    elif "application/x-www-form-urlencoded" in content_type:
        # Legacy form-urlencoded response (non-standard but used by some providers)
        token_data = dict(urllib.parse.parse_qsl(response.text))
        return OAuthTokens.model_validate(token_data)
    else:
        # No content-type or unknown - try JSON first, fallback to form-urlencoded
        try:
            return OAuthTokens.model_validate(response.json())
        except (ValidationError, json.JSONDecodeError):
            token_data = dict(urllib.parse.parse_qsl(response.text))
            return OAuthTokens.model_validate(token_data)


def exchange_authorization(
    server_url: str,
    metadata: OAuthMetadata | None,
    client_information: OAuthClientInformation,
    authorization_code: str,
    code_verifier: str,
    redirect_uri: str,
    *,
    http_post: _HttpPost | None = None,
) -> OAuthTokens:
    """Exchange an authorization code for an access token.

    Sends one form-encoded token request and returns parsed tokens. Unsupported
    grants or unsuccessful responses raise ValueError. By default, requests use
    the SSRF-safe ssrf_proxy.post; callers may inject another HTTP dependency.
    """
    grant_type = MCPSupportGrantType.AUTHORIZATION_CODE.value

    if metadata:
        token_url = metadata.token_endpoint
        if metadata.grant_types_supported and grant_type not in metadata.grant_types_supported:
            raise ValueError(f"Incompatible auth server: does not support grant type {grant_type}")
    else:
        token_url = urljoin(server_url, "/token")

    params = {
        "grant_type": grant_type,
        "client_id": client_information.client_id,
        "code": authorization_code,
        "code_verifier": code_verifier,
        "redirect_uri": redirect_uri,
    }

    if client_information.client_secret:
        params["client_secret"] = client_information.client_secret

    post = ssrf_proxy.post if http_post is None else http_post
    response = post(token_url, data=params)
    if not response.is_success:
        raise ValueError(f"Token exchange failed: HTTP {response.status_code}")
    return _parse_token_response(response)


def refresh_authorization(
    server_url: str,
    metadata: OAuthMetadata | None,
    client_information: OAuthClientInformation,
    refresh_token: str,
    *,
    http_post: _HttpPost | None = None,
) -> OAuthTokens:
    """Exchange a refresh token for an updated access token.

    Preconditions: If metadata lists supported grants, it includes refresh_token.
    Postconditions: Successful responses are parsed as OAuthTokens; the default HTTP client
    remains the SSRF-safe proxy. Tests may inject a transport-backed client.
    Raises: ValueError for unsupported grants or unsuccessful responses, and
    MCPRefreshTokenError when the SSRF proxy exhausts retries.
    """
    grant_type = MCPSupportGrantType.REFRESH_TOKEN.value

    if metadata:
        token_url = metadata.token_endpoint
        if metadata.grant_types_supported and grant_type not in metadata.grant_types_supported:
            raise ValueError(f"Incompatible auth server: does not support grant type {grant_type}")
    else:
        token_url = urljoin(server_url, "/token")

    params = {
        "grant_type": grant_type,
        "client_id": client_information.client_id,
        "refresh_token": refresh_token,
    }

    if client_information.client_secret:
        params["client_secret"] = client_information.client_secret
    post = ssrf_proxy.post if http_post is None else http_post
    try:
        response = post(token_url, data=params)
    except ssrf_proxy.MaxRetriesExceededError as e:
        raise MCPRefreshTokenError(e) from e
    if not response.is_success:
        raise MCPRefreshTokenError(response.text)
    return _parse_token_response(response)


def client_credentials_flow(
    server_url: str,
    metadata: OAuthMetadata | None,
    client_information: OAuthClientInformation,
    scope: str | None = None,
    *,
    http_post: _HttpPost | None = None,
) -> OAuthTokens:
    """Execute Client Credentials Flow to get access token.

    Precondition: metadata, when supplied, advertises the client_credentials grant.
    Postcondition: a successful token response is parsed as OAuthTokens. http_post
    defaults to the SSRF-safe ssrf_proxy.post. Raises ValueError for unsupported
    grants or unsuccessful responses.
    """
    grant_type = MCPSupportGrantType.CLIENT_CREDENTIALS.value

    if metadata:
        token_url = metadata.token_endpoint
        if metadata.grant_types_supported and grant_type not in metadata.grant_types_supported:
            raise ValueError(f"Incompatible auth server: does not support grant type {grant_type}")
    else:
        token_url = urljoin(server_url, "/token")

    # Support both Basic Auth and body parameters for client authentication
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    data = {"grant_type": grant_type}

    if scope:
        data["scope"] = scope

    # If client_secret is provided, use Basic Auth (preferred method)
    if client_information.client_secret:
        credentials = f"{client_information.client_id}:{client_information.client_secret}"
        encoded_credentials = base64.b64encode(credentials.encode()).decode()
        headers["Authorization"] = f"Basic {encoded_credentials}"
    else:
        # Fall back to including credentials in the body
        data["client_id"] = client_information.client_id
        if client_information.client_secret:
            data["client_secret"] = client_information.client_secret

    post = ssrf_proxy.post if http_post is None else http_post
    response = post(token_url, headers=headers, data=data)
    if not response.is_success:
        raise ValueError(
            f"Client credentials token request failed: HTTP {response.status_code}, Response: {response.text}"
        )

    return _parse_token_response(response)


def register_client(
    server_url: str,
    metadata: OAuthMetadata | None,
    client_metadata: OAuthClientMetadata,
    *,
    http_post: _HttpPost | None = None,
) -> OAuthClientInformationFull:
    """Register OAuth client metadata with the authorization server.

    If metadata provides a registration endpoint, use it; otherwise resolve
    /register relative to server_url. Send client_metadata and return validated
    client information on success. Raise ValueError when no registration endpoint
    is available or the response is unsuccessful; propagate transport errors.
    Use the SSRF-safe ssrf_proxy.post by default, or the supplied http_post
    callable when provided. Existing callers may keep using the original three
    positional arguments.
    """
    if metadata:
        if not metadata.registration_endpoint:
            raise ValueError("Incompatible auth server: does not support dynamic client registration")
        registration_url = metadata.registration_endpoint
    else:
        registration_url = urljoin(server_url, "/register")

    post = ssrf_proxy.post if http_post is None else http_post
    response = post(
        registration_url,
        json=client_metadata.model_dump(exclude_none=True),
        headers={"Content-Type": "application/json"},
    )
    if not response.is_success:
        # Callers only translate RequestError/ValueError into a user-facing error,
        # so a raise_for_status() here would escape as an opaque 500.
        raise ValueError(f"Client registration failed: HTTP {response.status_code}, Response: {response.text}")
    return OAuthClientInformationFull.model_validate(response.json())


def auth(
    provider: MCPProviderEntity,
    authorization_code: str | None = None,
    state_param: str | None = None,
    resource_metadata_url: str | None = None,
    scope_hint: str | None = None,
    *,
    http_get: _HttpGet | None = None,
    http_post: _HttpPost | None = None,
    redis_state: _RedisStateClient | None = None,
) -> AuthResult:
    """
    Orchestrates the full auth flow with a server using secure Redis state storage.

    This function performs only network operations and returns actions that need
    to be performed by the caller (such as saving data to database).

    Args:
        provider: The MCP provider entity
        authorization_code: Optional authorization code from OAuth callback
        state_param: Optional state parameter from OAuth callback
        resource_metadata_url: Optional Protected Resource Metadata URL from WWW-Authenticate
        scope_hint: Optional scope hint from WWW-Authenticate header
        http_get: Optional HTTP GET dependency for metadata discovery; omitted
            selects the SSRF-safe proxy.
        http_post: Optional HTTP POST dependency for token and registration
            requests; omitted selects the SSRF-safe proxy.
        redis_state: Optional OAuth state store; omitted selects the application
            Redis client.

    Returns:
        AuthResult containing actions to be performed and response data
    """
    actions: list[AuthAction] = []
    server_url = provider.decrypt_server_url()

    # Discover OAuth metadata using RFC 8414/9470 standards
    server_metadata, prm, scope_from_www_auth = discover_oauth_metadata(
        server_url, resource_metadata_url, scope_hint, LATEST_PROTOCOL_VERSION, http_get=http_get
    )

    client_metadata = provider.client_metadata
    provider_id = provider.id
    tenant_id = provider.tenant_id
    client_information = provider.retrieve_client_information()
    redirect_url = provider.redirect_url
    credentials = provider.decrypt_credentials()

    # Determine grant type based on server metadata
    if not server_metadata:
        raise ValueError("Failed to discover OAuth metadata from server")

    supported_grant_types = server_metadata.grant_types_supported or []

    # Convert to lowercase for comparison
    supported_grant_types_lower = [gt.lower() for gt in supported_grant_types]

    # Determine which grant type to use
    effective_grant_type = None
    if MCPSupportGrantType.AUTHORIZATION_CODE.value in supported_grant_types_lower:
        effective_grant_type = MCPSupportGrantType.AUTHORIZATION_CODE.value
    else:
        effective_grant_type = MCPSupportGrantType.CLIENT_CREDENTIALS.value

    # Determine effective scope using priority-based strategy
    effective_scope = get_effective_scope(scope_from_www_auth, prm, server_metadata, credentials.get("scope"))

    if not client_information:
        if authorization_code is not None:
            raise ValueError("Existing OAuth client information is required when exchanging an authorization code")

        # For client credentials flow, we don't need to register client dynamically
        if effective_grant_type == MCPSupportGrantType.CLIENT_CREDENTIALS.value:
            # Client should provide client_id and client_secret directly
            raise ValueError("Client credentials flow requires client_id and client_secret to be provided")

        try:
            full_information = register_client(server_url, server_metadata, client_metadata, http_post=http_post)
        except RequestError as e:
            raise ValueError(f"Could not register OAuth client: {e}") from e

        # Return action to save client information
        actions.append(
            AuthAction(
                action_type=AuthActionType.SAVE_CLIENT_INFO,
                data={"client_information": full_information.model_dump()},
                provider_id=provider_id,
                tenant_id=tenant_id,
            )
        )

        client_information = full_information

    # Handle client credentials flow
    if effective_grant_type == MCPSupportGrantType.CLIENT_CREDENTIALS.value:
        # Direct token request without user interaction
        try:
            tokens = client_credentials_flow(
                server_url,
                server_metadata,
                client_information,
                effective_scope,
                http_post=http_post,
            )

            # Return action to save tokens and grant type
            token_data = tokens.model_dump()
            token_data["grant_type"] = MCPSupportGrantType.CLIENT_CREDENTIALS.value

            actions.append(
                AuthAction(
                    action_type=AuthActionType.SAVE_TOKENS,
                    data=token_data,
                    provider_id=provider_id,
                    tenant_id=tenant_id,
                )
            )

            return AuthResult(actions=actions, response={"result": "success"})
        except (RequestError, ValueError, KeyError) as e:
            # RequestError: HTTP request failed
            # ValueError: Invalid response data
            # KeyError: Missing required fields in response
            raise ValueError(f"Client credentials flow failed: {e}") from e

    # Exchange authorization code for tokens (Authorization Code flow)
    if authorization_code is not None:
        if not state_param:
            raise ValueError("State parameter is required when exchanging authorization code")

        try:
            # Retrieve state data from Redis using state key
            full_state_data = _retrieve_redis_state(state_param, redis=redis_state)

            code_verifier = full_state_data.code_verifier
            redirect_uri = full_state_data.redirect_uri

            if not code_verifier or not redirect_uri:
                raise ValueError("Missing code_verifier or redirect_uri in state data")

        except (json.JSONDecodeError, ValueError) as e:
            raise ValueError(f"Invalid state parameter: {e}") from e

        tokens = exchange_authorization(
            server_url,
            server_metadata,
            client_information,
            authorization_code,
            code_verifier,
            redirect_uri,
            http_post=http_post,
        )

        # Return action to save tokens
        actions.append(
            AuthAction(
                action_type=AuthActionType.SAVE_TOKENS,
                data=tokens.model_dump(),
                provider_id=provider_id,
                tenant_id=tenant_id,
            )
        )

        return AuthResult(actions=actions, response={"result": "success"})

    provider_tokens = provider.retrieve_tokens()

    # Handle token refresh or new authorization
    if provider_tokens and provider_tokens.refresh_token:
        try:
            new_tokens = refresh_authorization(
                server_url,
                server_metadata,
                client_information,
                provider_tokens.refresh_token,
                http_post=http_post,
            )

            # Return action to save new tokens
            actions.append(
                AuthAction(
                    action_type=AuthActionType.SAVE_TOKENS,
                    data=new_tokens.model_dump(),
                    provider_id=provider_id,
                    tenant_id=tenant_id,
                )
            )

            return AuthResult(actions=actions, response={"result": "success"})
        except (RequestError, ValueError, KeyError) as e:
            # RequestError: HTTP request failed
            # ValueError: Invalid response data
            # KeyError: Missing required fields in response
            raise ValueError(f"Could not refresh OAuth tokens: {e}") from e

    # Start new authorization flow (only for authorization code flow)
    authorization_url, code_verifier = start_authorization(
        server_url,
        server_metadata,
        client_information,
        redirect_url,
        provider_id,
        tenant_id,
        effective_scope,
        redis_state=redis_state,
    )

    # Return action to save code verifier
    actions.append(
        AuthAction(
            action_type=AuthActionType.SAVE_CODE_VERIFIER,
            data={"code_verifier": code_verifier},
            provider_id=provider_id,
            tenant_id=tenant_id,
        )
    )

    return AuthResult(actions=actions, response={"authorization_url": authorization_url})
