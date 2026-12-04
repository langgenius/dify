"""WaterCrawl gateway against scripted HTTP responses."""

import json
from collections.abc import Callable

import httpx
import pytest

from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.contracts import CrawledPage, CrawlOptions, ProviderCredential, ProviderPage
from services.data_source.website_crawl.errors import WebsiteCrawlJobError, WebsiteCrawlProviderError
from services.data_source.website_crawl.gateways.watercrawl import WaterCrawlGateway
from tests.helpers.unit.services.website_crawl_fakes import MockTransportHttp

WATERCRAWL = WebsiteCrawlProvider.WATERCRAWL
BASE_URL = "https://app.watercrawl.dev"
JOB_URL = f"{BASE_URL}/api/v1/core/crawl-requests/job-1/"
Handler = Callable[[httpx.Request], httpx.Response]


def _credential(*, base_url: str | None = BASE_URL) -> ProviderCredential:
    return ProviderCredential(
        provider=WATERCRAWL, api_key="wc-key", base_url=base_url, instance_id=WATERCRAWL.instance_id(base_url)
    )


def _gateway(handler: Handler) -> WaterCrawlGateway:
    return WaterCrawlGateway(http=MockTransportHttp(handler))


def _result(url: str, *, title: str = "Title") -> dict[str, object]:
    return {
        "url": url,
        "result": {"markdown": "# Body", "metadata": {"title": title, "description": "Description"}},
    }


def _job(status: str, **extra: object) -> dict[str, object]:
    return {"uuid": "job-1", "status": status, **extra}


class TestStartCrawl:
    def test_sends_spider_options_for_a_sub_page_crawl(self) -> None:
        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, json={"uuid": "job-1"})

        options = CrawlOptions(
            limit=5,
            crawl_sub_pages=True,
            only_main_content=True,
            include_paths=("blog/*",),
            exclude_paths=("admin/*",),
            max_depth=3,
        )

        started = _gateway(handler).start_crawl(_credential(), "https://example.com", options)

        assert (started.status, started.job_id) == ("active", "job-1")
        [request] = requests
        assert (request.method, str(request.url)) == ("POST", f"{BASE_URL}/api/v1/core/crawl-requests/")
        assert request.headers["X-API-Key"] == "wc-key"
        body = json.loads(request.content)
        assert body["url"] == "https://example.com"
        assert body["options"]["spider_options"] == {
            "max_depth": 3,
            "page_limit": 5,
            "allowed_domains": [],
            "exclude_paths": ["admin/*"],
            "include_paths": ["blog/*"],
        }
        assert body["options"]["page_options"]["only_main_content"] is True
        assert body["options"]["plugin_options"] == {}

    def test_a_single_page_crawl_keeps_the_one_page_defaults(self) -> None:
        bodies: list[dict[str, dict[str, object]]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            bodies.append(json.loads(request.content))
            return httpx.Response(200, json={"uuid": "job-1"})

        _gateway(handler).start_crawl(
            _credential(), "https://example.com", CrawlOptions(limit=5, max_depth=3, include_paths=("blog/*",))
        )

        assert bodies[0]["options"]["spider_options"] == {
            "max_depth": 1,
            "page_limit": 1,
            "allowed_domains": [],
            "exclude_paths": [],
            "include_paths": [],
        }

    @pytest.mark.parametrize(
        ("response", "message"),
        [
            (
                httpx.Response(401, json={"message": "nope"}),
                "WaterCrawl API key is invalid or expired. Please check your API key and try again.",
            ),
            (
                httpx.Response(403, json={"message": "Monthly quota reached"}),
                "You are exceeding your WaterCrawl API limits. Monthly quota reached",
            ),
            (
                httpx.Response(400, json={"message": "Invalid url", "errors": {"url": ["bad"]}}),
                'WaterCrawlBadRequestError: Invalid url \n {"url": ["bad"]}',
            ),
            (
                httpx.Response(404, text="<html>Not found</html>"),
                "WaterCrawlBadRequestError: <html>Not found</html> \n {}",
            ),
            (
                httpx.Response(200, text="<html>", headers={"Content-Type": "text/html"}),
                "Unknown response type: text/html",
            ),
            (
                httpx.Response(200, content=b"{not json", headers={"Content-Type": "application/json"}),
                "Invalid JSON response from WaterCrawl",
            ),
        ],
    )
    def test_reports_a_rejection_with_the_message_shown_to_callers(
        self, response: httpx.Response, message: str
    ) -> None:
        with pytest.raises(WebsiteCrawlProviderError) as raised:
            _gateway(lambda _: response).start_crawl(_credential(), "https://example.com", CrawlOptions())

        assert str(raised.value) == message

    def test_reports_a_server_error(self) -> None:
        with pytest.raises(WebsiteCrawlProviderError, match="500"):
            _gateway(lambda _: httpx.Response(500)).start_crawl(_credential(), "https://example.com", CrawlOptions())

    def test_reports_a_network_failure(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("timed out")

        with pytest.raises(WebsiteCrawlProviderError, match="timed out"):
            _gateway(handler).start_crawl(_credential(), "https://example.com", CrawlOptions())


class TestGetProgress:
    @pytest.mark.parametrize(
        ("remote_status", "status"),
        [("new", "active"), ("running", "active"), ("canceling", "error"), ("canceled", "error"), ("failed", "error")],
    )
    def test_maps_the_providers_status(self, remote_status: str, status: str) -> None:
        job = _job(remote_status, number_of_documents=2, options={"spider_options": {"page_limit": 7}})

        progress = _gateway(lambda _: httpx.Response(200, json=job)).get_progress(_credential(), "job-1")

        assert (progress.status, progress.total, progress.current) == (status, 7, 2)
        assert progress.pages == ()
        assert progress.elapsed_seconds == 0
        assert progress.retained_documents == ()

    def test_a_finished_job_reports_every_result_page_and_its_duration(self) -> None:
        result_pages: list[int] = []

        def handler(request: httpx.Request) -> httpx.Response:
            if str(request.url) == JOB_URL:
                return httpx.Response(200, json=_job("finished", duration="00:01:02.500000", number_of_documents=2))
            assert request.url.path == "/api/v1/core/crawl-requests/job-1/results/"
            assert request.url.params["prefetched"] == "true"
            page = int(request.url.params["page"])
            result_pages.append(page)
            if page == 1:
                return httpx.Response(
                    200, json={"results": [_result("https://example.com/a", title="A")], "next": "more"}
                )
            return httpx.Response(200, json={"results": [_result("https://example.com/b", title="B")], "next": None})

        progress = _gateway(handler).get_progress(_credential(), "job-1")

        assert result_pages == [1, 2]
        assert progress.status == "completed"
        assert progress.elapsed_seconds == 62.5
        assert progress.pages == (
            CrawledPage(title="A", description="Description", source_url="https://example.com/a", markdown="# Body"),
            CrawledPage(title="B", description="Description", source_url="https://example.com/b", markdown="# Body"),
        )

    def test_prefers_the_open_graph_title(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if str(request.url) == JOB_URL:
                return httpx.Response(200, json=_job("finished"))
            result = {"url": "https://example.com", "result": {"metadata": {"og:title": "OG", "title": "Plain"}}}
            return httpx.Response(200, json={"results": [result], "next": None})

        progress = _gateway(handler).get_progress(_credential(), "job-1")

        assert progress.pages == (
            CrawledPage(title="OG", description=None, source_url="https://example.com", markdown=None),
        )

    def test_an_unknown_status_is_a_failure(self) -> None:
        with pytest.raises(WebsiteCrawlProviderError, match="Unknown WaterCrawl status: 'paused'"):
            _gateway(lambda _: httpx.Response(200, json=_job("paused"))).get_progress(_credential(), "job-1")

    def test_a_result_that_was_not_prefetched_is_a_failure(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if str(request.url) == JOB_URL:
                return httpx.Response(200, json=_job("finished"))
            return httpx.Response(200, json={"results": [{"url": "u", "result": "https://files/x.json"}], "next": None})

        with pytest.raises(WebsiteCrawlProviderError, match="Invalid result object. Expected a dictionary."):
            _gateway(handler).get_progress(_credential(), "job-1")

    def test_a_payload_without_a_status_is_a_failure(self) -> None:
        with pytest.raises(WebsiteCrawlProviderError):
            _gateway(lambda _: httpx.Response(200, json={"uuid": "job-1"})).get_progress(_credential(), "job-1")


class TestReadPage:
    def test_returns_the_jobs_copy_of_the_page(self) -> None:
        queries: list[dict[str, str]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            queries.append(dict(request.url.params))
            return httpx.Response(200, json={"results": [_result("https://example.com/a", title="A")], "next": None})

        page = _gateway(handler).read_page(_credential(), "job-1", "https://example.com/a")

        assert page == ProviderPage(
            title="A", description="Description", source_url="https://example.com/a", content="# Body"
        )
        assert queries == [{"url": "https://example.com/a", "prefetched": "true", "page": "1", "page_size": "100"}]

    def test_returns_none_when_the_job_does_not_contain_the_page(self) -> None:
        page = _gateway(lambda _: httpx.Response(200, json={"results": [], "next": None})).read_page(
            _credential(), "job-1", "https://example.com/missing"
        )

        assert page is None


class TestScrape:
    @staticmethod
    def _handler(stream: httpx.Response) -> Handler:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                assert json.loads(request.content) == {
                    "url": "https://example.com/a",
                    "options": {"spider_options": {}, "page_options": {}, "plugin_options": {}},
                }
                return httpx.Response(200, json={"uuid": "job-1"})
            assert request.url.path == "/api/v1/core/crawl-requests/job-1/status/"
            return stream

        return handler

    def test_returns_the_first_result_of_the_status_stream(self) -> None:
        events = [
            {"type": "state", "data": {"status": "running"}},
            {"type": "result", "data": _result("https://example.com/a", title="A")},
            {"type": "result", "data": _result("https://example.com/b", title="B")},
        ]
        body = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
        stream = httpx.Response(200, text=body, headers={"Content-Type": "text/event-stream; charset=utf-8"})

        page = _gateway(self._handler(stream)).scrape(_credential(), "https://example.com/a", only_main_content=False)

        assert page == ProviderPage(
            title="A", description="Description", source_url="https://example.com/a", content="# Body"
        )

    def test_a_stream_without_a_result_is_a_failure(self) -> None:
        stream = httpx.Response(
            200, text='data: {"type": "state", "data": {}}\n\n', headers={"Content-Type": "text/event-stream"}
        )

        with pytest.raises(WebsiteCrawlProviderError, match="Invalid scrape response. Expected a JSON dictionary."):
            _gateway(self._handler(stream)).scrape(_credential(), "https://example.com/a", only_main_content=False)

    def test_a_status_answer_that_is_not_a_stream_is_a_failure(self) -> None:
        stream = httpx.Response(200, json={"status": "running"})

        with pytest.raises(WebsiteCrawlProviderError, match="Generator expected"):
            _gateway(self._handler(stream)).scrape(_credential(), "https://example.com/a", only_main_content=False)

    def test_a_single_page_source_is_read_by_scraping_it(self) -> None:
        body = f"data: {json.dumps({'type': 'result', 'data': _result('https://example.com/a')})}\n\n"
        stream = httpx.Response(200, text=body, headers={"Content-Type": "text/event-stream"})

        page = _gateway(self._handler(stream)).read_page(_credential(), "", "https://example.com/a")

        assert page is not None
        assert page.source_url == "https://example.com/a"


class TestVerifyJob:
    def test_a_job_the_account_can_read_is_verified(self) -> None:
        _gateway(lambda _: httpx.Response(200, json=_job("running"))).verify_job(_credential(), "job-1")

    def test_an_answer_about_another_job_is_not_proof(self) -> None:
        with pytest.raises(WebsiteCrawlJobError, match="Crawl job response does not match requested job"):
            _gateway(lambda _: httpx.Response(200, json=_job("running") | {"uuid": "job-2"})).verify_job(
                _credential(), "job-1"
            )

    def test_a_job_the_account_cannot_read_is_not_verified(self) -> None:
        with pytest.raises(WebsiteCrawlProviderError, match="WaterCrawlBadRequestError"):
            _gateway(lambda _: httpx.Response(404, json={"message": "Not found"})).verify_job(_credential(), "job-1")
