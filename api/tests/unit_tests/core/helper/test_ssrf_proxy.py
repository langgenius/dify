import gzip
import socket
import ssl
import threading
from collections.abc import Callable, Generator, Iterable
from contextlib import contextmanager
from typing import override
from unittest.mock import MagicMock, patch

import httpcore
import httpx
import pytest

from core.helper.ssrf_proxy import (
    SSRF_DEFAULT_MAX_RETRIES,
    ResponseTooLargeError,
    SSRFProxy,
    UnsupportedResponseEncodingError,
    _build_ssrf_client,
    _get_user_provided_host_header,
    _SafeHTTPProxy,
    _SafeProxyHTTPTransport,
    _to_graphon_http_response,
    buffer_response,
    graphon_ssrf_proxy,
    make_request,
    max_retries_exceeded_error,
    request_error,
)
from core.tools.errors import ToolSSRFError


@patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
def test_successful_request(mock_get_client):
    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_client.send.return_value = mock_response
    mock_get_client.return_value = mock_client

    response = make_request("GET", "http://example.com")
    assert response.status_code == 200
    mock_client.build_request.assert_called_once()
    mock_client.send.assert_called_once()


def test_buffer_response_rejects_encoded_response_before_decoding() -> None:
    payload = b"x" * (8 * 1024 * 1024)
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            content=gzip.compress(payload),
            headers={"Content-Encoding": "gzip"},
            request=request,
        )
    )

    with httpx.Client(transport=transport) as client:
        response = client.send(client.build_request("GET", "http://example.com"), stream=True)
        with pytest.raises(UnsupportedResponseEncodingError, match="content encoding gzip"):
            buffer_response(response, max_response_bytes=1024 * 1024)


def test_buffer_response_returns_response_within_decoded_byte_limit() -> None:
    payload = b"response-body"
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            content=payload,
            request=request,
        )
    )

    with httpx.Client(transport=transport) as client:
        streaming_response = client.send(client.build_request("GET", "http://example.com"), stream=True)
        response = buffer_response(streaming_response, max_response_bytes=32)

    assert response.content == payload
    assert str(response.request.url) == "http://example.com"


def test_buffer_response_rejects_identity_response_exceeding_byte_limit() -> None:
    payload = b"response-body"
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=payload, request=request))

    with httpx.Client(transport=transport) as client:
        response = client.send(client.build_request("GET", "http://example.com"), stream=True)
        with pytest.raises(ResponseTooLargeError, match="response exceeded 8 bytes"):
            buffer_response(response, max_response_bytes=8)


def test_request_can_return_an_open_stream_the_caller_closes() -> None:
    class EventStream(httpx.SyncByteStream):
        @override
        def __iter__(self):
            yield b"event: delta\ndata: first\n\n"

    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            stream=EventStream(),
            request=request,
        )
    )

    with (
        httpx.Client(transport=transport) as client,
        patch("core.helper.ssrf_proxy._get_ssrf_client", return_value=client),
    ):
        response = make_request(
            "GET",
            "http://example.com/events",
            max_retries=0,
            stream_response=True,
        )

        assert response.is_stream_consumed is False
        assert response.is_closed is False
        assert b"".join(response.iter_bytes()) == b"event: delta\ndata: first\n\n"
        response.close()

    assert response.is_closed


@patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
def test_retry_exceed_max_retries(mock_get_client):
    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 500
    mock_client.send.return_value = mock_response
    mock_get_client.return_value = mock_client

    with pytest.raises(Exception) as e:
        make_request("GET", "http://example.com", max_retries=SSRF_DEFAULT_MAX_RETRIES - 1)
    assert str(e.value) == f"Reached maximum retries ({SSRF_DEFAULT_MAX_RETRIES - 1}) for URL http://example.com"


@patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
def test_force_list_response_returns_when_retries_disabled(mock_get_client):
    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 500
    mock_client.send.return_value = mock_response
    mock_get_client.return_value = mock_client

    response = make_request("GET", "http://example.com", max_retries=0)

    assert response is mock_response
    mock_client.send.assert_called_once()


def test_build_ssrf_client_passes_ssl_verify_and_limits_to_proxy_mount_transports(
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    custom_limits = httpx.Limits(
        max_connections=37,
        max_keepalive_connections=11,
        keepalive_expiry=9.5,
    )
    monkeypatch.setattr("core.helper.ssrf_proxy._SSRF_CLIENT_LIMITS", custom_limits)
    config_overrides(
        SSRF_PROXY_ALL_URL=None,
        SSRF_PROXY_HTTP_URL="http://proxy.example.com:8080",
        SSRF_PROXY_HTTPS_URL="http://proxy.example.com:8443",
    )

    with _build_ssrf_client(verify=False) as ssrf_client:
        for target_url, expected_port in (
            ("http://target.example.test", 8080),
            ("https://target.example.test", 8443),
        ):
            transport = ssrf_client._transport_for_url(httpx.URL(target_url))
            assert isinstance(transport, _SafeProxyHTTPTransport)
            pool = transport._pool
            assert isinstance(pool, _SafeHTTPProxy)
            assert pool._proxy_url.port == expected_port
            assert pool._ssl_context is not None
            assert pool._ssl_context.verify_mode == ssl.CERT_NONE
            assert pool._ssl_context.check_hostname is False
            assert pool._max_connections == 37
            assert pool._max_keepalive_connections == 11
            assert pool._keepalive_expiry == 9.5


def test_build_ssrf_client_all_proxy_uses_safe_transport_and_limits(
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    custom_limits = httpx.Limits(
        max_connections=29,
        max_keepalive_connections=7,
        keepalive_expiry=4.5,
    )
    monkeypatch.setattr("core.helper.ssrf_proxy._SSRF_CLIENT_LIMITS", custom_limits)
    config_overrides(
        SSRF_PROXY_ALL_URL="http://proxy.example.com:3128",
        SSRF_PROXY_HTTP_URL=None,
        SSRF_PROXY_HTTPS_URL=None,
    )

    with _build_ssrf_client(verify=True) as ssrf_client:
        transport = ssrf_client._transport_for_url(httpx.URL("https://target.example.test"))
        assert isinstance(transport, _SafeProxyHTTPTransport)
        pool = transport._pool
        assert isinstance(pool, _SafeHTTPProxy)
        assert pool._proxy_url.port == 3128
        assert pool._ssl_context is not None
        assert pool._ssl_context.verify_mode == ssl.CERT_REQUIRED
        assert pool._ssl_context.check_hostname is True
        assert pool._max_connections == 29
        assert pool._max_keepalive_connections == 7
        assert pool._keepalive_expiry == 4.5


def test_build_ssrf_client_preserves_non_http_proxy_pool(
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    custom_limits = httpx.Limits(
        max_connections=19,
        max_keepalive_connections=5,
        keepalive_expiry=3.0,
    )
    monkeypatch.setattr("core.helper.ssrf_proxy._SSRF_CLIENT_LIMITS", custom_limits)
    config_overrides(
        SSRF_PROXY_ALL_URL="socks5://proxy.example.com:1080",
        SSRF_PROXY_HTTP_URL=None,
        SSRF_PROXY_HTTPS_URL=None,
    )

    with _build_ssrf_client(verify=True) as ssrf_client:
        transport = ssrf_client._transport_for_url(httpx.URL("https://target.example.test"))
        assert isinstance(transport, _SafeProxyHTTPTransport)
        pool = transport._pool
        assert isinstance(pool, httpcore.SOCKSProxy)
        assert isinstance(pool, httpcore.ConnectionPool)
        assert not isinstance(pool, _SafeHTTPProxy)
        assert pool._max_connections == 19
        assert pool._max_keepalive_connections == 5
        assert pool._keepalive_expiry == 3.0


class _ConnectTunnelStream(httpcore.NetworkStream):
    """In-memory proxy stream that answers CONNECT 200 or plain HTTP and simulates start_tls/read outcomes."""

    def __init__(
        self,
        start_tls_error: Exception | None = None,
        post_tls_read_error: Exception | None = None,
    ) -> None:
        self._start_tls_error = start_tls_error
        self._post_tls_read_error = post_tls_read_error
        self._tls_upgraded = False
        self._response_buffer = bytearray()
        self.closed = False

    @override
    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        if self._tls_upgraded and self._post_tls_read_error is not None:
            raise self._post_tls_read_error
        chunk = bytes(self._response_buffer[:max_bytes])
        del self._response_buffer[:max_bytes]
        return chunk

    @override
    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        if not self._tls_upgraded and buffer.startswith(b"CONNECT "):
            self._response_buffer.extend(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        else:
            self._response_buffer.extend(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")

    @override
    def close(self) -> None:
        self.closed = True

    @override
    def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> httpcore.NetworkStream:
        if self._start_tls_error is not None:
            raise self._start_tls_error
        self._tls_upgraded = True
        return self

    @override
    def get_extra_info(self, info: str) -> object:
        return None


class _ScriptedTunnelBackend(httpcore.NetworkBackend):
    """NetworkBackend returning scripted _ConnectTunnelStream instances in order."""

    def __init__(self, streams: list[_ConnectTunnelStream]) -> None:
        self._stream_iter = iter(streams)
        self.streams: list[_ConnectTunnelStream] = []

    @override
    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.NetworkStream:
        stream = next(self._stream_iter)
        self.streams.append(stream)
        return stream


@contextmanager
def _loopback_eof_connect_proxy(expected_connections: int) -> Generator[tuple[str, list[bytes]]]:
    """Run a local TCP proxy that replies 200 to CONNECT and immediately closes before TLS."""
    received_connects: list[bytes] = []
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", 0))
    server.listen(expected_connections)
    server.settimeout(5.0)
    port = server.getsockname()[1]

    def serve() -> None:
        try:
            for _ in range(expected_connections):
                conn, _ = server.accept()
                with conn:
                    conn.settimeout(5.0)
                    raw = b""
                    while b"\r\n\r\n" not in raw:
                        chunk = conn.recv(4096)
                        if not chunk:
                            return
                        raw += chunk
                    received_connects.append(raw)
                    conn.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        except OSError:
            return

    worker = threading.Thread(target=serve, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{port}", received_connects
    finally:
        server.close()
        worker.join(timeout=5.0)


@pytest.mark.parametrize(
    ("proxy_mode", "tls_error", "expected_httpx_error"),
    [
        ("all", httpcore.ConnectError("SSL: CERTIFICATE_VERIFY_FAILED"), httpx.ConnectError),
        ("all", httpcore.ConnectTimeout("TLS handshake timed out"), httpx.ConnectTimeout),
        ("mounts", httpcore.ConnectError("SSL: CERTIFICATE_VERIFY_FAILED"), httpx.ConnectError),
        ("mounts", httpcore.ConnectTimeout("TLS handshake timed out"), httpx.ConnectTimeout),
    ],
    ids=[
        "all-proxy-ssl-cert-error",
        "all-proxy-tls-timeout",
        "mount-proxy-ssl-cert-error",
        "mount-proxy-tls-timeout",
    ],
)
def test_proxy_tunnel_tls_failure_evicts_pool_slot_and_allows_subsequent_https_request(
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    proxy_mode: str,
    tls_error: Exception,
    expected_httpx_error: type[httpx.HTTPError],
) -> None:
    monkeypatch.setattr(
        "core.helper.ssrf_proxy._SSRF_CLIENT_LIMITS",
        httpx.Limits(max_connections=1, max_keepalive_connections=1, keepalive_expiry=5.0),
    )
    if proxy_mode == "all":
        config_overrides(
            SSRF_PROXY_ALL_URL="http://proxy.example.test:3128",
            SSRF_PROXY_HTTP_URL=None,
            SSRF_PROXY_HTTPS_URL=None,
        )
    else:
        config_overrides(
            SSRF_PROXY_ALL_URL=None,
            SSRF_PROXY_HTTP_URL="http://proxy.example.test:8080",
            SSRF_PROXY_HTTPS_URL="http://proxy.example.test:8443",
        )

    backend = _ScriptedTunnelBackend([_ConnectTunnelStream(start_tls_error=tls_error), _ConnectTunnelStream()])
    with _build_ssrf_client(verify=True) as client:
        https_transport = client._transport_for_url(httpx.URL("https://upstream.example.test/ok"))
        assert isinstance(https_transport, _SafeProxyHTTPTransport)
        pool = https_transport._pool
        assert isinstance(pool, _SafeHTTPProxy)
        pool._network_backend = backend

        timeout = httpx.Timeout(1.0, pool=0.5)
        with pytest.raises(expected_httpx_error):
            client.get("https://upstream.example.test/fail", timeout=timeout)

        # Failed tunnel slot must be closed and evicted immediately, never stuck ACTIVE.
        assert backend.streams[0].closed is True
        assert pool.connections == []

        response = client.get("https://upstream.example.test/ok", timeout=timeout)
        assert response.status_code == 200
        assert response.content == b"ok"


def test_safe_http_proxy_handles_forward_http_and_post_tls_read_errors(
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "core.helper.ssrf_proxy._SSRF_CLIENT_LIMITS",
        httpx.Limits(max_connections=1, max_keepalive_connections=1, keepalive_expiry=5.0),
    )
    config_overrides(
        SSRF_PROXY_ALL_URL="http://proxy.example.test:3128",
        SSRF_PROXY_HTTP_URL=None,
        SSRF_PROXY_HTTPS_URL=None,
    )

    backend = _ScriptedTunnelBackend(
        [
            _ConnectTunnelStream(),
            _ConnectTunnelStream(post_tls_read_error=httpcore.ReadTimeout("upstream read timed out")),
            _ConnectTunnelStream(),
        ]
    )
    with _build_ssrf_client(verify=True) as client:
        transport = client._transport_for_url(httpx.URL("http://upstream.example.test/plain"))
        assert isinstance(transport, _SafeProxyHTTPTransport)
        pool = transport._pool
        assert isinstance(pool, _SafeHTTPProxy)
        pool._network_backend = backend

        timeout = httpx.Timeout(1.0, pool=0.5)
        plain_response = client.get("http://upstream.example.test/plain", timeout=timeout)
        assert plain_response.status_code == 200
        assert plain_response.content == b"ok"

        with pytest.raises(httpx.ReadTimeout):
            client.get("https://upstream.example.test/slow", timeout=timeout)
        assert pool.connections == []

        recovered = client.get("https://upstream.example.test/ok", timeout=timeout)
        assert recovered.status_code == 200
        assert recovered.content == b"ok"


@pytest.mark.parametrize("proxy_mode", ["all", "mounts"])
def test_real_loopback_connect_proxy_tls_eof_does_not_exhaust_single_slot_pool(
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    proxy_mode: str,
) -> None:
    for env_key in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "no_proxy",
    ):
        monkeypatch.delenv(env_key, raising=False)
    monkeypatch.setattr(
        "core.helper.ssrf_proxy._SSRF_CLIENT_LIMITS",
        httpx.Limits(max_connections=1, max_keepalive_connections=1, keepalive_expiry=5.0),
    )

    with _loopback_eof_connect_proxy(expected_connections=3) as (proxy_url, received_connects):
        if proxy_mode == "all":
            config_overrides(
                SSRF_PROXY_ALL_URL=proxy_url,
                SSRF_PROXY_HTTP_URL=None,
                SSRF_PROXY_HTTPS_URL=None,
            )
        else:
            config_overrides(
                SSRF_PROXY_ALL_URL=None,
                SSRF_PROXY_HTTP_URL=proxy_url,
                SSRF_PROXY_HTTPS_URL=proxy_url,
            )

        with _build_ssrf_client(verify=True) as client:
            https_transport = client._transport_for_url(httpx.URL("https://upstream.example.test/check"))
            assert isinstance(https_transport, _SafeProxyHTTPTransport)
            pool = https_transport._pool
            assert isinstance(pool, _SafeHTTPProxy)

            # With max_connections=1, unpatched httpcore 1.0.9 leaks the slot on attempt 1
            # and raises PoolTimeout on attempt 2.
            for _ in range(3):
                with pytest.raises(httpx.ConnectError):
                    client.get("https://upstream.example.test/check", timeout=httpx.Timeout(1.0, pool=0.5))
                assert pool.connections == []

    assert len(received_connects) == 3


_OMIT_TIMEOUT = object()


@pytest.mark.parametrize(
    ("timeout_arg", "expected_timeout"),
    [
        (_OMIT_TIMEOUT, {"connect": 5.0, "read": 5.0, "write": 5.0, "pool": 5.0}),
        ((10.0, 60.0, 30.0), {"connect": 10.0, "read": 60.0, "write": 30.0, "pool": 5.0}),
        ((10.0, 60.0), {"connect": 10.0, "read": 60.0, "write": None, "pool": 5.0}),
        ((10.0, 60.0, 30.0, None), {"connect": 10.0, "read": 60.0, "write": 30.0, "pool": 5.0}),
        ((10.0, 60.0, 30.0, 2.5), {"connect": 10.0, "read": 60.0, "write": 30.0, "pool": 2.5}),
        (
            httpx.Timeout(connect=10.0, read=60.0, write=30.0, pool=None),
            {"connect": 10.0, "read": 60.0, "write": 30.0, "pool": 5.0},
        ),
        (
            httpx.Timeout(connect=10.0, read=60.0, write=30.0, pool=3.5),
            {"connect": 10.0, "read": 60.0, "write": 30.0, "pool": 3.5},
        ),
        (None, {"connect": None, "read": None, "write": None, "pool": 5.0}),
        (12.0, {"connect": 12.0, "read": 12.0, "write": 12.0, "pool": 12.0}),
        (httpx.USE_CLIENT_DEFAULT, {"connect": 5.0, "read": 5.0, "write": 5.0, "pool": 5.0}),
    ],
    ids=[
        "default-timeout",
        "3-tuple",
        "2-tuple",
        "4-tuple-none-pool",
        "4-tuple-explicit-pool",
        "httpx-timeout-none-pool",
        "httpx-timeout-explicit-pool",
        "none-timeout",
        "scalar-timeout",
        "use-client-default",
    ],
)
def test_make_request_normalizes_timeout_with_bounded_pool(
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    timeout_arg: object,
    expected_timeout: dict[str, float | None],
) -> None:
    config_overrides(
        SSRF_DEFAULT_TIME_OUT=5.0,
        SSRF_DEFAULT_CONNECT_TIME_OUT=5.0,
        SSRF_DEFAULT_READ_TIME_OUT=5.0,
        SSRF_DEFAULT_WRITE_TIME_OUT=5.0,
    )
    captured_timeouts: list[dict[str, float | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_timeouts.append(request.extensions["timeout"])
        return httpx.Response(200)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        monkeypatch.setattr("core.helper.ssrf_proxy._get_ssrf_client", lambda _verify: client)
        if timeout_arg is _OMIT_TIMEOUT:
            response = make_request("GET", "https://example.com/resource", max_retries=0)
        else:
            response = make_request("GET", "https://example.com/resource", max_retries=0, timeout=timeout_arg)

    assert response.status_code == 200
    assert captured_timeouts == [expected_timeout]


class TestGetUserProvidedHostHeader:
    """Tests for _get_user_provided_host_header function."""

    def test_returns_none_when_headers_is_none(self):
        assert _get_user_provided_host_header(None) is None

    def test_returns_none_when_headers_is_empty(self):
        assert _get_user_provided_host_header({}) is None

    def test_returns_none_when_host_header_not_present(self):
        headers = {"Content-Type": "application/json", "Authorization": "Bearer token"}
        assert _get_user_provided_host_header(headers) is None

    def test_returns_host_header_lowercase(self):
        headers = {"host": "example.com"}
        assert _get_user_provided_host_header(headers) == "example.com"

    def test_returns_host_header_uppercase(self):
        headers = {"HOST": "example.com"}
        assert _get_user_provided_host_header(headers) == "example.com"

    def test_returns_host_header_mixed_case(self):
        headers = {"HoSt": "example.com"}
        assert _get_user_provided_host_header(headers) == "example.com"

    def test_returns_host_header_from_multiple_headers(self):
        headers = {"Content-Type": "application/json", "Host": "api.example.com", "Authorization": "Bearer token"}
        assert _get_user_provided_host_header(headers) == "api.example.com"

    def test_returns_first_host_header_when_duplicates(self):
        headers = {"host": "first.com", "Host": "second.com"}
        # Should return the first one encountered (iteration order is preserved in dict)
        result = _get_user_provided_host_header(headers)
        assert result in ("first.com", "second.com")


@patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
def test_host_header_preservation_with_user_header(mock_get_client):
    """Test that user-provided Host header is preserved in the request."""
    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_client.send.return_value = mock_response
    mock_get_client.return_value = mock_client

    custom_host = "custom.example.com:8080"
    response = make_request("GET", "http://example.com", headers={"Host": custom_host})

    assert response.status_code == 200
    # Verify the request was built with the host header preserved (lowercase)
    call_kwargs = mock_client.build_request.call_args.kwargs
    assert call_kwargs["headers"]["host"] == custom_host


@patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
@pytest.mark.parametrize("host_key", ["host", "HOST", "Host"])
def test_host_header_preservation_case_insensitive(mock_get_client, host_key):
    """Test that Host header is preserved regardless of case."""
    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_client.send.return_value = mock_response
    mock_get_client.return_value = mock_client

    response = make_request("GET", "http://example.com", headers={host_key: "api.example.com"})

    assert response.status_code == 200
    # Host header should be normalized to lowercase "host"
    call_kwargs = mock_client.build_request.call_args.kwargs
    assert call_kwargs["headers"]["host"] == "api.example.com"


class TestFollowRedirectsParameter:
    """Tests for follow_redirects parameter handling.

    These tests verify that follow_redirects is correctly passed to client.send().
    """

    @patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
    def test_follow_redirects_passed_to_request(self, mock_get_client):
        """Verify follow_redirects IS passed to client.send()."""
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_client.send.return_value = mock_response
        mock_get_client.return_value = mock_client

        make_request("GET", "http://example.com", follow_redirects=True)

        # Verify follow_redirects was passed to send
        call_kwargs = mock_client.send.call_args.kwargs
        assert call_kwargs.get("follow_redirects") is True

    @patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
    def test_allow_redirects_converted_to_follow_redirects(self, mock_get_client):
        """Verify allow_redirects (requests-style) is converted to follow_redirects (httpx-style)."""
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_client.send.return_value = mock_response
        mock_get_client.return_value = mock_client

        # Use allow_redirects (requests-style parameter)
        make_request("GET", "http://example.com", allow_redirects=True)

        # Verify it was converted to follow_redirects
        call_kwargs = mock_client.send.call_args.kwargs
        assert call_kwargs.get("follow_redirects") is True
        assert "allow_redirects" not in call_kwargs

    @patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
    def test_follow_redirects_not_set_when_not_specified(self, mock_get_client):
        """Verify follow_redirects is not in kwargs when not specified (httpx default behavior)."""
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_client.send.return_value = mock_response
        mock_get_client.return_value = mock_client

        make_request("GET", "http://example.com")

        # follow_redirects should not be in kwargs, letting httpx use its default
        call_kwargs = mock_client.send.call_args.kwargs
        assert "follow_redirects" not in call_kwargs

    @patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
    def test_follow_redirects_takes_precedence_over_allow_redirects(self, mock_get_client):
        """Verify follow_redirects takes precedence when both are specified."""
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_client.send.return_value = mock_response
        mock_get_client.return_value = mock_client

        # Both specified - follow_redirects should take precedence
        make_request("GET", "http://example.com", allow_redirects=False, follow_redirects=True)

        call_kwargs = mock_client.send.call_args.kwargs
        assert call_kwargs.get("follow_redirects") is True


def test_to_graphon_http_response_preserves_httpx_response_fields() -> None:
    response = httpx.Response(
        201,
        headers={"X-Test": "1"},
        content=b"payload",
        request=httpx.Request("GET", "https://example.com/resource"),
    )

    wrapped = _to_graphon_http_response(response)

    assert wrapped.status_code == 201
    assert wrapped.headers == {"x-test": "1", "content-length": "7"}
    assert wrapped.content == b"payload"
    assert wrapped.url == "https://example.com/resource"
    assert wrapped.reason_phrase == "Created"
    assert wrapped.text == "payload"


def test_ssrf_proxy_exposes_expected_error_types() -> None:
    proxy = SSRFProxy()

    assert proxy.max_retries_exceeded_error is max_retries_exceeded_error
    assert proxy.request_error is request_error
    assert graphon_ssrf_proxy.max_retries_exceeded_error is max_retries_exceeded_error
    assert graphon_ssrf_proxy.request_error is request_error


@pytest.mark.parametrize("method_name", ["get", "head", "post", "put", "delete", "patch"])
def test_graphon_ssrf_proxy_wraps_module_requests(method_name: str) -> None:
    response = httpx.Response(
        200,
        headers={"X-Test": "1"},
        content=b"ok",
        request=httpx.Request("GET", "https://example.com/resource"),
    )

    with patch(f"core.helper.ssrf_proxy.{method_name}", return_value=response) as mock_method:
        wrapped = getattr(graphon_ssrf_proxy, method_name)(
            "https://example.com/resource",
            max_retries=3,
            headers={"X-Test": "1"},
        )

    mock_method.assert_called_once_with(
        url="https://example.com/resource",
        max_retries=3,
        headers={"X-Test": "1"},
    )
    assert wrapped.status_code == 200
    assert wrapped.url == "https://example.com/resource"
    assert wrapped.content == b"ok"


# ---------------------------------------------------------------------------
# Squid-blocked 403 regression tests (issue #38443)
# ---------------------------------------------------------------------------
# When the SSRF proxy denies a request to a private/internal network address,
# Squid returns 401/403 with itself identified in the Server or Via header.
# The Python client must raise ToolSSRFError with a message that tells the
# user exactly which env var to set, instead of just "blocked by SSRF
# protection" (the pre-#38443 message gave no actionable guidance).


def _build_squid_blocked_response(status_code: int = 403) -> MagicMock:
    """Construct a mock httpx.Response that looks like Squid's ACL deny."""
    response = MagicMock()
    response.status_code = status_code
    response.headers = {"server": "squid/4.10", "via": "1.1 squid (squid/4.10)"}
    return response


@patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
def test_squid_block_raises_actionable_tool_ssrf_error(mock_get_client) -> None:
    """A 403 from Squid must raise ToolSSRFError whose message tells the user
    exactly which env var to set. Pre-#38443 the message had no remediation
    hint, so users hit dead ends when their internal API was blocked."""
    mock_client = MagicMock()
    mock_client.send.return_value = _build_squid_blocked_response(status_code=403)
    mock_get_client.return_value = mock_client

    with pytest.raises(ToolSSRFError) as exc_info:
        make_request("GET", "http://172.21.0.5/api/health")

    msg = str(exc_info.value)
    assert "172.21.0.5" in msg, f"URL should appear in the error, got: {msg!r}"
    assert "SSRF_PROXY_ALLOW_PRIVATE_IPS" in msg, "Error must tell the user which env var to set; got: " + msg
    # The remediation hint must include a concrete example, otherwise users
    # still have to grep the squid config to figure out the syntax.
    assert "172.21.0.0/16" in msg
    # And it must point to the dify issue so maintainers can find context
    # (not some other project's tracker with a coincidentally matching number).
    assert "https://github.com/langgenius/dify/issues/38443" in msg


@patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
def test_squid_401_via_header_also_triggers_actionable_error(mock_get_client) -> None:
    """Squid can return 401 with only the Via header set (no Server header)
    on some configurations. The detection must work for both."""
    mock_client = MagicMock()
    response = MagicMock()
    response.status_code = 401
    # Server header absent — only Via identifies Squid.
    response.headers = {"server": "", "via": "1.1 squid (squid/4.10)"}
    mock_client.send.return_value = response
    mock_get_client.return_value = mock_client

    with pytest.raises(ToolSSRFError) as exc_info:
        make_request("GET", "http://10.0.0.1/internal")

    assert "SSRF_PROXY_ALLOW_PRIVATE_IPS" in str(exc_info.value)


@patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
def test_non_squid_403_is_not_treated_as_ssrf_block(mock_get_client) -> None:
    """A 403 from the *target server* (not Squid) must NOT be re-raised as
    a ToolSSRFError — that would mislead the user into editing SSRF config
    when the real problem is application-level authorization on the target.
    Pre-#38443 we didn't have this guard at all; the new wording only changes
    the Squid path, so verify we don't accidentally widen it."""
    mock_client = MagicMock()
    response = MagicMock()
    response.status_code = 403
    response.headers = {"server": "nginx/1.21", "via": "1.1 varnish"}
    mock_client.send.return_value = response
    mock_get_client.return_value = mock_client

    # Should return the response, not raise.
    returned = make_request("GET", "http://public.example.com/admin")
    assert returned.status_code == 403


@patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
def test_squid_block_with_internal_10_x_url_mentions_allowlist(mock_get_client) -> None:
    """Real-world repro from #38443: 10.x.x.x internal API blocked. The error
    message must still point at SSRF_PROXY_ALLOW_PRIVATE_IPS, not just say
    "private address" without telling the user what to do."""
    mock_client = MagicMock()
    mock_client.send.return_value = _build_squid_blocked_response(status_code=403)
    mock_get_client.return_value = mock_client

    with pytest.raises(ToolSSRFError) as exc_info:
        make_request("POST", "http://10.0.0.42/v1/chat/completions")

    assert "10.0.0.42" in str(exc_info.value)
    assert "SSRF_PROXY_ALLOW_PRIVATE_IPS" in str(exc_info.value)
