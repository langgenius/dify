"""The crawl gateways and credential checks over the real SSRF-safe client.

Only the proxy's own transport is replaced, so these tests prove that every outbound request goes through
the shared client, carries its timeout, and stops when the proxy refuses the destination.
"""

import datetime
import json
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from typing import Never

import httpx
import pytest

from core.helper import ssrf_proxy
from core.tools.errors import ToolSSRFError
from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.auth.firecrawl.firecrawl import FirecrawlAuth
from services.data_source.auth.watercrawl.watercrawl import WatercrawlAuth
from services.data_source.entities.api_key_auth import DataSourceApiKeyAuthCredentials
from services.data_source.website_crawl.contracts import CrawlOptions, ProviderCredential
from services.data_source.website_crawl.errors import WebsiteCrawlProviderAnswerError
from services.data_source.website_crawl.gateways.firecrawl import FirecrawlGateway
from services.data_source.website_crawl.gateways.jina_site_crawl import crawl_jina_site
from services.data_source.website_crawl.gateways.watercrawl import WaterCrawlGateway
from tests.unit_tests.services.data_source.website_crawl.conftest import NOW, Clock

FIRECRAWL = WebsiteCrawlProvider.FIRECRAWL
WATERCRAWL = WebsiteCrawlProvider.WATERCRAWL
INTERNAL = "http://127.0.0.1"
Handler = Callable[[httpx.Request], httpx.Response]
Install = Callable[[Handler], list[httpx.Request]]


def _credential(provider: WebsiteCrawlProvider, base_url: str = INTERNAL) -> ProviderCredential:
    return ProviderCredential(
        provider=provider, api_key="test-key", base_url=base_url, instance_id=provider.instance_id(base_url)
    )


@pytest.fixture
def proxy_transport(monkeypatch: pytest.MonkeyPatch) -> Iterator[Install]:
    """Replace the transport of the shared SSRF client and fail any request that bypasses that client."""
    with ExitStack() as stack:

        def install(handler: Handler) -> list[httpx.Request]:
            requests: list[httpx.Request] = []

            def respond(request: httpx.Request) -> httpx.Response:
                requests.append(request)
                return handler(request)

            client = stack.enter_context(httpx.Client(transport=httpx.MockTransport(respond)))
            monkeypatch.setattr(ssrf_proxy, "_get_ssrf_client", lambda _verify: client)

            def reject_direct_request(*_args: object, **_kwargs: object) -> Never:
                pytest.fail("Crawler request bypassed the shared SSRF client")

            monkeypatch.setattr(httpx, "get", reject_direct_request)
            monkeypatch.setattr(httpx, "post", reject_direct_request)
            monkeypatch.setattr(httpx, "Client", reject_direct_request)
            return requests

        yield install


@pytest.mark.parametrize(
    "operation",
    [
        "firecrawl_start",
        "firecrawl_progress",
        "firecrawl_scrape",
        "watercrawl_start",
        "watercrawl_progress",
        "watercrawl_job_page",
        "watercrawl_scrape",
    ],
)
def test_a_destination_the_proxy_refuses_stops_the_request(operation: str, proxy_transport: Install) -> None:
    rejected = httpx.Response(403, headers={"Server": "squid"})
    requests = proxy_transport(lambda _request: rejected)
    firecrawl = FirecrawlGateway(http=ssrf_proxy)
    watercrawl = WaterCrawlGateway(http=ssrf_proxy)
    operations: dict[str, Callable[[], object]] = {
        "firecrawl_start": lambda: firecrawl.start_crawl(_credential(FIRECRAWL), "https://example.com", CrawlOptions()),
        "firecrawl_progress": lambda: firecrawl.get_progress(_credential(FIRECRAWL), "job"),
        "firecrawl_scrape": lambda: firecrawl.scrape(
            _credential(FIRECRAWL), "https://example.com", only_main_content=False
        ),
        "watercrawl_start": lambda: watercrawl.start_crawl(
            _credential(WATERCRAWL), "https://example.com", CrawlOptions()
        ),
        "watercrawl_progress": lambda: watercrawl.get_progress(_credential(WATERCRAWL), "job"),
        "watercrawl_job_page": lambda: watercrawl.read_job_page(_credential(WATERCRAWL), "job", "https://example.com"),
        "watercrawl_scrape": lambda: watercrawl.scrape(
            _credential(WATERCRAWL), "https://example.com", only_main_content=False
        ),
    }

    with pytest.raises(WebsiteCrawlProviderAnswerError, match="blocked by SSRF protection") as raised:
        operations[operation]()

    assert isinstance(raised.value.__cause__, ToolSSRFError)
    assert len(requests) == 1
    assert requests[0].url.host == "127.0.0.1"
    assert rejected.is_closed


def test_a_pagination_link_the_proxy_refuses_stops_the_read(proxy_transport: Install) -> None:
    rejected = httpx.Response(403, headers={"Via": "squid", "X-Squid-Error": "ERR_ACCESS_DENIED 0"})

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.host == "crawler.example.com":
            return httpx.Response(
                200, json={"status": "completed", "total": 2, "data": [], "next": "http://127.0.0.1/next"}
            )
        return rejected

    requests = proxy_transport(respond)
    credential = _credential(FIRECRAWL, "https://crawler.example.com")

    with pytest.raises(WebsiteCrawlProviderAnswerError, match="blocked by SSRF protection"):
        FirecrawlGateway(http=ssrf_proxy).get_progress(credential, "job")

    assert [str(request.url) for request in requests] == [
        "https://crawler.example.com/v2/crawl/job",
        "http://127.0.0.1/next",
    ]
    assert rejected.is_closed


@pytest.mark.parametrize("provider", [FIRECRAWL, WATERCRAWL])
def test_a_credential_check_honors_a_refused_destination(
    provider: WebsiteCrawlProvider, proxy_transport: Install
) -> None:
    requests = proxy_transport(lambda _request: httpx.Response(403, headers={"Server": "squid"}))
    credentials = DataSourceApiKeyAuthCredentials(
        "bearer" if provider is FIRECRAWL else "x-api-key", "test-key", {"base_url": INTERNAL}
    )
    auth = FirecrawlAuth(credentials) if provider is FIRECRAWL else WatercrawlAuth(credentials)

    with pytest.raises(ToolSSRFError, match="blocked by SSRF protection"):
        auth.validate_credentials()

    assert len(requests) == 1
    assert requests[0].extensions["timeout"]["read"] == 10.0


def test_requests_carry_the_bounded_timeout(proxy_transport: Install) -> None:
    requests = proxy_transport(lambda _request: httpx.Response(200, json={"id": "job-1", "uuid": "job-1"}))

    FirecrawlGateway(http=ssrf_proxy).start_crawl(_credential(FIRECRAWL), "https://example.com", CrawlOptions())
    WaterCrawlGateway(http=ssrf_proxy).start_crawl(_credential(WATERCRAWL), "https://example.com", CrawlOptions())

    assert [
        (request.extensions["timeout"]["connect"], request.extensions["timeout"]["read"]) for request in requests
    ] == [
        (5.0, 30.0),
        (5.0, 30.0),
    ]


def test_jina_subpage_reads_use_the_fixed_proxy_endpoint_without_redirects(proxy_transport: Install) -> None:
    requests = proxy_transport(lambda _: httpx.Response(302, headers={"Location": "https://other.example.com/reader"}))
    attempted, pages = crawl_jina_site(
        ssrf_proxy,
        "https://docs.example.com/",
        "test-key",
        3,
        NOW + datetime.timedelta(minutes=1),
        clock=Clock(),
    )

    assert (attempted, pages) == (1, ())
    [request] = requests
    assert str(request.url) == "https://r.jina.ai/"
    assert json.loads(request.content) == {"url": "https://docs.example.com/"}
    assert request.extensions["timeout"]["connect"] == 5.0
    assert request.extensions["timeout"]["read"] == 20.0


def test_the_status_stream_is_read_without_a_read_timeout_and_closed_after_the_first_result(
    proxy_transport: Install,
) -> None:
    stream = httpx.Response(
        200,
        headers={"Content-Type": "text/event-stream"},
        stream=httpx.ByteStream(
            b'data: {"type": "result", "data": {"url": "https://example.com", "result": {"markdown": "page"}}}\n\n'
            b'data: {"type": "result", "data": {"url": "https://example.com/b", "result": {"markdown": "later"}}}\n\n'
        ),
    )

    def respond(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"uuid": "job-1"})
        return stream

    requests = proxy_transport(respond)

    page = WaterCrawlGateway(http=ssrf_proxy).scrape(
        _credential(WATERCRAWL), "https://example.com", only_main_content=False
    )

    assert page.markdown == "page"
    assert stream.is_closed
    assert requests[1].extensions["timeout"] == {"connect": 10.0, "read": None, "write": None, "pool": None}
