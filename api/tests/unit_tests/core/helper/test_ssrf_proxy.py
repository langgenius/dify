import gzip
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass
from typing import Unpack
from unittest.mock import ANY, Mock, call, patch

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
    _SendScopedCookieJar,
    _to_graphon_http_response,
    buffer_response,
    graphon_ssrf_proxy,
    make_request,
    max_retries_exceeded_error,
    request_error,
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


def test_build_ssrf_client_passes_ssl_verify_to_proxy_mount_transports(
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(
        SSRF_PROXY_ALL_URL=None,
        SSRF_PROXY_HTTP_URL="http://proxy.example.com:8080",
        SSRF_PROXY_HTTPS_URL="http://proxy.example.com:8443",
    )
    http_transport = httpx.HTTPTransport(proxy="http://proxy.example.com:8080", verify=False)
    https_transport = httpx.HTTPTransport(proxy="http://proxy.example.com:8443", verify=False)
    client_class = httpx.Client

    with (
        patch("core.helper.ssrf_proxy.httpx.HTTPTransport", side_effect=[http_transport, https_transport]) as transport,
        patch("core.helper.ssrf_proxy.httpx.Client", wraps=client_class) as client,
    ):
        ssrf_client = _build_ssrf_client(verify=False)

    assert isinstance(ssrf_client, client_class)
    ssrf_client.close()
    transport.assert_has_calls(
        [
            call(proxy="http://proxy.example.com:8080", verify=False),
            call(proxy="http://proxy.example.com:8443", verify=False),
        ],
    )
    client.assert_called_once_with(
        mounts={"http://": http_transport, "https://": https_transport},
        verify=False,
        limits=ANY,
        cookies=ANY,
    )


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
