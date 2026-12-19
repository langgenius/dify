"""Console website crawl handlers: payload mapping, response shapes, and error translation."""

from collections.abc import Callable
from dataclasses import dataclass, field
from inspect import unwrap

import pytest
from flask import Flask
from werkzeug.exceptions import UnprocessableEntity

from controllers.console.datasets import website as module
from controllers.console.datasets.error import WebsiteCrawlCredentialRequestError, WebsiteCrawlRequestError
from controllers.console.datasets.website import (
    WebsiteCrawlApi,
    WebsiteCrawlPayload,
    WebsiteCrawlStatusApi,
    WebsiteCrawlStatusQuery,
)
from domain.website_crawl.provider import WebsiteCrawlProvider
from machinery.context import RequestContext
from services.credentials.refresh import CredentialRefreshUnavailableError
from services.data_source.website_crawl.contracts import (
    CrawledPage,
    CrawlOptions,
    CrawlProgress,
    CrawlStarted,
    PageCrawled,
    StartCrawlCommand,
)
from services.data_source.website_crawl.errors import (
    WebsiteCrawlCredentialError,
    WebsiteCrawlInputError,
    WebsiteCrawlJobError,
    WebsiteCrawlProviderError,
    WebsiteCrawlStorageError,
)


@dataclass
class RecordingCrawlService:
    crawl_result: CrawlStarted | PageCrawled = field(
        default_factory=lambda: CrawlStarted(status="active", job_id="job")
    )
    status_result: CrawlProgress = field(
        default_factory=lambda: CrawlProgress(status="active", job_id="job", total=0, current=0, data=())
    )
    error: Exception | None = None
    crawl_calls: list[tuple[RequestContext, StartCrawlCommand]] = field(default_factory=list)
    status_calls: list[tuple[RequestContext, str, str]] = field(default_factory=list)

    def start_crawl(self, context: RequestContext, command: StartCrawlCommand) -> CrawlStarted | PageCrawled:
        self.crawl_calls.append((context, command))
        if self.error is not None:
            raise self.error
        return self.crawl_result

    def get_crawl_status(
        self, context: RequestContext, *, provider: WebsiteCrawlProvider, job_id: str
    ) -> CrawlProgress:
        self.status_calls.append((context, provider, job_id))
        if self.error is not None:
            raise self.error
        return self.status_result


@dataclass(frozen=True)
class _DataSourceServices:
    website_crawl: RecordingCrawlService


@dataclass(frozen=True)
class _ApplicationServices:
    data_sources: _DataSourceServices


@pytest.fixture
def app() -> Flask:
    app = Flask("test_website_crawl")
    app.config["TESTING"] = True
    return app


@pytest.fixture
def request_context() -> RequestContext:
    return RequestContext(
        request_id="request-1",
        trace_id=None,
        account_id="account-1",
        active_workspace_id="tenant-1",
    )


@pytest.fixture
def crawl_service(monkeypatch: pytest.MonkeyPatch) -> RecordingCrawlService:
    service = RecordingCrawlService()
    services = _ApplicationServices(data_sources=_DataSourceServices(website_crawl=service))
    monkeypatch.setattr(module, "application_services", lambda: services)
    return service


def _after_admission(view: Callable[..., object]) -> Callable[..., object]:
    """Return the handler as admission calls it: request validation still applies."""
    handler = view
    while hasattr(handler, "__wrapped__") and hasattr(handler.__wrapped__, "__wrapped__"):
        handler = handler.__wrapped__
    return handler


def test_starts_a_crawl_for_the_admitted_workspace(
    app: Flask, request_context: RequestContext, crawl_service: RecordingCrawlService
) -> None:
    payload = WebsiteCrawlPayload(provider="firecrawl", url="https://example.com", options={"limit": 3})
    crawl_service.crawl_result = CrawlStarted(status="active", job_id="job-1")

    with app.test_request_context("/"):
        result, status = unwrap(WebsiteCrawlApi.post)(WebsiteCrawlApi(), payload, request_context)

    assert status == 200
    assert result == {"status": "active", "job_id": "job-1"}
    assert crawl_service.crawl_calls == [
        (
            request_context,
            StartCrawlCommand(
                provider=WebsiteCrawlProvider.FIRECRAWL, url="https://example.com", options=CrawlOptions(limit=3)
            ),
        )
    ]


def test_single_page_response_preserves_nullable_and_extra_fields(
    app: Flask, request_context: RequestContext, crawl_service: RecordingCrawlService
) -> None:
    payload = WebsiteCrawlPayload(provider="jinareader", url="https://example.com", options={"crawl_sub_pages": False})
    crawl_service.crawl_result = PageCrawled(
        status="active",
        data={"title": None, "url": "https://example.com", "content": None, "language": "en"},
    )

    with app.test_request_context("/"):
        result, status = unwrap(WebsiteCrawlApi.post)(WebsiteCrawlApi(), payload, request_context)

    assert status == 200
    assert result == {
        "status": "active",
        "data": {"title": None, "url": "https://example.com", "content": None, "language": "en"},
    }


@pytest.mark.parametrize(
    "error",
    [
        WebsiteCrawlInputError("Invalid provider"),
        WebsiteCrawlJobError("Invalid crawl job ID"),
        WebsiteCrawlProviderError("Failed to crawl URL. Status code: 402"),
        WebsiteCrawlStorageError("Error saving crawl data: disk full"),
        CredentialRefreshUnavailableError(),
    ],
)
def test_reports_each_crawl_failure_with_its_message(
    app: Flask,
    request_context: RequestContext,
    crawl_service: RecordingCrawlService,
    error: Exception,
) -> None:
    payload = WebsiteCrawlPayload(provider="firecrawl", url="https://example.com", options={"limit": 1})
    crawl_service.error = error

    with app.test_request_context("/"), pytest.raises(WebsiteCrawlRequestError) as raised:
        unwrap(WebsiteCrawlApi.post)(WebsiteCrawlApi(), payload, request_context)

    assert raised.value.code == 500
    assert raised.value.error_code == "crawl_failed"
    assert raised.value.description == str(error)


@pytest.mark.parametrize(
    "error",
    [
        WebsiteCrawlCredentialError("No API key provided"),
        WebsiteCrawlCredentialError("Failed to refresh datasource credentials for provider firecrawl"),
    ],
)
def test_reports_a_credential_the_workspace_must_fix_as_a_bad_request(
    app: Flask,
    request_context: RequestContext,
    crawl_service: RecordingCrawlService,
    error: WebsiteCrawlCredentialError,
) -> None:
    payload = WebsiteCrawlPayload(provider="firecrawl", url="https://example.com", options={"limit": 1})
    crawl_service.error = error

    with app.test_request_context("/"), pytest.raises(WebsiteCrawlCredentialRequestError) as raised:
        unwrap(WebsiteCrawlApi.post)(WebsiteCrawlApi(), payload, request_context)

    assert raised.value.code == 400
    assert raised.value.error_code == "crawl_credential_invalid"
    assert raised.value.description == str(error)


def test_website_crawl_api_does_not_disguise_an_unexpected_failure_as_a_crawl_failure(
    app: Flask, request_context: RequestContext, crawl_service: RecordingCrawlService
) -> None:
    payload = WebsiteCrawlPayload(provider="firecrawl", url="https://example.com", options={"limit": 1})
    crawl_service.error = RuntimeError("programming error")

    with app.test_request_context("/"), pytest.raises(RuntimeError, match="programming error"):
        unwrap(WebsiteCrawlApi.post)(WebsiteCrawlApi(), payload, request_context)


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        # The options each console crawl page sends; Jina Reader keeps an unset depth as an empty string.
        (
            {
                "crawl_sub_pages": True,
                "only_main_content": True,
                "includes": "",
                "excludes": "",
                "limit": 10,
                "max_depth": "",
                "use_sitemap": True,
            },
            CrawlOptions(crawl_sub_pages=True, only_main_content=True, includes="", excludes="", limit=10),
        ),
        (
            {"limit": 5, "max_depth": 2, "prompt": "only docs", "unknown": None},
            CrawlOptions(limit=5, max_depth=2, prompt="only docs"),
        ),
    ],
)
def test_passes_the_validated_options_to_the_use_case(
    app: Flask,
    request_context: RequestContext,
    crawl_service: RecordingCrawlService,
    options: dict[str, object],
    expected: CrawlOptions,
) -> None:
    payload = {"provider": "firecrawl", "url": "https://example.com", "options": options}

    with app.test_request_context("/", method="POST", json=payload):
        _after_admission(WebsiteCrawlApi.post)(WebsiteCrawlApi(), request_context)

    [(_, command)] = crawl_service.crawl_calls
    assert command == StartCrawlCommand(
        provider=WebsiteCrawlProvider.FIRECRAWL, url="https://example.com", options=expected
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"provider": "unknown", "url": "https://example.com", "options": {"limit": 1}},
        {"provider": "firecrawl", "options": {"limit": 1}},
        {"provider": "firecrawl", "url": "https://example.com"},
        {"provider": "firecrawl", "url": "https://example.com", "options": {}},
        {"provider": "firecrawl", "url": "", "options": {"limit": 1}},
        {"provider": "firecrawl", "url": "not-a-url", "options": {"limit": 1}},
        {"provider": "firecrawl", "url": "ftp://example.com", "options": {"limit": 1}},
        {"provider": "firecrawl", "url": "https://example.com", "options": {"crawl_sub_pages": "true"}},
        {"provider": "firecrawl", "url": "https://example.com", "options": {"only_main_content": 1}},
        {"provider": "firecrawl", "url": "https://example.com", "options": {"use_sitemap": None}},
        {"provider": "firecrawl", "url": "https://example.com", "options": {"includes": ["blog/*"]}},
        {"provider": "firecrawl", "url": "https://example.com", "options": {"limit": "many"}},
        {"provider": "firecrawl", "url": "https://example.com", "options": {"limit": True}},
        {"provider": "firecrawl", "url": "https://example.com", "options": {"max_depth": "two"}},
        {"provider": "firecrawl", "url": "https://example.com", "options": ["limit"]},
    ],
)
def test_rejects_an_invalid_payload_before_calling_the_use_case(
    app: Flask,
    request_context: RequestContext,
    crawl_service: RecordingCrawlService,
    payload: dict[str, object],
) -> None:
    with app.test_request_context("/", method="POST", json=payload), pytest.raises(UnprocessableEntity):
        _after_admission(WebsiteCrawlApi.post)(WebsiteCrawlApi(), request_context)

    assert crawl_service.crawl_calls == []


def test_reports_progress_for_the_admitted_workspace(
    app: Flask, request_context: RequestContext, crawl_service: RecordingCrawlService
) -> None:
    query = WebsiteCrawlStatusQuery(provider="firecrawl")
    crawl_service.status_result = CrawlProgress(
        status="completed",
        job_id="job-123",
        total=1,
        current=1,
        data=(CrawledPage(title=None, description=None, source_url=None, markdown=None),),
    )

    with app.test_request_context("/?provider=firecrawl"):
        result, status = unwrap(WebsiteCrawlStatusApi.get)(WebsiteCrawlStatusApi(), query, request_context, "job-123")

    assert status == 200
    assert result == {
        "status": "completed",
        "job_id": "job-123",
        "total": 1,
        "current": 1,
        "data": [{"title": None, "description": None, "source_url": None, "markdown": None}],
    }
    assert crawl_service.status_calls == [(request_context, "firecrawl", "job-123")]


@pytest.mark.parametrize("time_consuming", ["12.34", 7.5])
def test_includes_elapsed_time_in_the_form_the_provider_reports_it(
    app: Flask,
    request_context: RequestContext,
    crawl_service: RecordingCrawlService,
    time_consuming: str | float,
) -> None:
    query = WebsiteCrawlStatusQuery(provider="watercrawl")
    crawl_service.status_result = CrawlProgress(
        status="completed", job_id="job-123", total=0, current=0, data=(), time_consuming=time_consuming
    )

    with app.test_request_context("/?provider=watercrawl"):
        result, _ = unwrap(WebsiteCrawlStatusApi.get)(WebsiteCrawlStatusApi(), query, request_context, "job-123")

    assert result["time_consuming"] == time_consuming


def test_reports_a_job_failure_with_its_message(
    app: Flask, request_context: RequestContext, crawl_service: RecordingCrawlService
) -> None:
    query = WebsiteCrawlStatusQuery(provider="firecrawl")
    crawl_service.error = WebsiteCrawlJobError("Crawl job not found")

    with app.test_request_context("/?provider=firecrawl"), pytest.raises(WebsiteCrawlRequestError) as raised:
        unwrap(WebsiteCrawlStatusApi.get)(WebsiteCrawlStatusApi(), query, request_context, "job-123")

    assert raised.value.error_code == "crawl_failed"
    assert raised.value.description == "Crawl job not found"


def test_reports_a_progress_read_with_a_credential_the_workspace_must_fix_as_a_bad_request(
    app: Flask, request_context: RequestContext, crawl_service: RecordingCrawlService
) -> None:
    query = WebsiteCrawlStatusQuery(provider="firecrawl")
    crawl_service.error = WebsiteCrawlCredentialError("No API key provided")

    with app.test_request_context("/?provider=firecrawl"), pytest.raises(WebsiteCrawlCredentialRequestError) as raised:
        unwrap(WebsiteCrawlStatusApi.get)(WebsiteCrawlStatusApi(), query, request_context, "job-123")

    assert raised.value.code == 400
    assert raised.value.description == "No API key provided"


def test_website_crawl_status_api_does_not_disguise_an_unexpected_failure_as_a_crawl_failure(
    app: Flask, request_context: RequestContext, crawl_service: RecordingCrawlService
) -> None:
    query = WebsiteCrawlStatusQuery(provider="firecrawl")
    crawl_service.error = RuntimeError("programming error")

    with app.test_request_context("/?provider=firecrawl"), pytest.raises(RuntimeError, match="programming error"):
        unwrap(WebsiteCrawlStatusApi.get)(WebsiteCrawlStatusApi(), query, request_context, "job-123")


def test_rejects_an_unknown_provider_before_calling_the_use_case(
    app: Flask, request_context: RequestContext, crawl_service: RecordingCrawlService
) -> None:
    with app.test_request_context("/?provider=unknown"), pytest.raises(UnprocessableEntity):
        _after_admission(WebsiteCrawlStatusApi.get)(WebsiteCrawlStatusApi(), request_context, job_id="job-123")

    assert crawl_service.status_calls == []
