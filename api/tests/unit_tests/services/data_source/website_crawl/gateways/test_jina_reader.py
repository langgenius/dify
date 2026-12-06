"""Jina Reader gateway against scripted HTTP responses."""

import json
from collections.abc import Callable

import httpx
import pytest

from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.contracts import CrawledPage, CrawlOptions, ProviderCredential
from services.data_source.website_crawl.errors import WebsiteCrawlInputError, WebsiteCrawlProviderError
from services.data_source.website_crawl.gateways.jina_reader import JinaReaderGateway

JINA = WebsiteCrawlProvider.JINA_READER
CRAWL_URL = "https://adaptivecrawl-kir3wx7b3a-uc.a.run.app"
STATUS_URL = "https://adaptivecrawlstatus-kir3wx7b3a-uc.a.run.app"
CREDENTIAL = ProviderCredential(provider=JINA, api_key="jina-key", base_url=None, instance_id=JINA.instance_id())
Handler = Callable[[httpx.Request], httpx.Response]


def _gateway(handler: Handler) -> JinaReaderGateway:
    transport = httpx.MockTransport(handler)
    return JinaReaderGateway(
        reader_client=httpx.Client(transport=transport), adaptive_crawl_client=httpx.Client(transport=transport)
    )


def _ok(data: object) -> httpx.Response:
    return httpx.Response(200, json={"code": 200, "data": data})


def _processed(url: str, *, title: str = "Title") -> dict[str, object]:
    return {"data": {"title": title, "description": "Description", "url": url, "content": "# Body"}}


class TestStartCrawl:
    def test_a_single_page_is_read_directly_without_a_job(self) -> None:
        requests: list[httpx.Request] = []
        page = {"title": "T", "url": "https://example.com", "content": "# Body", "usage": {"tokens": 3}}

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return _ok(page)

        started = _gateway(handler).start_crawl(CREDENTIAL, "https://example.com", CrawlOptions())

        assert (started.status, started.job_id, started.page) == ("active", None, page)
        [request] = requests
        assert (request.method, str(request.url)) == ("GET", "https://r.jina.ai/https://example.com")
        assert request.headers["Authorization"] == "Bearer jina-key"
        assert request.headers["Accept"] == "application/json"

    @pytest.mark.parametrize("page", [None, "text", {"title": 5}, {"content": ["not", "text"]}])
    def test_an_unusable_single_page_is_a_provider_failure(self, page: object) -> None:
        with pytest.raises(WebsiteCrawlProviderError, match="Invalid crawled page"):
            _gateway(lambda _: _ok(page)).start_crawl(CREDENTIAL, "https://example.com", CrawlOptions())

    def test_a_sub_page_crawl_creates_an_adaptive_crawl_job(self) -> None:
        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return _ok({"taskId": "task-1"})

        started = _gateway(handler).start_crawl(
            CREDENTIAL, "https://example.com", CrawlOptions(crawl_sub_pages=True, limit=5, use_sitemap=False)
        )

        assert (started.status, started.job_id, started.page) == ("active", "task-1", None)
        [request] = requests
        assert (request.method, str(request.url)) == ("POST", CRAWL_URL)
        assert json.loads(request.content) == {"url": "https://example.com", "maxPages": 5, "useSitemap": False}

    @pytest.mark.parametrize(
        ("options", "message"),
        [(CrawlOptions(), "Failed to crawl:"), (CrawlOptions(crawl_sub_pages=True), "Failed to crawl")],
    )
    def test_reports_a_rejection(self, options: CrawlOptions, message: str) -> None:
        with pytest.raises(WebsiteCrawlProviderError) as raised:
            _gateway(lambda _: httpx.Response(200, json={"code": 402, "message": "no credit"})).start_crawl(
                CREDENTIAL, "https://example.com", options
            )

        assert str(raised.value) == message

    def test_reports_a_network_failure(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused")

        with pytest.raises(WebsiteCrawlProviderError, match="connection refused"):
            _gateway(handler).start_crawl(CREDENTIAL, "https://example.com", CrawlOptions())

    def test_reports_a_url_the_http_client_cannot_send(self) -> None:
        with pytest.raises(WebsiteCrawlProviderError, match="Invalid non-printable ASCII character in URL"):
            _gateway(lambda _: _ok({})).start_crawl(CREDENTIAL, "https://example.com/\x00", CrawlOptions())

    def test_reports_a_malformed_payload(self) -> None:
        with pytest.raises(WebsiteCrawlProviderError):
            _gateway(lambda _: httpx.Response(200, text="<html>")).start_crawl(
                CREDENTIAL, "https://example.com", CrawlOptions()
            )


class TestGetProgress:
    def test_reports_a_running_job(self) -> None:
        bodies: list[dict[str, object]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == STATUS_URL
            bodies.append(json.loads(request.content))
            return _ok(
                {
                    "_id": "task-1",
                    "status": "processing",
                    "urls": ["a", "b", "c"],
                    "processed": {"a": {}},
                    "failed": {"b": {}},
                    "duration": 1500,
                }
            )

        progress = _gateway(handler).get_progress(CREDENTIAL, "task-1")

        assert bodies == [{"taskId": "task-1"}]
        assert (progress.status, progress.total, progress.current) == ("processing", 3, 2)
        assert progress.pages == ()
        assert progress.elapsed_seconds == 1.5

    def test_a_completed_job_reports_its_pages(self) -> None:
        bodies: list[dict[str, object]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            bodies.append(body)
            if "urls" in body:
                return _ok(
                    {"_id": "task-1", "processed": {"https://example.com/a": _processed("https://example.com/a")}}
                )
            return _ok(
                {
                    "_id": "task-1",
                    "status": "completed",
                    "urls": ["https://example.com/a"],
                    "processed": {"https://example.com/a": {}},
                    "duration": 2000,
                }
            )

        progress = _gateway(handler).get_progress(CREDENTIAL, "task-1")

        assert bodies == [{"taskId": "task-1"}, {"taskId": "task-1", "urls": ["https://example.com/a"]}]
        assert progress.pages == (
            CrawledPage(
                title="Title", description="Description", source_url="https://example.com/a", markdown="# Body"
            ),
        )
        assert progress.elapsed_seconds == 2.0

    @pytest.mark.parametrize(
        ("response", "message"),
        [
            (httpx.Response(200, json={"code": 404, "data": {}}), "Invalid Jina Reader response"),
            (httpx.Response(200, json=["not", "an", "object"]), "Invalid Jina Reader response"),
            (_ok({}), "Invalid Jina Reader response"),
            (_ok({"_id": "task-2", "status": "processing"}), "Jina Reader response does not match requested job"),
            (_ok({"taskId": "task-2", "status": "processing"}), "Jina Reader response does not match requested job"),
            (_ok({"_id": "task-1", "status": "mystery"}), "Invalid Jina Reader crawl status response"),
            (
                _ok({"_id": "task-1", "status": "processing", "urls": "a"}),
                "Invalid Jina Reader crawl status response",
            ),
        ],
    )
    def test_rejects_an_unusable_answer(self, response: httpx.Response, message: str) -> None:
        with pytest.raises(WebsiteCrawlProviderError) as raised:
            _gateway(lambda _: response).get_progress(CREDENTIAL, "task-1")

        assert str(raised.value) == message

    def test_reports_an_error_status(self) -> None:
        with pytest.raises(WebsiteCrawlProviderError, match="500"):
            _gateway(lambda _: httpx.Response(500)).get_progress(CREDENTIAL, "task-1")


class TestReadPage:
    def test_a_source_without_a_job_is_read_directly(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == "https://r.jina.ai/https://example.com/a"
            return _ok({"title": "T", "description": "D", "url": "https://example.com/a", "content": "# Body"})

        page = _gateway(handler).read_page(CREDENTIAL, "", "https://example.com/a")

        assert page == CrawledPage(title="T", description="D", source_url="https://example.com/a", markdown="# Body")

    def test_returns_the_jobs_copy_of_the_page(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if "urls" in json.loads(request.content):
                return _ok(
                    {
                        "_id": "task-1",
                        "processed": {
                            "https://example.com/a": _processed("https://example.com/a", title="A"),
                            "https://example.com/b": _processed("https://example.com/b", title="B"),
                        },
                    }
                )
            return _ok({"_id": "task-1", "status": "completed", "processed": {"https://example.com/a": {}}})

        gateway = _gateway(handler)

        assert gateway.read_page(CREDENTIAL, "task-1", "https://example.com/b") == CrawledPage(
            title="B", description="Description", source_url="https://example.com/b", markdown="# Body"
        )
        assert gateway.read_page(CREDENTIAL, "task-1", "https://example.com/missing") is None

    def test_a_job_that_is_still_running_has_no_pages_yet(self) -> None:
        with pytest.raises(WebsiteCrawlProviderError, match="Crawl job is not completed"):
            _gateway(lambda _: _ok({"_id": "task-1", "status": "processing"})).read_page(
                CREDENTIAL, "task-1", "https://example.com/a"
            )


def test_scraping_is_not_offered() -> None:
    with pytest.raises(WebsiteCrawlInputError, match="Invalid provider"):
        _gateway(lambda _: _ok({})).scrape(CREDENTIAL, "https://example.com", only_main_content=True)


def test_job_ownership_cannot_be_verified_remotely() -> None:
    with pytest.raises(WebsiteCrawlInputError, match="Invalid provider"):
        _gateway(lambda _: _ok({})).verify_job(CREDENTIAL, "task-1")
