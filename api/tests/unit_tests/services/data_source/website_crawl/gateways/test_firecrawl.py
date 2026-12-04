"""Firecrawl gateway against scripted HTTP responses."""

import json
from collections.abc import Callable

import httpx
import pytest

from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.contracts import CrawledPage, CrawlOptions, ProviderCredential, ProviderPage
from services.data_source.website_crawl.errors import WebsiteCrawlJobError, WebsiteCrawlProviderError
from services.data_source.website_crawl.gateways.firecrawl import FirecrawlGateway
from tests.helpers.unit.services.website_crawl_fakes import MockTransportHttp

FIRECRAWL = WebsiteCrawlProvider.FIRECRAWL
Handler = Callable[[httpx.Request], httpx.Response]


def _credential(*, api_key: str | None = "fc-key", base_url: str | None = None) -> ProviderCredential:
    return ProviderCredential(
        provider=FIRECRAWL, api_key=api_key, base_url=base_url, instance_id=FIRECRAWL.instance_id(base_url)
    )


def _gateway(handler: Handler, sleeps: list[float] | None = None) -> FirecrawlGateway:
    recorded = sleeps if sleeps is not None else []
    return FirecrawlGateway(http=MockTransportHttp(handler), sleep=recorded.append)


def _item(url: str, *, title: str = "Title", markdown: str = "# Body") -> dict[str, object]:
    return {"markdown": markdown, "metadata": {"title": title, "description": "Description", "sourceURL": url}}


class TestStartCrawl:
    def test_sends_the_crawl_request_and_returns_the_job(self) -> None:
        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, json={"id": "job-1"})

        options = CrawlOptions(
            limit=5,
            crawl_sub_pages=True,
            only_main_content=True,
            include_paths=("blog/*",),
            exclude_paths=("admin/*",),
            prompt="only docs",
        )

        started = _gateway(handler).start_crawl(_credential(), "https://example.com", options)

        assert (started.status, started.job_id) == ("active", "job-1")
        [request] = requests
        assert str(request.url) == "https://api.firecrawl.dev/v2/crawl"
        assert request.headers["Authorization"] == "Bearer fc-key"
        assert json.loads(request.content) == {
            "url": "https://example.com",
            "includePaths": ["blog/*"],
            "excludePaths": ["admin/*"],
            "limit": 5,
            "scrapeOptions": {"onlyMainContent": True},
            "prompt": "only docs",
        }

    def test_a_single_page_crawl_ignores_paths_and_limit(self) -> None:
        bodies: list[dict[str, object]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            bodies.append(json.loads(request.content))
            return httpx.Response(200, json={"id": "job-1"})

        options = CrawlOptions(limit=5, include_paths=("blog/*",), exclude_paths=("admin/*",))

        _gateway(handler).start_crawl(_credential(), "https://example.com", options)

        assert bodies == [
            {
                "url": "https://example.com",
                "includePaths": [],
                "excludePaths": [],
                "limit": 1,
                "scrapeOptions": {"onlyMainContent": False},
            }
        ]

    def test_uses_the_configured_endpoint_with_exactly_one_slash(self) -> None:
        urls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            urls.append(str(request.url))
            return httpx.Response(200, json={"id": "job-1"})

        _gateway(handler).start_crawl(
            _credential(base_url="http://fc.internal:3002/"), "https://example.com", CrawlOptions()
        )

        assert urls == ["http://fc.internal:3002/v2/crawl"]

    def test_the_hosted_endpoint_requires_an_api_key(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            raise AssertionError("no request expected")

        with pytest.raises(WebsiteCrawlProviderError, match="No API key provided"):
            _gateway(handler).start_crawl(_credential(api_key=None), "https://example.com", CrawlOptions())

    @pytest.mark.parametrize(
        ("response", "message"),
        [
            (
                httpx.Response(402, json={"error": "Payment required"}),
                "Failed to start crawl job. Status code: 402. Error: Payment required",
            ),
            (
                httpx.Response(400, json={"message": "Bad url"}),
                "Failed to start crawl job. Status code: 400. Error: Bad url",
            ),
            (
                httpx.Response(500, text="upstream exploded"),
                "Failed to start crawl job. Status code: 500. Error: upstream exploded",
            ),
            (httpx.Response(503), "Failed to start crawl job. Status code: 503. Error: Unknown error occurred"),
        ],
    )
    def test_reports_a_rejection_with_the_providers_reason(self, response: httpx.Response, message: str) -> None:
        with pytest.raises(WebsiteCrawlProviderError) as raised:
            _gateway(lambda _: response).start_crawl(_credential(), "https://example.com", CrawlOptions())

        assert str(raised.value) == message

    def test_reports_a_network_failure(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused")

        with pytest.raises(WebsiteCrawlProviderError, match="connection refused"):
            _gateway(handler).start_crawl(_credential(), "https://example.com", CrawlOptions())

    def test_reports_a_malformed_payload(self) -> None:
        with pytest.raises(WebsiteCrawlProviderError):
            _gateway(lambda _: httpx.Response(200, text="<html>")).start_crawl(
                _credential(), "https://example.com", CrawlOptions()
            )

    def test_retries_a_bad_gateway_with_backoff(self) -> None:
        responses = iter([httpx.Response(502), httpx.Response(502), httpx.Response(200, json={"id": "job-1"})])
        sleeps: list[float] = []

        started = _gateway(lambda _: next(responses), sleeps).start_crawl(
            _credential(), "https://example.com", CrawlOptions()
        )

        assert started.job_id == "job-1"
        assert sleeps == [0.5, 1.0]

    def test_gives_up_after_three_bad_gateways(self) -> None:
        calls: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return httpx.Response(502, text="bad gateway")

        with pytest.raises(WebsiteCrawlProviderError, match="Status code: 502"):
            _gateway(handler).start_crawl(_credential(), "https://example.com", CrawlOptions())

        assert len(calls) == 3


class TestGetProgress:
    def test_reports_a_running_job_without_pages(self) -> None:
        progress = _gateway(
            lambda _: httpx.Response(200, json={"status": "scraping", "total": 4, "completed": 1, "data": []})
        ).get_progress(_credential(), "job-1")

        assert (progress.status, progress.total, progress.current) == ("scraping", 4, 1)
        assert progress.pages == ()
        assert progress.retained_documents == ()
        assert progress.elapsed_seconds is None

    def test_collects_every_page_of_a_completed_job(self) -> None:
        requested: list[str] = []
        pages = {
            "https://api.firecrawl.dev/v2/crawl/job-1": {
                "status": "completed",
                "total": 2,
                "completed": 2,
                "data": [_item("https://example.com/a", title="A"), {"metadata": {"title": "no markdown"}}],
                "next": "https://api.firecrawl.dev/v2/crawl/job-1?skip=1",
            },
            "https://api.firecrawl.dev/v2/crawl/job-1?skip=1": {
                "data": [_item("https://example.com/b", title="B")],
                "next": None,
            },
        }

        def handler(request: httpx.Request) -> httpx.Response:
            requested.append(str(request.url))
            return httpx.Response(200, json=pages[str(request.url)])

        progress = _gateway(handler).get_progress(_credential(), "job-1")

        assert requested == list(pages)
        assert progress.status == "completed"
        assert progress.pages == (
            CrawledPage(title="A", description="Description", source_url="https://example.com/a", markdown="# Body"),
            CrawledPage(title="B", description="Description", source_url="https://example.com/b", markdown="# Body"),
        )
        assert progress.retained_documents == (
            {"title": "A", "description": "Description", "source_url": "https://example.com/a", "markdown": "# Body"},
            {"title": "B", "description": "Description", "source_url": "https://example.com/b", "markdown": "# Body"},
        )

    def test_stops_following_links_once_the_reported_total_is_reached(self) -> None:
        requested: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requested.append(str(request.url))
            return httpx.Response(
                200,
                json={
                    "status": "completed",
                    "total": 2,
                    "completed": 2,
                    "data": [_item("https://example.com/a")],
                    "next": "https://api.firecrawl.dev/v2/crawl/job-1?again=1",
                },
            )

        _gateway(handler).get_progress(_credential(), "job-1")

        assert len(requested) == 2

    def test_a_failed_page_request_fails_the_whole_read(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.query:
                return httpx.Response(500, json={"error": "boom"})
            return httpx.Response(
                200,
                json={
                    "status": "completed",
                    "total": 2,
                    "data": [_item("https://example.com/a")],
                    "next": "https://api.firecrawl.dev/v2/crawl/job-1?skip=1",
                },
            )

        with pytest.raises(WebsiteCrawlProviderError, match="Failed to fetch next crawl page. Status code: 500"):
            _gateway(handler).get_progress(_credential(), "job-1")

    @pytest.mark.parametrize("total", [0, None])
    def test_a_completed_job_without_pages_is_a_failure(self, total: int | None) -> None:
        with pytest.raises(WebsiteCrawlProviderError, match="Failed to check crawl status. Error: No page found"):
            _gateway(lambda _: httpx.Response(200, json={"status": "completed", "total": total})).get_progress(
                _credential(), "job-1"
            )

    def test_reports_a_rejection(self) -> None:
        with pytest.raises(WebsiteCrawlProviderError, match="Failed to check crawl status. Status code: 404"):
            _gateway(lambda _: httpx.Response(404, json={"error": "Job not found"})).get_progress(
                _credential(), "job-1"
            )


class TestScrape:
    def test_returns_the_page(self) -> None:
        bodies: list[dict[str, object]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == "https://api.firecrawl.dev/v2/scrape"
            bodies.append(json.loads(request.content))
            return httpx.Response(200, json={"data": _item("https://example.com/a", title="A")})

        page = _gateway(handler).scrape(_credential(), "https://example.com/a", only_main_content=True)

        assert page == ProviderPage(
            title="A", description="Description", source_url="https://example.com/a", content="# Body"
        )
        assert bodies == [
            {"url": "https://example.com/a", "formats": ["markdown"], "onlyMainContent": True, "timeout": 30000}
        ]

    def test_reports_a_known_rejection_with_the_providers_reason(self) -> None:
        with pytest.raises(WebsiteCrawlProviderError) as raised:
            _gateway(lambda _: httpx.Response(429, json={"error": "Rate limited"})).scrape(
                _credential(), "https://example.com/a", only_main_content=False
            )

        assert str(raised.value) == "Failed to scrape URL. Status code: 429. Error: Rate limited"

    def test_reports_any_other_status(self) -> None:
        with pytest.raises(WebsiteCrawlProviderError) as raised:
            _gateway(lambda _: httpx.Response(418)).scrape(
                _credential(), "https://example.com/a", only_main_content=False
            )

        assert str(raised.value) == "Failed to scrape URL. Status code: 418"

    def test_reports_a_payload_without_data(self) -> None:
        with pytest.raises(WebsiteCrawlProviderError):
            _gateway(lambda _: httpx.Response(200, json={"success": True})).scrape(
                _credential(), "https://example.com/a", only_main_content=False
            )


class TestVerifyJob:
    @pytest.mark.parametrize("status", ["scraping", "active", "failed", "cancelled"])
    def test_a_job_the_account_can_read_is_verified(self, status: str) -> None:
        _gateway(lambda _: httpx.Response(200, json={"status": status, "total": 1})).verify_job(_credential(), "job-1")

    def test_an_unknown_status_is_not_proof(self) -> None:
        with pytest.raises(WebsiteCrawlJobError, match="Invalid crawl status response"):
            _gateway(lambda _: httpx.Response(200, json={"status": "mystery"})).verify_job(_credential(), "job-1")

    def test_a_job_the_account_cannot_read_is_not_verified(self) -> None:
        with pytest.raises(WebsiteCrawlProviderError, match="Status code: 404"):
            _gateway(lambda _: httpx.Response(404, json={"error": "Job not found"})).verify_job(_credential(), "job-1")
