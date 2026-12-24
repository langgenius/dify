"""WaterCrawl gateway against scripted HTTP responses."""

import json
from collections.abc import Callable

import httpx
import pytest

from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.contracts import CrawledPage, CrawlOptions, ProviderCredential
from services.data_source.website_crawl.errors import (
    WebsiteCrawlCredentialError,
    WebsiteCrawlError,
    WebsiteCrawlInputError,
    WebsiteCrawlJobError,
    WebsiteCrawlProviderAnswerError,
    WebsiteCrawlProviderError,
)
from services.data_source.website_crawl.gateways.watercrawl import WaterCrawlGateway
from tests.helpers.unit.services.website_crawl_fakes import MockTransportHttp

WATERCRAWL = WebsiteCrawlProvider.WATERCRAWL
BASE_URL = "https://app.watercrawl.dev"
JOB_URL = f"{BASE_URL}/api/v1/core/crawl-requests/job-1/"
Handler = Callable[[httpx.Request], httpx.Response]


def _credential(*, api_key: str | None = "wc-key", base_url: str | None = BASE_URL) -> ProviderCredential:
    return ProviderCredential(
        provider=WATERCRAWL, api_key=api_key, base_url=base_url, instance_id=WATERCRAWL.instance_id(base_url)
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


def test_sends_spider_options_for_a_sub_page_crawl() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"uuid": "job-1"})

    options = CrawlOptions(
        limit=5,
        crawl_sub_pages=True,
        only_main_content=True,
        includes="blog/*,docs/*",
        excludes="admin/*",
        max_depth=3,
    )

    started = _gateway(handler).start_crawl(_credential(), "https://example.com", options)

    assert (started.status, started.job_id) == ("active", "job-1")
    [request] = requests
    assert (request.method, str(request.url)) == ("POST", f"{BASE_URL}/api/v1/core/crawl-requests/")
    assert {name: request.headers[name] for name in ("x-api-key", "content-type", "accept", "user-agent")} == {
        "x-api-key": "wc-key",
        "content-type": "application/json",
        "accept": "application/json",
        "user-agent": "WaterCrawl-Plugin",
    }
    assert request.headers["accept-language"] == "en-US"
    # Header names go out in lower case, as earlier releases sent them.
    assert {b"x-api-key", b"user-agent", b"accept-language"} <= {name for name, _ in request.headers.raw}
    body = json.loads(request.content)
    assert body["url"] == "https://example.com"
    assert body["options"]["spider_options"] == {
        "max_depth": 3,
        "page_limit": 5,
        "allowed_domains": [],
        "exclude_paths": ["admin/*"],
        "include_paths": ["blog/*", "docs/*"],
    }
    assert body["options"]["page_options"]["only_main_content"] is True
    assert body["options"]["plugin_options"] == {}


def test_a_single_page_crawl_keeps_the_one_page_defaults() -> None:
    bodies: list[dict[str, dict[str, object]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"uuid": "job-1"})

    _gateway(handler).start_crawl(
        _credential(), "https://example.com", CrawlOptions(limit=5, max_depth=3, includes=["blog/*"], excludes=7)
    )

    assert bodies[0]["options"]["spider_options"] == {
        "max_depth": 1,
        "page_limit": 1,
        "allowed_domains": [],
        "exclude_paths": [],
        "include_paths": [],
    }


@pytest.mark.parametrize("field", ["includes", "excludes"])
@pytest.mark.parametrize("value", [["blog/*"], [], 0, False])
def test_a_sub_page_crawl_refuses_a_path_filter_that_is_not_text(field: str, value: object) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    with pytest.raises(WebsiteCrawlInputError, match=f"{field} must be a comma-separated string"):
        _gateway(handler).start_crawl(
            _credential(), "https://example.com", CrawlOptions(crawl_sub_pages=True, **{field: value})
        )


def test_a_credential_without_an_api_key_is_refused_before_any_request() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    with pytest.raises(WebsiteCrawlCredentialError, match="No API key provided"):
        _gateway(handler).start_crawl(_credential(api_key=None), "https://example.com", CrawlOptions())


def test_requests_are_bounded_and_never_retried() -> None:
    http = MockTransportHttp(lambda _: httpx.Response(200, json=_job("running")))
    gateway = WaterCrawlGateway(http=http)

    gateway.start_crawl(_credential(), "https://example.com", CrawlOptions())
    gateway.get_progress(_credential(), "job-1")

    assert [(sent.method, sent.max_retries, sent.stream_response) for sent in http.sent] == [
        ("POST", 0, False),
        ("GET", 0, False),
    ]
    assert all(sent.timeout == httpx.Timeout(30.0, connect=5.0) for sent in http.sent)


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
    ],
)
def test_reports_a_rejection_with_the_message_shown_to_callers(response: httpx.Response, message: str) -> None:
    with pytest.raises(WebsiteCrawlProviderError) as raised:
        _gateway(lambda _: response).start_crawl(_credential(), "https://example.com", CrawlOptions())

    assert str(raised.value) == message


def test_a_body_that_is_not_json_is_an_unusable_answer() -> None:
    response = httpx.Response(200, content=b"{not json", headers={"Content-Type": "application/json"})

    with pytest.raises(WebsiteCrawlProviderAnswerError) as raised:
        _gateway(lambda _: response).start_crawl(_credential(), "https://example.com", CrawlOptions())

    assert str(raised.value) == "Invalid JSON response from WaterCrawl"


def test_reports_a_server_error() -> None:
    with pytest.raises(WebsiteCrawlProviderError, match="500"):
        _gateway(lambda _: httpx.Response(500)).start_crawl(_credential(), "https://example.com", CrawlOptions())


def test_reports_a_network_failure() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    with pytest.raises(WebsiteCrawlProviderError, match="timed out"):
        _gateway(handler).start_crawl(_credential(), "https://example.com", CrawlOptions())


@pytest.mark.parametrize(
    ("remote_status", "status"),
    [("new", "active"), ("running", "active"), ("canceling", "error"), ("canceled", "error"), ("failed", "error")],
)
def test_maps_the_providers_status(remote_status: str, status: str) -> None:
    job = _job(remote_status, number_of_documents=2, options={"spider_options": {"page_limit": 7}})

    progress = _gateway(lambda _: httpx.Response(200, json=job)).get_progress(_credential(), "job-1")

    assert (progress.status, progress.total, progress.current) == (status, 7, 2)
    assert progress.pages == ()
    assert progress.elapsed_seconds == 0


def test_a_finished_job_reports_every_result_page_and_its_duration() -> None:
    result_pages: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == JOB_URL:
            return httpx.Response(200, json=_job("finished", duration="00:01:02.500000", number_of_documents=2))
        assert request.url.path == "/api/v1/core/crawl-requests/job-1/results/"
        assert request.url.params["prefetched"] == "true"
        page = int(request.url.params["page"])
        result_pages.append(page)
        if page == 1:
            return httpx.Response(200, json={"results": [_result("https://example.com/a", title="A")], "next": "more"})
        return httpx.Response(200, json={"results": [_result("https://example.com/b", title="B")], "next": None})

    progress = _gateway(handler).get_progress(_credential(), "job-1")

    assert result_pages == [1, 2]
    assert progress.status == "completed"
    assert progress.elapsed_seconds == 62.5
    assert progress.pages == (
        CrawledPage(title="A", description="Description", source_url="https://example.com/a", markdown="# Body"),
        CrawledPage(title="B", description="Description", source_url="https://example.com/b", markdown="# Body"),
    )


def test_prefers_the_open_graph_title() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == JOB_URL:
            return httpx.Response(200, json=_job("finished"))
        result = {"url": "https://example.com", "result": {"metadata": {"og:title": "OG", "title": "Plain"}}}
        return httpx.Response(200, json={"results": [result], "next": None})

    progress = _gateway(handler).get_progress(_credential(), "job-1")

    assert progress.pages == (
        CrawledPage(title="OG", description=None, source_url="https://example.com", markdown=None),
    )


def test_an_unknown_status_is_a_failure() -> None:
    with pytest.raises(WebsiteCrawlProviderAnswerError, match="Unknown WaterCrawl status: 'paused'"):
        _gateway(lambda _: httpx.Response(200, json=_job("paused"))).get_progress(_credential(), "job-1")


def test_a_result_that_was_not_prefetched_is_a_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == JOB_URL:
            return httpx.Response(200, json=_job("finished"))
        return httpx.Response(200, json={"results": [{"url": "u", "result": "https://files/x.json"}], "next": None})

    with pytest.raises(WebsiteCrawlProviderAnswerError, match="Invalid result object. Expected a dictionary."):
        _gateway(handler).get_progress(_credential(), "job-1")


def test_a_payload_without_a_status_is_a_failure() -> None:
    with pytest.raises(WebsiteCrawlProviderError):
        _gateway(lambda _: httpx.Response(200, json={"uuid": "job-1"})).get_progress(_credential(), "job-1")


def test_returns_the_jobs_copy_of_the_page() -> None:
    queries: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        queries.append(dict(request.url.params))
        return httpx.Response(200, json={"results": [_result("https://example.com/a", title="A")], "next": None})

    page = _gateway(handler).read_job_page(_credential(), "job-1", "https://example.com/a")

    assert page == CrawledPage(
        title="A", description="Description", source_url="https://example.com/a", markdown="# Body"
    )
    assert queries == [{"url": "https://example.com/a", "prefetched": "true", "page": "1", "page_size": "100"}]


def test_returns_none_when_the_job_does_not_contain_the_page() -> None:
    page = _gateway(lambda _: httpx.Response(200, json={"results": [], "next": None})).read_job_page(
        _credential(), "job-1", "https://example.com/missing"
    )

    assert page is None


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


def test_returns_the_first_result_of_the_status_stream() -> None:
    events = [
        {"type": "state", "data": {"status": "running"}},
        {"type": "result", "data": _result("https://example.com/a", title="A")},
        {"type": "result", "data": _result("https://example.com/b", title="B")},
    ]
    body = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
    stream = httpx.Response(200, text=body, headers={"Content-Type": "text/event-stream; charset=utf-8"})

    page = _gateway(_handler(stream)).scrape(_credential(), "https://example.com/a", only_main_content=False)

    assert page == CrawledPage(
        title="A", description="Description", source_url="https://example.com/a", markdown="# Body"
    )


def test_a_stream_without_a_result_is_a_failure() -> None:
    stream = httpx.Response(
        200, text='data: {"type": "state", "data": {}}\n\n', headers={"Content-Type": "text/event-stream"}
    )

    with pytest.raises(WebsiteCrawlProviderAnswerError, match="Invalid scrape response. Expected a JSON dictionary."):
        _gateway(_handler(stream)).scrape(_credential(), "https://example.com/a", only_main_content=False)


@pytest.mark.parametrize(
    ("stream", "error", "message"),
    [
        (httpx.Response(200, json={"status": "running"}), WebsiteCrawlProviderAnswerError, "Generator expected"),
        (httpx.Response(204), WebsiteCrawlProviderAnswerError, "Generator expected"),
        (
            httpx.Response(200, content=b"\x00", headers={"Content-Type": "application/octet-stream"}),
            WebsiteCrawlProviderAnswerError,
            "Generator expected",
        ),
        (
            httpx.Response(200, text="<html>", headers={"Content-Type": "text/html"}),
            WebsiteCrawlProviderError,
            "Unknown response type: text/html",
        ),
        (
            httpx.Response(200, content=b"{not json", headers={"Content-Type": "application/json"}),
            WebsiteCrawlProviderAnswerError,
            "Invalid JSON response from WaterCrawl",
        ),
    ],
)
def test_a_status_answer_that_is_not_a_stream_is_a_failure(
    stream: httpx.Response, error: type[WebsiteCrawlError], message: str
) -> None:
    with pytest.raises(error) as raised:
        _gateway(_handler(stream)).scrape(_credential(), "https://example.com/a", only_main_content=False)

    assert str(raised.value) == message


def test_the_status_stream_is_read_without_a_read_timeout() -> None:
    body = f"data: {json.dumps({'type': 'result', 'data': _result('https://example.com/a')})}\n\n"
    stream = httpx.Response(200, text=body, headers={"Content-Type": "text/event-stream"})
    http = MockTransportHttp(_handler(stream))

    WaterCrawlGateway(http=http).scrape(_credential(), "https://example.com/a", only_main_content=False)

    [_, status] = http.sent
    assert (status.method, status.max_retries, status.stream_response) == ("GET", 0, True)
    assert status.timeout == httpx.Timeout(None, connect=10.0)


def test_a_job_the_account_can_read_is_verified() -> None:
    _gateway(lambda _: httpx.Response(200, json=_job("running"))).verify_job(_credential(), "job-1")


def test_an_answer_about_another_job_is_not_proof() -> None:
    with pytest.raises(WebsiteCrawlJobError, match="Crawl job response does not match requested job"):
        _gateway(lambda _: httpx.Response(200, json=_job("running") | {"uuid": "job-2"})).verify_job(
            _credential(), "job-1"
        )


def test_a_job_the_account_cannot_read_is_not_verified() -> None:
    with pytest.raises(WebsiteCrawlProviderError, match="WaterCrawlBadRequestError"):
        _gateway(lambda _: httpx.Response(404, json={"message": "Not found"})).verify_job(_credential(), "job-1")
