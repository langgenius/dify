"""SSRF-protected HTTP client for generic outbound requests.

Use this module when the URL represents a normal external HTTP interaction that
must go through network/proxy policy exactly as requested, such as HTTP Request
nodes, provider/API integrations, auth discovery, or custom tool calls.

Do not use this directly for "remote file" retrieval. File downloads, probes,
and metadata checks should use `core.file.remote_fetcher` instead so Dify-signed
file URLs can be resolved through DB + storage before falling back to this SSRF
client.
"""

import ipaddress
import logging
import re
import socket
import ssl
import time
import urllib.request
from collections.abc import Callable, Generator, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from http.client import HTTPResponse
from http.cookiejar import Cookie, CookieJar
from types import MappingProxyType
from typing import Any, Final, override

import httpcore
import httpx
from httpcore._sync.http_proxy import TunnelHTTPConnection
from pydantic import TypeAdapter, ValidationError

from configs import dify_config
from core.helper.http_client_pooling import get_pooled_http_client
from core.tools.errors import ToolSSRFError
from graphon.http.response import HttpResponse

logger = logging.getLogger(__name__)

SSRF_DEFAULT_MAX_RETRIES = dify_config.SSRF_DEFAULT_MAX_RETRIES

BACKOFF_FACTOR = 0.5
STATUS_FORCELIST = [429, 500, 502, 503, 504]

type Headers = dict[str, str]
type _IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
type _IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network
_HEADERS_ADAPTER: TypeAdapter[Headers] = TypeAdapter(Headers)

_SSL_VERIFIED_POOL_KEY = "ssrf:verified"
_SSL_UNVERIFIED_POOL_KEY = "ssrf:unverified"
_SSRF_CLIENT_LIMITS = httpx.Limits(
    max_connections=dify_config.SSRF_POOL_MAX_CONNECTIONS,
    max_keepalive_connections=dify_config.SSRF_POOL_MAX_KEEPALIVE_CONNECTIONS,
    keepalive_expiry=dify_config.SSRF_POOL_KEEPALIVE_EXPIRY,
)


class MaxRetriesExceededError(ValueError):
    """Raised when the maximum number of retries is exceeded.

    'status_code' is the status of the last response that was received, so a
    caller can report what the upstream actually answered. It stays None when
    every attempt failed before a response arrived.
    """

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class ResponseLimitError(ValueError):
    """Base error for responses that cannot be safely bounded."""

    pass


class ResponseTooLargeError(ResponseLimitError):
    """Raised when an identity response exceeds the configured byte limit."""

    pass


class UnsupportedResponseEncodingError(ResponseLimitError):
    """Raised when response encoding prevents safe decoded-size enforcement."""

    pass


request_error = httpx.RequestError
max_retries_exceeded_error = MaxRetriesExceededError

_send_cookie_jar: ContextVar[CookieJar | None] = ContextVar("ssrf_send_cookie_jar", default=None)


class _SendScopedCookieJar(CookieJar):
    """Client cookie jar that keeps response cookies only inside ``_send_cookie_scope``.

    The pooled SSRF clients are shared by every tenant in the process, and httpx stores each response's
    ``Set-Cookie`` in the client jar and replays it on later requests. While sending, httpx writes the client
    jar only through ``extract_cookies`` and reads it only by iterating it, so both go to the jar of the current
    scope: redirect hops inside one scope still carry cookies set by earlier hops, and nothing survives the
    scope. Outside a scope the jar is empty and stores nothing. Cookies passed explicitly on a request never
    enter this jar.
    """

    @override
    def extract_cookies(self, response: HTTPResponse, request: urllib.request.Request) -> None:
        scope_jar = _send_cookie_jar.get()
        if scope_jar is not None:
            scope_jar.extract_cookies(response, request)

    @override
    def __iter__(self) -> Iterator[Cookie]:
        scope_jar = _send_cookie_jar.get()
        if scope_jar is None:
            return iter(())
        return iter(scope_jar)


@contextmanager
def _send_cookie_scope() -> Generator[None]:
    """Give one request attempt, including its redirect hops, a fresh cookie jar on the SSRF clients."""
    token = _send_cookie_jar.set(CookieJar())
    try:
        yield
    finally:
        _send_cookie_jar.reset(token)


class _SafeTunnelHTTPConnection(TunnelHTTPConnection):
    """TunnelHTTPConnection that closes the inner proxy connection on handshake failure.

    Workaround for encode/httpcore#1087 in httpcore 1.0.9: after a successful
    ``CONNECT``, if ``start_tls`` or tunnel setup raises, ``self._connection``
    remains ``ACTIVE`` and permanently occupies a connection-pool slot.
    """

    @override
    def handle_request(self, request: httpcore.Request) -> httpcore.Response:
        """Send a request over the HTTPS tunnel, closing the proxy connection if setup fails.

        Preconditions:
            ``request`` is a valid ``httpcore.Request`` targeting ``self._remote_origin``.
        Postconditions:
            On success, returns the proxied ``httpcore.Response``.
            If tunnel establishment fails before ``self._connected`` becomes true,
            ``self._connection.close()`` is called so the pool evicts the dead slot
            before re-raising the original exception.
        """
        try:
            return super().handle_request(request)
        except BaseException:
            with self._connect_lock:
                if not self._connected:
                    self._connection.close()
            raise


class _SafeHTTPProxy(httpcore.HTTPProxy):
    """HTTPProxy pool that constructs ``_SafeTunnelHTTPConnection`` for HTTPS tunnels."""

    @override
    def create_connection(self, origin: httpcore.Origin) -> httpcore.ConnectionInterface:
        """Create a forward connection for HTTP or a leak-safe tunnel for HTTPS.

        Preconditions:
            ``origin`` is the target ``httpcore.Origin``.
        Postconditions:
            Returns ``ForwardHTTPConnection`` for ``http`` origins and
            ``_SafeTunnelHTTPConnection`` for tunneled origins.
        """
        if origin.scheme == b"http":
            return super().create_connection(origin)
        return _SafeTunnelHTTPConnection(
            proxy_origin=self._proxy_url.origin,
            proxy_headers=self._proxy_headers,
            remote_origin=origin,
            ssl_context=self._ssl_context,
            proxy_ssl_context=self._proxy_ssl_context,
            keepalive_expiry=self._keepalive_expiry,
            http1=self._http1,
            http2=self._http2,
            network_backend=self._network_backend,
        )


class _SafeProxyHTTPTransport(httpx.HTTPTransport):
    """HTTPTransport backed by ``_SafeHTTPProxy`` when using an HTTP/HTTPS proxy."""

    def __init__(
        self,
        *,
        proxy: httpx.Proxy | str | httpx.URL | None,
        verify: ssl.SSLContext | str | bool,
        limits: httpx.Limits,
    ) -> None:
        """Initialize the transport and swap HTTP/HTTPS proxy pools to ``_SafeHTTPProxy``.

        Preconditions:
            ``proxy``, ``verify``, and ``limits`` are valid ``httpx.HTTPTransport`` arguments.
        Postconditions:
            When ``proxy`` uses the ``http`` or ``https`` scheme, ``self._pool`` is a
            ``_SafeHTTPProxy`` configured with the same proxy URL, headers, TLS contexts,
            pool limits, HTTP version settings, and network backend.
        """
        super().__init__(
            verify=verify,
            limits=limits,
            proxy=proxy,
        )
        if isinstance(self._pool, httpcore.HTTPProxy):
            self._pool = _SafeHTTPProxy(
                proxy_url=self._pool._proxy_url,
                proxy_headers=self._pool._proxy_headers,
                ssl_context=self._pool._ssl_context,
                proxy_ssl_context=self._pool._proxy_ssl_context,
                max_connections=limits.max_connections,
                max_keepalive_connections=limits.max_keepalive_connections,
                keepalive_expiry=limits.keepalive_expiry,
                http1=self._pool._http1,
                http2=self._pool._http2,
                network_backend=self._pool._network_backend,
                socket_options=self._pool._socket_options,
            )


def _build_ssrf_blocked_message(target: str | httpx.URL) -> str:
    """Format the actionable SSRF denial message referencing the private-IP allowlist."""
    return (
        f"Access to '{target}' was blocked by SSRF protection "
        f"(e.g. SSRF_PROXY_ALLOW_PRIVATE_IPS=172.21.0.0/16 to "
        f"allow 172.21.0.0/16). The URL resolves to a private, "
        f"loopback, link-local, or otherwise non-public network "
        f"address. See https://github.com/langgenius/dify/issues/38443."
    )


def _split_allowlist(raw: str | None) -> tuple[str, ...]:
    """Split a comma- or whitespace-separated allowlist setting into non-empty tokens.

    Preconditions:
        ``raw`` is ``None`` or a configuration string.
    Postconditions:
        Returns a tuple of trimmed non-empty tokens in original order.
    """
    if not raw or not raw.strip():
        return ()
    return tuple(token for token in re.split(r"[,\s]+", raw.strip()) if token)


def _parse_ip_network(token: str) -> _IPNetwork | None:
    """Parse one IP or CIDR allowlist entry, unwrapping IPv4-mapped IPv6 networks.

    Preconditions:
        ``token`` is a non-empty allowlist token.
    Postconditions:
        Returns a normalized IPv4/IPv6 network on valid input, or ``None`` after
        logging a warning on malformed input.
    """
    try:
        network = ipaddress.ip_network(token, strict=False)
    except ValueError:
        logger.warning("Ignoring invalid SSRF_PROXY_ALLOW_PRIVATE_IPS entry: %r", token)
        return None
    if (
        isinstance(network, ipaddress.IPv6Network)
        and network.network_address.ipv4_mapped is not None
        and network.prefixlen >= 96
    ):
        return ipaddress.IPv4Network((network.network_address.ipv4_mapped, network.prefixlen - 96), strict=False)
    return network


def _parse_allowed_ip_networks(raw: str | None) -> tuple[_IPNetwork, ...]:
    """Parse configured ``SSRF_PROXY_ALLOW_PRIVATE_IPS`` entries into valid networks."""
    parsed = (_parse_ip_network(token) for token in _split_allowlist(raw))
    return tuple(network for network in parsed if network is not None)


def _matches_domain_entry(normalized_host: str, raw_entry: str) -> bool:
    """Return true if ``normalized_host`` matches one Squid-style domain allowlist entry."""
    entry = raw_entry.lower().rstrip(".")
    if not entry:
        return False
    if entry.startswith("."):
        suffix = entry[1:]
        return bool(suffix) and (normalized_host == suffix or normalized_host.endswith(entry))
    return normalized_host == entry


def _is_domain_allowlisted(hostname: str, raw: str | None) -> bool:
    """Check whether ``hostname`` is permitted by ``SSRF_PROXY_ALLOW_PRIVATE_DOMAINS``.

    Preconditions:
        ``hostname`` is a non-empty host string.
    Postconditions:
        Matches exact hostnames and leading-dot domain suffixes case-insensitively,
        ignoring trailing DNS root dots.
    """
    normalized_host = hostname.rstrip(".").lower()
    if not normalized_host:
        return False
    return any(_matches_domain_entry(normalized_host, token) for token in _split_allowlist(raw))


def _normalize_ip(ip: _IPAddress) -> _IPAddress:
    """Unwrap IPv4-mapped IPv6 addresses to their underlying IPv4 address."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def _is_ip_allowed(ip: _IPAddress, allowed_networks: tuple[_IPNetwork, ...]) -> bool:
    """Return true if ``ip`` is globally routable (non-multicast) or explicitly allowlisted."""
    normalized = _normalize_ip(ip)
    if normalized.is_global and not normalized.is_multicast:
        return True
    return any(normalized.version == network.version and normalized in network for network in allowed_networks)


def _parse_ip_literal(hostname: str) -> _IPAddress | None:
    """Parse ``hostname`` as an IPv4/IPv6 literal, stripping any IPv6 zone identifier."""
    bare_host = hostname.split("%", 1)[0]
    try:
        return ipaddress.ip_address(bare_host)
    except ValueError:
        return None


def _resolve_host_ips(hostname: str, port: int | None) -> list[_IPAddress]:
    """Resolve ``hostname`` to unique normalized IP addresses without issuing DNS for IP literals.

    Preconditions:
        ``hostname`` is a non-empty ASCII/IDNA host string or IP literal.
    Postconditions:
        Returns a non-empty list of unique normalized IP addresses.
        Raises ``socket.gaierror`` if DNS resolution fails or returns no addresses.
    """
    literal_ip = _parse_ip_literal(hostname)
    if literal_ip is not None:
        return [_normalize_ip(literal_ip)]

    infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    resolved: list[_IPAddress] = []
    seen: set[_IPAddress] = set()
    for _family, _socktype, _proto, _canonname, sockaddr in infos:
        raw_ip = str(sockaddr[0]).split("%", 1)[0]
        ip = _normalize_ip(ipaddress.ip_address(raw_ip))
        if ip not in seen:
            seen.add(ip)
            resolved.append(ip)

    if not resolved:
        raise socket.gaierror(f"No IP addresses resolved for host '{hostname}'")
    return resolved


def _validate_host_ips(hostname: str, port: int | None) -> list[_IPAddress]:
    """Resolve and validate every IP address for ``hostname`` against SSRF policy.

    Preconditions:
        ``hostname`` is a non-empty ASCII/IDNA host string or IP literal.
    Postconditions:
        Returns the list of validated IP addresses for ``hostname``.
        Raises ``ToolSSRFError`` (naming only ``hostname``, never credentials or query
        parameters) if any resolved IP is non-public and not allowlisted.
        Raises ``socket.gaierror`` when DNS resolution fails.
    """
    allowed_networks = _parse_allowed_ip_networks(dify_config.SSRF_PROXY_ALLOW_PRIVATE_IPS)
    resolved_ips = _resolve_host_ips(hostname, port)
    if any(not _is_ip_allowed(ip, allowed_networks) for ip in resolved_ips):
        raise ToolSSRFError(_build_ssrf_blocked_message(hostname))
    return resolved_ips


def _connect_validated_ips(
    connector: Callable[..., httpcore.NetworkStream],
    ips: list[_IPAddress],
    *,
    port: int,
    timeout: float | None,
    local_address: str | None,
    socket_options: Iterable[httpcore.SOCKET_OPTION] | None,
) -> httpcore.NetworkStream:
    """Dial validated IP addresses in order without re-resolving DNS.

    Preconditions:
        ``ips`` is a non-empty list of already-validated IP addresses.
    Postconditions:
        Returns the first connected ``httpcore.NetworkStream``.
        Re-raises the last ``httpcore.ConnectError`` or ``httpcore.ConnectTimeout``
        when every candidate address fails.
    """
    last_error: Exception | None = None
    for ip in ips:
        try:
            return connector(
                host=str(ip),
                port=port,
                timeout=timeout,
                local_address=local_address,
                socket_options=socket_options,
            )
        except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
            last_error = exc
    if last_error is not None:
        raise last_error
    raise httpcore.ConnectError("No validated IP addresses available to connect")


def validate_ssrf_url(url: str | httpx.URL) -> None:
    """Validate that an outbound URL targets an allowed network destination.

    Preconditions:
        ``url`` is an absolute URL string or ``httpx.URL``.
    Postconditions:
        Returns ``None`` when ``url`` uses ``http``/``https`` and either its wire
        hostname is permitted by ``SSRF_PROXY_ALLOW_PRIVATE_DOMAINS`` or every
        resolved IP address is globally routable (non-multicast) or matched by
        ``SSRF_PROXY_ALLOW_PRIVATE_IPS``.
        Raises ``ToolSSRFError`` when the scheme is unsupported, the host is missing,
        or any resolved IP is disallowed.
        Raises ``socket.gaierror`` when hostname resolution fails.
    """
    parsed_url = url if isinstance(url, httpx.URL) else httpx.URL(url)
    if parsed_url.scheme.lower() not in {"http", "https"}:
        raise ToolSSRFError(f"Unsupported URL scheme '{parsed_url.scheme}' for SSRF-protected request.")

    raw_host = parsed_url.raw_host
    if not raw_host:
        raise ToolSSRFError("Request URL is missing a target host.")
    hostname = raw_host.decode("ascii")

    if _is_domain_allowlisted(hostname, dify_config.SSRF_PROXY_ALLOW_PRIVATE_DOMAINS):
        return

    _validate_host_ips(hostname, parsed_url.port)


class _SSRFValidatingNetworkBackend(httpcore.SyncBackend):
    """NetworkBackend that resolves, validates, and pins target IPs on direct TCP connects."""

    @override
    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.NetworkStream:
        """Resolve ``host`` once, validate every IP, and connect directly to a validated IP.

        Preconditions:
            ``host`` is an ASCII/IDNA hostname or IP literal and ``port`` is a TCP port.
        Postconditions:
            When ``host`` matches ``SSRF_PROXY_ALLOW_PRIVATE_DOMAINS``, delegates to
            ``super().connect_tcp`` directly. Otherwise resolves ``host`` once, rejects
            disallowed addresses with ``ToolSSRFError``, translates DNS resolution
            failures to ``httpcore.ConnectError``, and dials only validated IP(s) so
            TLS SNI and HTTP Host remain intact without DNS rebinding.
        """
        if _is_domain_allowlisted(host, dify_config.SSRF_PROXY_ALLOW_PRIVATE_DOMAINS):
            return super().connect_tcp(
                host=host,
                port=port,
                timeout=timeout,
                local_address=local_address,
                socket_options=socket_options,
            )

        try:
            validated_ips = _validate_host_ips(host, port)
        except socket.gaierror as exc:
            raise httpcore.ConnectError(f"Failed to resolve host '{host}'") from exc

        return _connect_validated_ips(
            super().connect_tcp,
            validated_ips,
            port=port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )


class _SSRFValidatingHTTPTransport(httpx.HTTPTransport):
    """HTTPTransport enforcing application-layer SSRF validation and IP pinning on direct requests."""

    def __init__(
        self,
        *,
        verify: ssl.SSLContext | str | bool,
        limits: httpx.Limits,
    ) -> None:
        """Initialize the direct transport with ``_SSRFValidatingNetworkBackend``.

        Preconditions:
            ``verify`` and ``limits`` are valid ``httpx.HTTPTransport`` arguments.
        Postconditions:
            Replaces the pool's network backend with ``_SSRFValidatingNetworkBackend``
            so every direct connection (initial request and redirect hops) validates
            and dials only allowed IP addresses.
        """
        super().__init__(verify=verify, limits=limits)
        if isinstance(self._pool, httpcore.ConnectionPool):
            self._pool._network_backend = _SSRFValidatingNetworkBackend()

    @override
    def handle_request(self, request: httpx.Request) -> httpx.Response:
        """Reject unsupported schemes or missing hosts before dispatching a direct request.

        Preconditions:
            ``request`` is an ``httpx.Request`` dispatched without an egress proxy.
        Postconditions:
            Delegates to ``super().handle_request(request)`` only when ``request.url``
            uses ``http``/``https`` and has a non-empty host; IP validation and pinning
            run inside ``_SSRFValidatingNetworkBackend.connect_tcp``.
        """
        if request.url.scheme.lower() not in {"http", "https"}:
            raise ToolSSRFError(f"Unsupported URL scheme '{request.url.scheme}' for SSRF-protected request.")
        if not request.url.raw_host:
            raise ToolSSRFError("Request URL is missing a target host.")
        return super().handle_request(request)


def _create_proxy_mounts(verify: bool) -> dict[str, httpx.HTTPTransport]:
    """Build per-scheme proxy transports with the same TLS policy and pool limits as the SSRF client.

    Preconditions:
        ``verify`` is a boolean indicating whether TLS certificates are verified.
    Postconditions:
        Returns ``http://`` and ``https://`` transports configured with ``verify``,
        ``_SSRF_CLIENT_LIMITS``, and leak-safe proxy tunnel handling.
    """
    return {
        "http://": _SafeProxyHTTPTransport(
            proxy=dify_config.SSRF_PROXY_HTTP_URL,
            verify=verify,
            limits=_SSRF_CLIENT_LIMITS,
        ),
        "https://": _SafeProxyHTTPTransport(
            proxy=dify_config.SSRF_PROXY_HTTPS_URL,
            verify=verify,
            limits=_SSRF_CLIENT_LIMITS,
        ),
    }


def _build_ssrf_client(verify: bool) -> httpx.Client:
    """Construct a pooled ``httpx.Client`` according to SSRF proxy configuration.

    Preconditions:
        ``verify`` is a boolean indicating whether TLS certificates are verified.
    Postconditions:
        Returns an ``httpx.Client`` using ``_SSRF_CLIENT_LIMITS``, a send-scoped
        cookie jar, ``_SafeProxyHTTPTransport`` whenever SSRF HTTP/HTTPS proxies are
        configured, and ``_SSRFValidatingHTTPTransport`` for direct outbound requests.
    """
    if dify_config.SSRF_PROXY_ALL_URL:
        return httpx.Client(
            transport=_SafeProxyHTTPTransport(
                proxy=dify_config.SSRF_PROXY_ALL_URL,
                verify=verify,
                limits=_SSRF_CLIENT_LIMITS,
            ),
            verify=verify,
            limits=_SSRF_CLIENT_LIMITS,
            cookies=_SendScopedCookieJar(),
        )

    if dify_config.SSRF_PROXY_HTTP_URL and dify_config.SSRF_PROXY_HTTPS_URL:
        return httpx.Client(
            mounts=_create_proxy_mounts(verify=verify),
            verify=verify,
            limits=_SSRF_CLIENT_LIMITS,
            cookies=_SendScopedCookieJar(),
        )

    # Construct the default client first so httpx preserves HTTP_PROXY/HTTPS_PROXY/NO_PROXY
    # environment mounts, then swap the direct fallback transport to enforce SSRF validation
    # on unproxied schemes and NO_PROXY targets.
    client = httpx.Client(verify=verify, limits=_SSRF_CLIENT_LIMITS, cookies=_SendScopedCookieJar())
    direct_transport = _SSRFValidatingHTTPTransport(verify=verify, limits=_SSRF_CLIENT_LIMITS)
    client._transport.close()
    client._transport = direct_transport
    return client


def _normalize_timeout(timeout: Any) -> httpx.Timeout:
    """Resolve a caller timeout into an ``httpx.Timeout`` with a bounded pool wait.

    Preconditions:
        ``timeout`` is ``httpx.USE_CLIENT_DEFAULT`` or any value accepted by
        ``httpx.Timeout`` (float, ``None``, 2/3/4-tuple, or ``httpx.Timeout``).
    Postconditions:
        Returns an ``httpx.Timeout`` whose ``pool`` timeout is never ``None``,
        defaulting to ``dify_config.SSRF_DEFAULT_TIME_OUT`` when unspecified,
        while preserving caller-provided ``connect``, ``read``, ``write``, and
        explicit non-``None`` ``pool`` values.
    """
    if timeout is httpx.USE_CLIENT_DEFAULT:
        return httpx.Timeout(
            timeout=dify_config.SSRF_DEFAULT_TIME_OUT,
            connect=dify_config.SSRF_DEFAULT_CONNECT_TIME_OUT,
            read=dify_config.SSRF_DEFAULT_READ_TIME_OUT,
            write=dify_config.SSRF_DEFAULT_WRITE_TIME_OUT,
        )

    resolved = timeout if isinstance(timeout, httpx.Timeout) else httpx.Timeout(timeout)
    if resolved.pool is not None:
        return resolved

    return httpx.Timeout(
        connect=resolved.connect,
        read=resolved.read,
        write=resolved.write,
        pool=dify_config.SSRF_DEFAULT_TIME_OUT,
    )


def _get_ssrf_client(ssl_verify_enabled: bool) -> httpx.Client:
    if not isinstance(ssl_verify_enabled, bool):
        raise ValueError("SSRF client verify flag must be a boolean")

    return get_pooled_http_client(
        _SSL_VERIFIED_POOL_KEY if ssl_verify_enabled else _SSL_UNVERIFIED_POOL_KEY,
        lambda: _build_ssrf_client(verify=ssl_verify_enabled),
    )


def _get_user_provided_host_header(headers: Headers | None) -> str | None:
    """
    Extract the user-provided Host header from the headers dict.

    This is needed because when using a forward proxy, httpx may override the Host header.
    We preserve the user's explicit Host header to support virtual hosting and other use cases.
    """
    if not headers:
        return None
    # Case-insensitive lookup for Host header
    for key, value in headers.items():
        if key.lower() == "host":
            return value
    return None


def _inject_trace_headers(headers: Headers | None) -> Headers:
    """
    Inject W3C traceparent header for distributed tracing.

    When OTEL is enabled, HTTPXClientInstrumentor handles trace propagation automatically.
    When OTEL is disabled, we manually inject the traceparent header.
    """
    if headers is None:
        headers = {}

    # Skip if already present (case-insensitive check)
    for key in headers:
        if key.lower() == "traceparent":
            return headers

    # Skip if OTEL is enabled - HTTPXClientInstrumentor handles this automatically
    if dify_config.ENABLE_OTEL:
        return headers

    # Generate and inject traceparent for non-OTEL scenarios
    try:
        from core.helper.trace_id_helper import generate_traceparent_header

        traceparent = generate_traceparent_header()
        if traceparent:
            headers["traceparent"] = traceparent
    except Exception:
        # Silently ignore errors to avoid breaking requests
        logger.debug("Failed to generate traceparent header", exc_info=True)

    return headers


def make_request(
    method: str,
    url: str,
    max_retries: int = SSRF_DEFAULT_MAX_RETRIES,
    stream_response: bool = False,
    **kwargs: Any,
) -> httpx.Response:
    """Send one SSRF-protected request with optional streaming.

    Cookies set by responses are sent only on the redirect hops of the same attempt, never on later requests;
    callers that need a cookie pass it explicitly. Retry warnings omit URLs and exception text.

    Args:
        method: HTTP method sent through the configured SSRF client.
        url: Absolute request URL.
        max_retries: Number of retry attempts after the initial request.
        stream_response: Return an open streaming response that the caller must close.
        **kwargs: Additional keyword arguments forwarded to ``httpx.Client``.

    Returns:
        A buffered response, or an open response when ``stream_response`` is true.

    Raises:
        ToolSSRFError: The configured SSRF proxy rejects the destination.
        MaxRetriesExceededError: All configured request attempts fail.
        httpx.RequestError: A request fails while retries are disabled.
        ValueError: The SSL verification option or request headers are invalid.
    """
    # Convert requests-style allow_redirects to httpx-style follow_redirects
    if "allow_redirects" in kwargs:
        allow_redirects = kwargs.pop("allow_redirects")
        if "follow_redirects" not in kwargs:
            kwargs["follow_redirects"] = allow_redirects

    kwargs["timeout"] = _normalize_timeout(kwargs.get("timeout", httpx.USE_CLIENT_DEFAULT))

    # prioritize per-call option, which can be switched on and off inside the HTTP node on the web UI
    verify_option = kwargs.pop("ssl_verify", dify_config.HTTP_REQUEST_NODE_SSL_VERIFY)
    if not isinstance(verify_option, bool):
        raise ValueError("ssl_verify must be a boolean")
    client = _get_ssrf_client(verify_option)

    # Inject traceparent header for distributed tracing (when OTEL is not enabled)
    try:
        headers: Headers = _HEADERS_ADAPTER.validate_python(kwargs.get("headers") or {})
    except ValidationError as e:
        raise ValueError("headers must be a mapping of string keys to string values") from e
    headers = _inject_trace_headers(headers)
    kwargs["headers"] = headers

    # Preserve user-provided Host header
    # When using a forward proxy, httpx may override the Host header based on the URL.
    # We extract and preserve any explicitly set Host header to support virtual hosting.
    user_provided_host = _get_user_provided_host_header(headers)
    send_kwargs: dict[str, Any] = {}
    if "auth" in kwargs:
        send_kwargs["auth"] = kwargs.pop("auth")
    if "follow_redirects" in kwargs:
        send_kwargs["follow_redirects"] = kwargs.pop("follow_redirects")

    retries = 0
    last_status: int | None = None
    last_request_error: httpx.RequestError | None = None
    while retries <= max_retries:
        try:
            # Preserve the user-provided Host header
            # httpx may override the Host header when using a proxy
            headers = {k: v for k, v in headers.items() if k.lower() != "host"}
            if user_provided_host is not None:
                headers["host"] = user_provided_host
            kwargs["headers"] = headers
            with _send_cookie_scope():
                request = client.build_request(method=method, url=url, **kwargs)
                if stream_response:
                    response = client.send(request, stream=True, **send_kwargs)
                else:
                    response = client.send(request, **send_kwargs)
            last_request_error = None

            last_status = response.status_code

            # Check for SSRF protection by Squid proxy
            if response.status_code in (401, 403):
                # Only a response that Squid generated itself proves that the
                # proxy denied the destination: such an error page carries
                # ``X-Squid-Error`` and identifies Squid in ``Server``. Squid
                # appends ``Via`` to *every* proxied response, so a Squid-based
                # CDN forwards upstream 401/403s with a ``Via`` header too and
                # matching it would misreport a public destination as blocked
                # (issue #44785). ``Server`` is optional, so an absent origin
                # header cannot turn ``Via`` alone into denial evidence.
                server_header = response.headers.get("server", "").lower()
                squid_error_header = response.headers.get("x-squid-error", "").lower()
                is_squid_denial = "squid" in server_header or "err_access_denied" in squid_error_header

                if is_squid_denial:
                    # The deny ACL is usually ``to_private_networks`` (RFC1918 +
                    # loopback / link-local / CGN / IPv6 ULA, etc.). We don't know
                    # which specific ACL tripped from Squid's response alone, but
                    # the actionable remediation is the same in every case:
                    # allowlist the destination in the SSRF proxy. Tell the user
                    # exactly which env var to set so they don't have to grep the
                    # squid config. Mention a concrete example CIDR (e.g. the
                    # 172.21.0.0/16 from the bug report) so they can copy-paste it.
                    response.close()
                    raise ToolSSRFError(_build_ssrf_blocked_message(url))

            if response.status_code not in STATUS_FORCELIST or max_retries == 0:
                return response
            else:
                logger.warning("HTTP request received retryable status code %s", response.status_code)
                response.close()

        except httpx.RequestError as e:
            last_request_error = e
            logger.warning("HTTP request failed on attempt %s: %s", retries + 1, type(e).__name__)
            if max_retries == 0:
                raise

        retries += 1
        if retries <= max_retries:
            time.sleep(BACKOFF_FACTOR * (2 ** (retries - 1)))
    error = MaxRetriesExceededError(
        f"Reached maximum retries ({max_retries}) for URL {url}",
        status_code=last_status,
    )
    if last_request_error is not None:
        raise error from last_request_error
    raise error


# The pooled client offers gzip/br/zstd by default; requests read through buffer_response must ask for identity.
IDENTITY_ENCODING_HEADERS: Final[Mapping[str, str]] = MappingProxyType({"Accept-Encoding": "identity"})


def buffer_response(
    response: httpx.Response, *, max_response_bytes: int, check_deadline: Callable[[], object] | None = None
) -> httpx.Response:
    """Buffer an open identity response within the byte limit; close it even if the caller's deadline check raises."""
    if max_response_bytes <= 0:
        raise ValueError("max_response_bytes must be positive")

    try:
        if check_deadline is not None:
            check_deadline()
        content_encoding = response.headers.get("content-encoding", "identity").strip().lower()
        if content_encoding not in {"", "identity"}:
            raise UnsupportedResponseEncodingError(f"content encoding {content_encoding} cannot be safely bounded")
        content = bytearray()
        for chunk in response.iter_bytes():
            if check_deadline is not None:
                check_deadline()
            if len(content) + len(chunk) > max_response_bytes:
                raise ResponseTooLargeError(f"response exceeded {max_response_bytes} bytes")
            content.extend(chunk)
        decoded_headers = {
            name: value
            for name, value in response.headers.items()
            if name.lower() not in {"content-encoding", "content-length", "transfer-encoding"}
        }
        try:
            request = response.request
        except RuntimeError:
            request = None
        return httpx.Response(
            response.status_code,
            headers=decoded_headers,
            content=bytes(content),
            request=request,
            extensions=response.extensions,
            history=response.history,
            default_encoding=response.default_encoding,
        )
    finally:
        response.close()


def get(url: str, max_retries: int = SSRF_DEFAULT_MAX_RETRIES, **kwargs: Any) -> httpx.Response:
    return make_request("GET", url, max_retries=max_retries, **kwargs)


def post(url: str, max_retries: int = SSRF_DEFAULT_MAX_RETRIES, **kwargs: Any) -> httpx.Response:
    return make_request("POST", url, max_retries=max_retries, **kwargs)


def put(url: str, max_retries: int = SSRF_DEFAULT_MAX_RETRIES, **kwargs: Any) -> httpx.Response:
    return make_request("PUT", url, max_retries=max_retries, **kwargs)


def patch(url: str, max_retries: int = SSRF_DEFAULT_MAX_RETRIES, **kwargs: Any) -> httpx.Response:
    return make_request("PATCH", url, max_retries=max_retries, **kwargs)


def delete(url: str, max_retries: int = SSRF_DEFAULT_MAX_RETRIES, **kwargs: Any) -> httpx.Response:
    return make_request("DELETE", url, max_retries=max_retries, **kwargs)


def head(url: str, max_retries: int = SSRF_DEFAULT_MAX_RETRIES, **kwargs: Any) -> httpx.Response:
    return make_request("HEAD", url, max_retries=max_retries, **kwargs)


class SSRFProxy:
    """
    Adapter exposing SSRF-protected HTTP helpers behind HttpClientProtocol.

    This is intentionally a thin wrapper over the existing module-level functions so callers can inject it
    where a protocol-typed HTTP client is expected.
    """

    @property
    def max_retries_exceeded_error(self) -> type[Exception]:
        return max_retries_exceeded_error

    @property
    def request_error(self) -> type[Exception]:
        return request_error

    def get(self, url: str, max_retries: int = SSRF_DEFAULT_MAX_RETRIES, **kwargs: Any) -> httpx.Response:
        return get(url=url, max_retries=max_retries, **kwargs)

    def head(self, url: str, max_retries: int = SSRF_DEFAULT_MAX_RETRIES, **kwargs: Any) -> httpx.Response:
        return head(url=url, max_retries=max_retries, **kwargs)

    def post(self, url: str, max_retries: int = SSRF_DEFAULT_MAX_RETRIES, **kwargs: Any) -> httpx.Response:
        return post(url=url, max_retries=max_retries, **kwargs)

    def put(self, url: str, max_retries: int = SSRF_DEFAULT_MAX_RETRIES, **kwargs: Any) -> httpx.Response:
        return put(url=url, max_retries=max_retries, **kwargs)

    def delete(self, url: str, max_retries: int = SSRF_DEFAULT_MAX_RETRIES, **kwargs: Any) -> httpx.Response:
        return delete(url=url, max_retries=max_retries, **kwargs)

    def patch(self, url: str, max_retries: int = SSRF_DEFAULT_MAX_RETRIES, **kwargs: Any) -> httpx.Response:
        return patch(url=url, max_retries=max_retries, **kwargs)


def _to_graphon_http_response(response: httpx.Response) -> HttpResponse:
    """Convert an ``httpx`` response into Graphon's transport-agnostic wrapper."""
    return HttpResponse(
        status_code=response.status_code,
        headers=dict(response.headers),
        content=response.content,
        url=str(response.url) if response.url else None,
        reason_phrase=response.reason_phrase,
        fallback_text=response.text,
    )


class GraphonSSRFProxy:
    """Adapter exposing SSRF helpers behind Graphon's ``HttpClientProtocol``."""

    @property
    def max_retries_exceeded_error(self) -> type[Exception]:
        return max_retries_exceeded_error

    @property
    def request_error(self) -> type[Exception]:
        return request_error

    def get(self, url: str, max_retries: int = SSRF_DEFAULT_MAX_RETRIES, **kwargs: Any) -> HttpResponse:
        return _to_graphon_http_response(get(url=url, max_retries=max_retries, **kwargs))

    def head(self, url: str, max_retries: int = SSRF_DEFAULT_MAX_RETRIES, **kwargs: Any) -> HttpResponse:
        return _to_graphon_http_response(head(url=url, max_retries=max_retries, **kwargs))

    def post(self, url: str, max_retries: int = SSRF_DEFAULT_MAX_RETRIES, **kwargs: Any) -> HttpResponse:
        return _to_graphon_http_response(post(url=url, max_retries=max_retries, **kwargs))

    def put(self, url: str, max_retries: int = SSRF_DEFAULT_MAX_RETRIES, **kwargs: Any) -> HttpResponse:
        return _to_graphon_http_response(put(url=url, max_retries=max_retries, **kwargs))

    def delete(self, url: str, max_retries: int = SSRF_DEFAULT_MAX_RETRIES, **kwargs: Any) -> HttpResponse:
        return _to_graphon_http_response(delete(url=url, max_retries=max_retries, **kwargs))

    def patch(self, url: str, max_retries: int = SSRF_DEFAULT_MAX_RETRIES, **kwargs: Any) -> HttpResponse:
        return _to_graphon_http_response(patch(url=url, max_retries=max_retries, **kwargs))


ssrf_proxy = SSRFProxy()
graphon_ssrf_proxy = GraphonSSRFProxy()
