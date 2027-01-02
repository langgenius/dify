import gzip
import socket
import ssl
import threading
from collections.abc import Callable, Generator, Iterable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from typing import Unpack, override
from unittest.mock import Mock, patch

import httpcore
import httpx
import pytest
from typing_extensions import TypedDict

from core.helper.ssrf_proxy import (
    BACKOFF_FACTOR,
    SSRF_DEFAULT_MAX_RETRIES,
    ResponseTooLargeError,
    SSRFProxy,
    UnsupportedResponseEncodingError,
    _build_ssrf_client,
    _get_user_provided_host_header,
    _SafeHTTPProxy,
    _SafeProxyHTTPTransport,
    _SendScopedCookieJar,
    _SSRFValidatingHTTPTransport,
    _SSRFValidatingNetworkBackend,
    _to_graphon_http_response,
    buffer_response,
    graphon_ssrf_proxy,
    make_request,
    max_retries_exceeded_error,
    request_error,
    validate_ssrf_url,
)
from core.tools.errors import ToolSSRFError


class _SendOptions(TypedDict, total=False, closed=True):
    stream: bool
    follow_redirects: bool
    auth: httpx.Auth | tuple[str, str] | Callable[[httpx.Request], httpx.Request] | None


type _ClientFactory = Callable[[httpx.Response], tuple[httpx.Client, list[_SendOptions]]]


@dataclass
class _RetryClock:
    """Supply the sleep operation used by the proxy during a test."""

    sleep: Callable[[float], None]


@pytest.fixture
def retry_sleep_calls(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Record retry delays without waiting and restore the proxy's clock after the test."""
    sleep_calls: list[float] = []
    # Patch the proxy's module binding so background threads keep the real time.sleep.
    monkeypatch.setattr("core.helper.ssrf_proxy.time", _RetryClock(sleep_calls.append))
    return sleep_calls


@pytest.fixture
def client_factory(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[_ClientFactory]:
    with ExitStack() as stack:

        def create_client(response: httpx.Response) -> tuple[httpx.Client, list[_SendOptions]]:
            client = stack.enter_context(httpx.Client(transport=httpx.MockTransport(lambda _request: response)))
            send = client.send
            calls: list[_SendOptions] = []

            def record_send(request: httpx.Request, **kwargs: Unpack[_SendOptions]) -> httpx.Response:
                calls.append(kwargs)
                return send(request, **kwargs)

            monkeypatch.setattr(client, "send", record_send)
            return client, calls

        yield create_client


@patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
def test_successful_request(mock_get_client: Mock, client_factory: _ClientFactory) -> None:
    mock_response = httpx.Response(200)
    mock_client, send_calls = client_factory(mock_response)
    mock_get_client.return_value = mock_client

    response = make_request("GET", "http://example.com")
    assert response.status_code == 200
    assert response.request.method == "GET"
    assert str(response.request.url) == "http://example.com"
    assert len(send_calls) == 1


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
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            stream=httpx.ByteStream(b"event: delta\ndata: first\n\n"),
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
def test_retry_exceed_max_retries(
    mock_get_client: Mock, client_factory: _ClientFactory, retry_sleep_calls: list[float]
) -> None:
    mock_response = httpx.Response(500)
    mock_client, send_calls = client_factory(mock_response)
    mock_get_client.return_value = mock_client

    with pytest.raises(Exception, match="Reached maximum retries \\(2\\) for URL http://example\\.com") as e:
        make_request("GET", "http://example.com", max_retries=SSRF_DEFAULT_MAX_RETRIES - 1)
    assert str(e.value) == f"Reached maximum retries ({SSRF_DEFAULT_MAX_RETRIES - 1}) for URL http://example.com"
    assert len(send_calls) == SSRF_DEFAULT_MAX_RETRIES
    assert retry_sleep_calls == [BACKOFF_FACTOR * 2**attempt for attempt in range(SSRF_DEFAULT_MAX_RETRIES - 1)]


def test_retry_exhaustion_preserves_the_last_request_error(
    retry_sleep_calls: list[float], caplog: pytest.LogCaptureFixture
) -> None:
    request_errors: list[httpx.ConnectError] = []

    def fail_request(request: httpx.Request) -> httpx.Response:
        error = httpx.ConnectError("host lookup failed", request=request)
        request_errors.append(error)
        raise error

    transport = httpx.MockTransport(fail_request)
    with (
        httpx.Client(transport=transport) as client,
        patch("core.helper.ssrf_proxy._get_ssrf_client", return_value=client),
        pytest.raises(max_retries_exceeded_error) as exc_info,
    ):
        make_request("GET", "http://missing.example.test", max_retries=1)

    assert len(request_errors) == 2
    assert exc_info.value.__cause__ is request_errors[-1]
    assert retry_sleep_calls == [BACKOFF_FACTOR]
    warnings = [record.getMessage() for record in caplog.records if record.name == "core.helper.ssrf_proxy"]
    assert warnings == [
        "HTTP request failed on attempt 1: ConnectError",
        "HTTP request failed on attempt 2: ConnectError",
    ]


@pytest.mark.usefixtures("retry_sleep_calls")
@patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
def test_retry_exhaustion_keeps_the_last_status(
    mock_get_client: Mock, client_factory: _ClientFactory, caplog: pytest.LogCaptureFixture
) -> None:
    mock_response = httpx.Response(503)
    mock_client, send_calls = client_factory(mock_response)
    mock_get_client.return_value = mock_client

    with pytest.raises(max_retries_exceeded_error) as exc_info:
        make_request("GET", "http://example.com", max_retries=2)

    assert exc_info.value.status_code == 503
    assert len(send_calls) == 3
    warnings = [record.getMessage() for record in caplog.records if record.name == "core.helper.ssrf_proxy"]
    assert warnings == ["HTTP request received retryable status code 503"] * len(send_calls)


@pytest.mark.usefixtures("retry_sleep_calls")
@patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
def test_retry_exhaustion_without_a_response_keeps_no_status(mock_get_client: Mock) -> None:
    sends = 0

    def refuse(request: httpx.Request) -> httpx.Response:
        nonlocal sends
        sends += 1
        raise httpx.ConnectError("connection refused", request=request)

    with httpx.Client(transport=httpx.MockTransport(refuse)) as client:
        mock_get_client.return_value = client
        with pytest.raises(max_retries_exceeded_error) as exc_info:
            make_request("GET", "http://example.com", max_retries=2)

    assert exc_info.value.status_code is None
    assert sends == 3


@pytest.mark.usefixtures("retry_sleep_calls")
@patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
def test_retry_then_success_returns_the_later_response(mock_get_client: Mock) -> None:
    responses = iter([httpx.Response(503), httpx.Response(200, content=b"ok")])
    sends = 0

    def answer(_request: httpx.Request) -> httpx.Response:
        nonlocal sends
        sends += 1
        return next(responses)

    with httpx.Client(transport=httpx.MockTransport(answer)) as client:
        mock_get_client.return_value = client
        response = make_request("GET", "http://example.com", max_retries=2)

    assert response.status_code == 200
    assert response.content == b"ok"
    assert sends == 2


@patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
def test_force_list_response_returns_when_retries_disabled(
    mock_get_client: Mock, client_factory: _ClientFactory
) -> None:
    mock_response = httpx.Response(500)
    mock_client, send_calls = client_factory(mock_response)
    mock_get_client.return_value = mock_client

    response = make_request("GET", "http://example.com", max_retries=0)

    assert response is mock_response
    assert len(send_calls) == 1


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


@pytest.mark.parametrize(
    "proxy_config",
    [
        {"SSRF_PROXY_ALL_URL": "http://proxy.example.com:3128"},
        {
            "SSRF_PROXY_ALL_URL": None,
            "SSRF_PROXY_HTTP_URL": "http://proxy.example.com:8080",
            "SSRF_PROXY_HTTPS_URL": "http://proxy.example.com:8443",
        },
        {"SSRF_PROXY_ALL_URL": None, "SSRF_PROXY_HTTP_URL": None, "SSRF_PROXY_HTTPS_URL": None},
    ],
    ids=["all-proxy", "scheme-proxies", "direct"],
)
def test_build_ssrf_client_scopes_cookie_jar_to_one_send(
    config_overrides: Callable[..., None],
    proxy_config: dict[str, str | None],
) -> None:
    config_overrides(**proxy_config)

    with _build_ssrf_client(verify=True) as client:
        assert isinstance(client.cookies.jar, _SendScopedCookieJar)


@pytest.fixture
def vendor_requests(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[httpx.Request]]:
    """Route requests to a vendor whose ``/login`` sets a session cookie and redirects to ``/home``."""
    received: list[httpx.Request] = []

    def vendor(request: httpx.Request) -> httpx.Response:
        received.append(request)
        if request.url.path == "/login":
            return httpx.Response(302, headers={"Set-Cookie": "session=tenant-a; Path=/", "Location": "/home"})
        return httpx.Response(200)

    with httpx.Client(transport=httpx.MockTransport(vendor), cookies=_SendScopedCookieJar()) as client:
        monkeypatch.setattr("core.helper.ssrf_proxy._get_ssrf_client", lambda _verify: client)
        yield received


def test_response_cookies_are_not_sent_on_later_requests(vendor_requests: list[httpx.Request]) -> None:
    login = make_request("GET", "https://vendor.example.com/login", max_retries=0)
    make_request("GET", "https://vendor.example.com/data", max_retries=0)

    assert login.cookies["session"] == "tenant-a"
    assert "cookie" not in vendor_requests[-1].headers


def test_redirect_hops_send_cookies_set_by_earlier_hops_of_the_same_request(
    vendor_requests: list[httpx.Request],
) -> None:
    response = make_request("GET", "https://vendor.example.com/login", max_retries=0, follow_redirects=True)
    make_request("GET", "https://vendor.example.com/data", max_retries=0)

    assert response.status_code == 200
    assert [request.url.path for request in vendor_requests] == ["/login", "/home", "/data"]
    assert vendor_requests[1].headers["cookie"] == "session=tenant-a"
    assert "cookie" not in vendor_requests[2].headers


def test_explicitly_passed_cookies_are_sent(vendor_requests: list[httpx.Request]) -> None:
    make_request("GET", "https://vendor.example.com/login", max_retries=0)
    make_request("GET", "https://vendor.example.com/data", max_retries=0, headers={"Cookie": "session=from-header"})
    make_request("GET", "https://vendor.example.com/data", max_retries=0, cookies={"session": "from-argument"})

    assert [request.headers["cookie"] for request in vendor_requests[1:]] == [
        "session=from-header",
        "session=from-argument",
    ]


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        (None, None),
        ({}, None),
        ({"Content-Type": "application/json", "Authorization": "Bearer token"}, None),
        ({"host": "example.com"}, "example.com"),
        ({"HOST": "example.com"}, "example.com"),
        ({"HoSt": "example.com"}, "example.com"),
        (
            {"Content-Type": "application/json", "Host": "api.example.com", "Authorization": "Bearer token"},
            "api.example.com",
        ),
        ({"host": "first.com", "Host": "second.com"}, "first.com"),
    ],
)
def test_get_user_provided_host_header(headers: dict[str, str] | None, expected: str | None) -> None:
    assert _get_user_provided_host_header(headers) == expected


@patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
@pytest.mark.parametrize(
    ("host_key", "host"),
    [
        ("Host", "custom.example.com:8080"),
        ("host", "api.example.com"),
        ("HOST", "api.example.com"),
        ("Host", "api.example.com"),
    ],
)
def test_host_header_is_preserved_in_any_case(
    mock_get_client: Mock, client_factory: _ClientFactory, host_key: str, host: str
) -> None:
    mock_client, _ = client_factory(httpx.Response(200))
    mock_get_client.return_value = mock_client

    response = make_request("GET", "http://example.com", headers={host_key: host})

    assert response.status_code == 200
    assert response.request.headers["host"] == host


@patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ({"follow_redirects": True}, {"follow_redirects": True}),
        ({"allow_redirects": True}, {"follow_redirects": True}),
        ({"allow_redirects": False}, {"follow_redirects": False}),
        ({"allow_redirects": False, "follow_redirects": True}, {"follow_redirects": True}),
        # Leave the choice to httpx when the caller does not make one.
        ({}, {}),
    ],
)
def test_redirect_options_are_passed_to_send(
    mock_get_client: Mock, client_factory: _ClientFactory, options: dict[str, bool], expected: dict[str, bool]
) -> None:
    mock_client, send_calls = client_factory(httpx.Response(200))
    mock_get_client.return_value = mock_client

    make_request("GET", "http://example.com", **options)

    assert send_calls == [expected]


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
# Squid-blocked 403 regression tests (issues #38443, #44785)
# ---------------------------------------------------------------------------
# When the SSRF proxy denies a request to a private/internal network address,
# Squid returns 401/403 with explicit Server or X-Squid-Error denial headers.
# The Python client must raise ToolSSRFError with a message that tells the
# user exactly which env var to set, instead of just "blocked by SSRF
# protection" (the pre-#38443 message gave no actionable guidance).
#
# The Via header alone is not proof of a denial: Squid appends it to every
# proxied response, so Squid-based CDNs (e.g. Aliyun CDN) send
# `Via: ... (squid/...)` on the upstream's own 401/403 responses too
# (issue #44785). Server is optional, so Via alone remains ambiguous even
# when the origin does not identify itself.


@patch("core.helper.ssrf_proxy._get_ssrf_client", autospec=True)
@pytest.mark.parametrize("stream_response", [False, True])
@pytest.mark.parametrize(
    ("status_code", "headers", "body", "method", "url"),
    [
        (
            403,
            {"server": "squid/4.10", "via": "1.1 squid (squid/4.10)"},
            b"",
            "GET",
            "http://172.21.0.5/api/health",
        ),
        (
            403,
            {"server": "squid/4.10", "via": "1.1 squid (squid/4.10)"},
            b"",
            "POST",
            "http://10.0.0.42/v1/chat/completions",
        ),
        (401, {"server": "squid/4.10", "via": "1.1 squid (squid/4.10)"}, b"", "GET", "http://10.0.0.1/internal"),
        # Squid does not always set a Server header; X-Squid-Error alone also proves the denial.
        (
            401,
            {"x-squid-error": "ERR_ACCESS_DENIED 0", "via": "1.1 squid (squid/4.10)"},
            b"Access denied",
            "GET",
            "http://10.0.0.1/internal",
        ),
        (403, {"Via": "squid", "X-Squid-Error": "ERR_ACCESS_DENIED 0"}, b"", "GET", "http://127.0.0.1/next"),
    ],
    ids=["403-server", "403-server-post", "401-server", "401-squid-error", "403-squid-error"],
)
def test_squid_denial_raises_actionable_error_and_closes_response(
    mock_get_client: Mock,
    client_factory: _ClientFactory,
    status_code: int,
    headers: dict[str, str],
    body: bytes,
    method: str,
    url: str,
    stream_response: bool,
) -> None:
    """The message names the blocked URL, the env var to set with an example value, and the Dify issue."""
    response = httpx.Response(status_code, headers=headers, stream=httpx.ByteStream(body))
    mock_client, _ = client_factory(response)
    mock_get_client.return_value = mock_client

    with pytest.raises(ToolSSRFError) as exc_info:
        make_request(method, url, stream_response=stream_response)

    assert str(exc_info.value) == (
        f"Access to '{url}' was blocked by SSRF protection "
        "(e.g. SSRF_PROXY_ALLOW_PRIVATE_IPS=172.21.0.0/16 to allow 172.21.0.0/16). "
        "The URL resolves to a private, loopback, link-local, or otherwise non-public network address. "
        "See https://github.com/langgenius/dify/issues/38443."
    )
    assert response.is_closed


@pytest.mark.parametrize("stream_response", [False, True])
@pytest.mark.parametrize(
    ("status_code", "headers", "body", "url"),
    [
        *(
            (
                status_code,
                {"Via": "1.1 cdn (squid/6.13)", "WWW-Authenticate": 'Bearer error="invalid_token"', **server},
                b"Upstream authorization failed",
                "https://api.example.com/private",
            )
            for status_code in (401, 403)
            for server in (dict[str, str](), {"Server": ""})
        ),
        (
            403,
            {"server": "AliyunOSS", "via": "1.1 cdn-node (squid/6.13)", "x-oss-err": "<Code>AccessDenied</Code>"},
            b"Request has expired",
            "http://bucket.oss-cn-hangzhou.aliyuncs.com/object?Expires=1",
        ),
        (
            401,
            {"server": "nginx/1.25", "via": "1.1 edge (squid/6.13)"},
            b"",
            "https://api.example.com/private",
        ),
        # No Squid on the way at all: application-level authorization on the target.
        (403, {"server": "nginx/1.21", "via": "1.1 varnish"}, b"", "http://public.example.com/admin"),
    ],
)
def test_upstream_authorization_error_is_returned(
    monkeypatch: pytest.MonkeyPatch,
    client_factory: _ClientFactory,
    status_code: int,
    headers: dict[str, str],
    body: bytes,
    url: str,
    stream_response: bool,
) -> None:
    """A 401/403 without an explicit Squid denial marker belongs to the caller, with headers and body intact."""
    response = httpx.Response(status_code, headers=headers, stream=httpx.ByteStream(body))
    client, _ = client_factory(response)
    monkeypatch.setattr("core.helper.ssrf_proxy._get_ssrf_client", lambda _verify: client)

    returned = make_request("GET", url, stream_response=stream_response)

    try:
        assert returned is response
        assert returned.status_code == status_code
        assert returned.headers == httpx.Headers(headers)
        if stream_response:
            assert not returned.is_closed
        assert returned.read() == body
    finally:
        returned.close()


# ---------------------------------------------------------------------------
# Application-layer SSRF IP validation (issue #38064)
# ---------------------------------------------------------------------------


def _fake_addrinfo(*ips: str) -> list[tuple[int, int, int, str, tuple[object, ...]]]:
    """Build synthetic socket.getaddrinfo tuples for offline SSRF validation tests."""
    records: list[tuple[int, int, int, str, tuple[object, ...]]] = []
    for ip in ips:
        if ":" in ip:
            records.append((socket.AF_INET6, socket.SOCK_STREAM, 6, "", (ip, 0, 0, 0)))
        else:
            records.append((socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0)))
    return records


@pytest.mark.parametrize(
    "proxy_config",
    [
        {"SSRF_PROXY_ALL_URL": None, "SSRF_PROXY_HTTP_URL": None, "SSRF_PROXY_HTTPS_URL": None},
        {
            "SSRF_PROXY_ALL_URL": None,
            "SSRF_PROXY_HTTP_URL": "http://proxy.example.test:3128",
            "SSRF_PROXY_HTTPS_URL": None,
        },
    ],
    ids=["no-proxy", "partial-http-only-proxy"],
)
def test_build_ssrf_client_direct_mode_uses_validating_transport(
    config_overrides: Callable[..., None],
    proxy_config: dict[str, str | None],
) -> None:
    config_overrides(**proxy_config)

    with _build_ssrf_client(verify=True) as client:
        assert isinstance(client._transport, _SSRFValidatingHTTPTransport)


@pytest.mark.parametrize(
    "blocked_url",
    [
        "http://127.0.0.1/admin",
        "http://10.0.0.1/internal",
        "http://172.16.0.5/internal",
        "http://192.168.1.10/router",
        "http://169.254.169.254/latest/meta-data/",
        "http://100.64.0.1/cgnat",
        "http://0.0.0.0/",
        "http://224.0.0.1/",
        "http://[::1]/",
        "http://[fe80::1]/",
        "http://[fe80::1%25eth0]/",
        "http://[fc00::1]/",
        "http://[fd00:ec2::254]/latest/meta-data/",
        "http://[::ffff:127.0.0.1]/",
        "http://[::ffff:169.254.169.254]/latest/meta-data/",
        "http://[::ffff:10.0.0.1]/",
        "file:///etc/passwd",
        "ftp://example.com/file",
    ],
)
def test_validate_ssrf_url_blocks_non_public_literals_and_schemes(
    config_overrides: Callable[..., None],
    blocked_url: str,
) -> None:
    config_overrides(SSRF_PROXY_ALLOW_PRIVATE_IPS=None, SSRF_PROXY_ALLOW_PRIVATE_DOMAINS=None)

    with pytest.raises(ToolSSRFError):
        validate_ssrf_url(blocked_url)


@pytest.mark.parametrize(
    ("resolved_ips", "should_allow"),
    [
        (["93.184.216.34"], True),
        (["2606:4700:4700::1111"], True),
        (["::ffff:93.184.216.34"], True),
        (["127.0.0.1"], False),
        (["169.254.169.254"], False),
        (["::ffff:169.254.169.254"], False),
        (["93.184.216.34", "10.0.0.5"], False),
        (["2606:4700:4700::1111", "fd00:ec2::254"], False),
    ],
    ids=[
        "public-ipv4",
        "public-ipv6",
        "ipv4-mapped-public",
        "loopback-dns",
        "metadata-dns",
        "ipv4-mapped-metadata-dns",
        "mixed-public-and-rfc1918",
        "mixed-public-and-ipv6-imds",
    ],
)
def test_validate_ssrf_url_checks_all_dns_resolved_addresses(
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    resolved_ips: list[str],
    should_allow: bool,
) -> None:
    config_overrides(SSRF_PROXY_ALLOW_PRIVATE_IPS=None, SSRF_PROXY_ALLOW_PRIVATE_DOMAINS=None)
    monkeypatch.setattr("core.helper.ssrf_proxy.socket.getaddrinfo", lambda *_a, **_kw: _fake_addrinfo(*resolved_ips))

    if should_allow:
        validate_ssrf_url("https://target.example.test/resource")
    else:
        with pytest.raises(ToolSSRFError, match="SSRF_PROXY_ALLOW_PRIVATE_IPS"):
            validate_ssrf_url("https://target.example.test/resource")


def test_validate_ssrf_url_respects_ip_and_domain_allowlists(
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_overrides(
        SSRF_PROXY_ALLOW_PRIVATE_IPS="172.21.0.0/16, 10.0.0.5, invalid-cidr",
        SSRF_PROXY_ALLOW_PRIVATE_DOMAINS="internal_api, .corp.local",
    )
    monkeypatch.setattr(
        "core.helper.ssrf_proxy.socket.getaddrinfo",
        lambda host, *_a, **_kw: _fake_addrinfo("127.0.0.1") if "corp" in host else _fake_addrinfo("172.21.4.9"),
    )

    validate_ssrf_url("http://172.21.0.5/health")
    validate_ssrf_url("http://[::ffff:172.21.0.5]/health")
    validate_ssrf_url("http://10.0.0.5/api")
    validate_ssrf_url("http://svc.example.test/api")
    validate_ssrf_url("http://internal_api/v1")
    validate_ssrf_url("http://api.corp.local./v1")
    validate_ssrf_url("http://corp.local/v1")

    with pytest.raises(ToolSSRFError):
        validate_ssrf_url("http://10.0.0.6/api")
    with pytest.raises(ToolSSRFError):
        validate_ssrf_url("http://evilcorp.local/v1")


def test_validate_ssrf_url_resolves_idna_punycode_and_redacts_credentials(
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_overrides(SSRF_PROXY_ALLOW_PRIVATE_IPS=None, SSRF_PROXY_ALLOW_PRIVATE_DOMAINS=None)
    queried_hosts: list[str] = []

    def fake_getaddrinfo(
        host: str, *_args: object, **_kwargs: object
    ) -> list[tuple[int, int, int, str, tuple[object, ...]]]:
        queried_hosts.append(host)
        return _fake_addrinfo("127.0.0.1")

    monkeypatch.setattr("core.helper.ssrf_proxy.socket.getaddrinfo", fake_getaddrinfo)

    with pytest.raises(ToolSSRFError) as exc_info:
        validate_ssrf_url("https://user:secret@exämple.com/private?token=topsecret")

    assert queried_hosts == ["xn--exmple-cua.com"]
    assert "xn--exmple-cua.com" in str(exc_info.value)
    assert "secret" not in str(exc_info.value)
    assert "topsecret" not in str(exc_info.value)


class _ScriptedDirectStream(httpcore.NetworkStream):
    """Minimal in-memory HTTP/1.1 stream for offline direct-transport redirect/pinning tests."""

    def __init__(self, raw_response: bytes) -> None:
        self._buffer = bytearray(raw_response)
        self.closed = False

    @override
    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        chunk = bytes(self._buffer[:max_bytes])
        del self._buffer[:max_bytes]
        return chunk

    @override
    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        return None

    @override
    def close(self) -> None:
        self.closed = True

    @override
    def get_extra_info(self, info: str) -> object:
        return None


def test_direct_ssrf_backend_pins_validated_ip_and_blocks_redirect_to_metadata(
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_overrides(
        SSRF_PROXY_ALL_URL=None,
        SSRF_PROXY_HTTP_URL=None,
        SSRF_PROXY_HTTPS_URL=None,
        SSRF_PROXY_ALLOW_PRIVATE_IPS=None,
        SSRF_PROXY_ALLOW_PRIVATE_DOMAINS=None,
    )
    for env_key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(env_key, raising=False)

    dns_calls: list[str] = []
    dialed_targets: list[tuple[str, int]] = []

    def fake_getaddrinfo(
        host: str, *_args: object, **_kwargs: object
    ) -> list[tuple[int, int, int, str, tuple[object, ...]]]:
        dns_calls.append(host)
        return _fake_addrinfo("93.184.216.34")

    def fake_super_connect_tcp(
        _self: httpcore.SyncBackend,
        host: str,
        port: int,
        **_kwargs: object,
    ) -> httpcore.NetworkStream:
        dialed_targets.append((host, port))
        return _ScriptedDirectStream(
            b"HTTP/1.1 302 Found\r\n"
            b"Location: http://169.254.169.254/latest/meta-data/\r\n"
            b"Content-Length: 0\r\n"
            b"Connection: close\r\n\r\n"
        )

    monkeypatch.setattr("core.helper.ssrf_proxy.socket.getaddrinfo", fake_getaddrinfo)
    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", fake_super_connect_tcp)

    with _build_ssrf_client(verify=True) as client:
        monkeypatch.setattr("core.helper.ssrf_proxy._get_ssrf_client", lambda _verify: client)
        with pytest.raises(ToolSSRFError, match=r"169\.254\.169\.254"):
            make_request("GET", "http://public.example.test/redirect", max_retries=0, follow_redirects=True)

    # DNS resolved only once for the public host; TCP connected to the pinned IP, never to metadata.
    assert dns_calls == ["public.example.test"]
    assert dialed_targets == [("93.184.216.34", 80)]


def test_direct_ssrf_backend_falls_back_across_multiple_validated_ips(
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_overrides(SSRF_PROXY_ALLOW_PRIVATE_IPS=None, SSRF_PROXY_ALLOW_PRIVATE_DOMAINS=None)
    dialed_hosts: list[str] = []
    expected_stream = _ScriptedDirectStream(b"")

    def fake_super_connect_tcp(
        _self: httpcore.SyncBackend,
        host: str,
        **_kwargs: object,
    ) -> httpcore.NetworkStream:
        dialed_hosts.append(host)
        if host == "2606:4700:4700::1111":
            raise httpcore.ConnectError("IPv6 unreachable")
        return expected_stream

    monkeypatch.setattr(
        "core.helper.ssrf_proxy.socket.getaddrinfo",
        lambda *_a, **_kw: _fake_addrinfo("2606:4700:4700::1111", "93.184.216.34"),
    )
    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", fake_super_connect_tcp)

    backend = _SSRFValidatingNetworkBackend()
    stream = backend.connect_tcp("dualstack.example.test", 443)

    assert stream is expected_stream
    assert dialed_hosts == ["2606:4700:4700::1111", "93.184.216.34"]


def test_direct_ssrf_transport_converts_dns_failure_to_connect_error(
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_overrides(
        SSRF_PROXY_ALL_URL=None,
        SSRF_PROXY_HTTP_URL=None,
        SSRF_PROXY_HTTPS_URL=None,
        SSRF_PROXY_ALLOW_PRIVATE_IPS=None,
        SSRF_PROXY_ALLOW_PRIVATE_DOMAINS=None,
    )
    for env_key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(env_key, raising=False)

    def fail_dns(*_args: object, **_kwargs: object) -> list[object]:
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monkeypatch.setattr("core.helper.ssrf_proxy.socket.getaddrinfo", fail_dns)
    monkeypatch.setattr(
        httpcore.SyncBackend,
        "connect_tcp",
        lambda *_a, **_kw: pytest.fail("must not connect when DNS resolution fails"),
    )

    with _build_ssrf_client(verify=True) as client:
        monkeypatch.setattr("core.helper.ssrf_proxy._get_ssrf_client", lambda _verify: client)
        with pytest.raises(httpx.ConnectError, match=r"nonexistent\.invalid"):
            make_request("GET", "http://nonexistent.invalid/path", max_retries=0)


def test_direct_ssrf_client_preserves_env_proxies_and_validates_unproxied_fallbacks(
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_overrides(SSRF_PROXY_ALL_URL=None, SSRF_PROXY_HTTP_URL=None, SSRF_PROXY_HTTPS_URL=None)
    monkeypatch.setenv("HTTP_PROXY", "http://env-proxy.example.test:8080")
    monkeypatch.delenv("HTTPS_PROXY", raising=False)
    monkeypatch.delenv("ALL_PROXY", raising=False)
    monkeypatch.setenv("NO_PROXY", "direct-only.example.test")

    with _build_ssrf_client(verify=True) as client:
        http_transport = client._transport_for_url(httpx.URL("http://public.example.test/"))
        https_transport = client._transport_for_url(httpx.URL("https://public.example.test/"))
        no_proxy_transport = client._transport_for_url(httpx.URL("http://direct-only.example.test/"))

        assert not isinstance(http_transport, _SSRFValidatingHTTPTransport)
        assert isinstance(https_transport, _SSRFValidatingHTTPTransport)
        assert isinstance(no_proxy_transport, _SSRFValidatingHTTPTransport)


def test_configured_egress_proxy_skips_local_dns_validation(
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_overrides(
        SSRF_PROXY_ALL_URL="http://proxy.example.test:3128",
        SSRF_PROXY_HTTP_URL=None,
        SSRF_PROXY_HTTPS_URL=None,
    )
    monkeypatch.setattr(
        "core.helper.ssrf_proxy.socket.getaddrinfo",
        lambda *_a, **_kw: pytest.fail("local DNS must not run when an egress proxy is configured"),
    )

    with _build_ssrf_client(verify=True) as client:
        assert isinstance(client._transport, _SafeProxyHTTPTransport)
