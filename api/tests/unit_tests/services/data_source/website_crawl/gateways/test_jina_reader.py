"""Jina Reader's unchanged single-page contract against scripted HTTP responses."""

from collections.abc import Callable
from dataclasses import replace

import httpx
import pytest

from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.contracts import CrawledPage, PageCrawled, ProviderCredential
from services.data_source.website_crawl.errors import WebsiteCrawlProviderAnswerError, WebsiteCrawlProviderError
from services.data_source.website_crawl.gateways.jina_reader import JinaReaderGateway
from tests.helpers.unit.services.website_crawl_fakes import MockTransportHttp
from tests.unit_tests.services.data_source.website_crawl.conftest import Clock

JINA = WebsiteCrawlProvider.JINA_READER
CREDENTIAL = ProviderCredential(provider=JINA, api_key="jina-key", base_url=None, instance_id=JINA.instance_id())
SINGLE_PAGE_FALLBACK = "Jina Reader failed to crawl the page."
Handler = Callable[[httpx.Request], httpx.Response]


def _gateway(handler: Handler) -> JinaReaderGateway:
    return JinaReaderGateway(
        reader_client=httpx.Client(transport=httpx.MockTransport(handler)),
        http=MockTransportHttp(handler),
        clock=Clock(),
    )


def _ok(data: object) -> httpx.Response:
    return httpx.Response(200, json={"code": 200, "data": data})


@pytest.mark.parametrize(
    ("api_key", "authorization"),
    [(None, None), ("", None), ("  ", None), ("jina-key", "Bearer jina-key"), (" jina-key ", "Bearer jina-key")],
)
def test_a_single_page_is_read_directly_without_a_job(api_key: str | None, authorization: str | None) -> None:
    requests: list[httpx.Request] = []
    page = {"title": "T", "url": "https://example.com", "content": "# Body", "usage": {"tokens": 3}}

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return _ok(page)

    started = _gateway(handler).read_single_page(replace(CREDENTIAL, api_key=api_key), "https://example.com")

    assert started == PageCrawled(status="active", data=page)
    [request] = requests
    assert (request.method, str(request.url)) == ("GET", "https://r.jina.ai/https://example.com")
    assert request.headers.get("Authorization") == authorization
    assert request.headers["Accept"] == "application/json"


@pytest.mark.parametrize("page", [None, "text", {"title": 5}, {"content": ["not", "text"]}])
def test_an_unusable_single_page_is_an_unusable_answer(page: object) -> None:
    with pytest.raises(WebsiteCrawlProviderAnswerError, match="Invalid crawled page"):
        _gateway(lambda _: _ok(page)).read_single_page(CREDENTIAL, "https://example.com")


@pytest.mark.parametrize(
    ("response", "message"),
    [
        pytest.param(
            httpx.Response(
                401,
                json={
                    "code": 401,
                    "message": "Invalid API key, please get a new one from https://jina.ai",
                    "readableMessage": "verbose detail",
                },
            ),
            "Invalid API key, please get a new one from https://jina.ai",
            id="upstream-message",
        ),
        pytest.param(httpx.Response(200, json={"code": 402, "message": " no credit "}), "no credit", id="trimmed"),
        pytest.param(httpx.Response(500, json={"code": 500, "message": "x" * 256}), "x" * 256, id="length-limit"),
        pytest.param(httpx.Response(500, json={"code": 500}), SINGLE_PAGE_FALLBACK, id="missing-message"),
        pytest.param(
            httpx.Response(500, json={"code": 500, "message": "  "}), SINGLE_PAGE_FALLBACK, id="blank-message"
        ),
        pytest.param(
            httpx.Response(500, json={"code": 500, "message": 500}), SINGLE_PAGE_FALLBACK, id="non-text-message"
        ),
        pytest.param(
            httpx.Response(500, json={"code": 500, "message": "Error\nTraceback: private details"}),
            SINGLE_PAGE_FALLBACK,
            id="multiline-message",
        ),
        pytest.param(
            httpx.Response(500, json={"code": 500, "message": "x" * 257}), SINGLE_PAGE_FALLBACK, id="long-message"
        ),
        pytest.param(httpx.Response(502, text="<html>private details</html>"), SINGLE_PAGE_FALLBACK, id="invalid-json"),
        pytest.param(httpx.Response(502), SINGLE_PAGE_FALLBACK, id="empty-body"),
        pytest.param(httpx.Response(500, json=[]), SINGLE_PAGE_FALLBACK, id="non-object-json"),
    ],
)
def test_reports_a_single_page_rejection(response: httpx.Response, message: str) -> None:
    with pytest.raises(WebsiteCrawlProviderAnswerError) as raised:
        _gateway(lambda _: response).read_single_page(CREDENTIAL, "https://example.com")

    assert str(raised.value) == message


def test_reports_a_network_failure() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    with pytest.raises(WebsiteCrawlProviderError, match="connection refused"):
        _gateway(handler).read_single_page(CREDENTIAL, "https://example.com")


def test_reports_a_url_the_http_client_cannot_send() -> None:
    with pytest.raises(WebsiteCrawlProviderError, match="Invalid non-printable ASCII character in URL"):
        _gateway(lambda _: _ok({})).read_single_page(CREDENTIAL, "https://example.com/\x00")


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, json={"code": 404, "data": {}}),
        httpx.Response(200, json=["not", "an", "object"]),
        _ok({}),
    ],
)
def test_rejects_an_unusable_scrape_answer(response: httpx.Response) -> None:
    with pytest.raises(WebsiteCrawlProviderAnswerError, match="Invalid Jina Reader response"):
        _gateway(lambda _: response).scrape(CREDENTIAL, "https://example.com", only_main_content=True)


def test_reports_an_error_status() -> None:
    with pytest.raises(WebsiteCrawlProviderError, match="500"):
        _gateway(lambda _: httpx.Response(500)).scrape(CREDENTIAL, "https://example.com", only_main_content=True)


@pytest.mark.parametrize(
    ("api_key", "authorization"),
    [(None, None), ("", None), ("  ", None), ("jina-key", "Bearer jina-key"), (" jina-key ", "Bearer jina-key")],
)
def test_scraping_reads_the_page_afresh(api_key: str | None, authorization: str | None) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return _ok({"title": "T", "description": "D", "url": "https://example.com/a", "content": "# Body"})

    page = _gateway(handler).scrape(
        replace(CREDENTIAL, api_key=api_key), "https://example.com/a", only_main_content=True
    )

    assert page == CrawledPage(title="T", description="D", source_url="https://example.com/a", markdown="# Body")
    [request] = requests
    assert (request.method, str(request.url)) == ("GET", "https://r.jina.ai/https://example.com/a")
    assert request.headers.get("Authorization") == authorization
    assert request.headers["Accept"] == "application/json"


def test_a_scraped_page_without_content_reads_as_empty() -> None:
    page = _gateway(lambda _: _ok({"title": "T", "url": "https://example.com/a"})).scrape(
        CREDENTIAL, "https://example.com/a", only_main_content=False
    )

    assert page == CrawledPage(title="T", description=None, source_url="https://example.com/a", markdown="")
