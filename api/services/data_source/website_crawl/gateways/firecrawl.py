"""Firecrawl gateway. API reference: https://docs.firecrawl.dev/api-reference"""

import json
import time
from collections.abc import Callable
from enum import StrEnum
from typing import Any

import httpx

from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.contracts import (
    CrawledPage,
    CrawlOptions,
    CrawlStatus,
    ProviderCrawlProgress,
    ProviderCrawlStart,
    ProviderCredential,
)
from services.data_source.website_crawl.errors import (
    WebsiteCrawlCredentialError,
    WebsiteCrawlJobError,
    WebsiteCrawlProviderError,
)
from services.data_source.website_crawl.gateways.http import SsrfSafeHttp, json_object, provider_failures

# Bound connect/read so a stalled Firecrawl endpoint fails fast instead of pinning a worker.
_REQUEST_TIMEOUT = httpx.Timeout(30.0, connect=5.0)
_RETRIES = 3
_BACKOFF_FACTOR = 0.5
_INVALID_RESPONSE = "Invalid Firecrawl response"


class _JobState(StrEnum):
    """The job states that show a job exists and the credential's account can see it."""

    ACTIVE = "active"
    PENDING = "pending"
    PROCESSING = "processing"
    RUNNING = "running"
    SCRAPING = "scraping"
    COMPLETED = "completed"
    ERROR = "error"
    FAILED = "failed"
    CANCELLED = "cancelled"
    CANCELED = "canceled"


class FirecrawlGateway:
    def __init__(self, *, http: SsrfSafeHttp, sleep: Callable[[float], None] = time.sleep) -> None:
        self._http = http
        self._sleep = sleep

    def start_crawl(self, credential: ProviderCredential, url: str, options: CrawlOptions) -> ProviderCrawlStart:
        base_url = _base_url(credential)
        # Path filters apply to a sub-page crawl only; a single-page crawl never reads them.
        params: dict[str, Any] = {
            "includePaths": options.include_paths() if options.crawl_sub_pages else [],
            "excludePaths": options.exclude_paths() if options.crawl_sub_pages else [],
            "limit": options.limit if options.crawl_sub_pages else 1,
            "scrapeOptions": {"onlyMainContent": options.only_main_content},
        }
        # Optional prompt for Firecrawl v2 crawl-params compatibility.
        if options.prompt:
            params["prompt"] = options.prompt
        with provider_failures():
            response = self._post(f"{base_url}/v2/crawl", {"url": url, **params}, credential)
            if response.status_code != 200:
                _raise_rejection(response, "start crawl job")
            return ProviderCrawlStart(status=CrawlStatus.ACTIVE, job_id=_object(response).get("id"))

    def get_progress(self, credential: ProviderCredential, job_id: str) -> ProviderCrawlProgress:
        base_url = _base_url(credential)
        with provider_failures():
            response = self._get(f"{base_url}/v2/crawl/{job_id}", credential)
            if response.status_code != 200:
                _raise_rejection(response, "check crawl status")
            payload = _object(response)
            # The state is reported to callers in Firecrawl's own words, so it is not narrowed here.
            status: Any = payload.get("status")
            # A null count reads as zero, so it cannot bypass the no-page guard.
            total = _count(payload, "total")
            pages: tuple[CrawledPage, ...] = ()
            if status == CrawlStatus.COMPLETED:
                if total <= 0:
                    raise WebsiteCrawlProviderError("Failed to check crawl status. Error: No page found")
                pages = self._collect_all_pages(payload, total, credential)
            return ProviderCrawlProgress(
                status=status,
                total=total,
                current=_count(payload, "completed"),
                pages=pages,
            )

    def scrape(self, credential: ProviderCredential, url: str, *, only_main_content: bool) -> CrawledPage:
        request = {"url": url, "formats": ["markdown"], "onlyMainContent": only_main_content, "timeout": 30000}
        base_url = _base_url(credential)
        with provider_failures():
            response = self._post(f"{base_url}/v2/scrape", request, credential)
            if response.status_code == 200:
                return _page(json_object(_object(response).get("data"), invalid=_INVALID_RESPONSE))
            if response.status_code in {402, 409, 500, 429, 408}:
                _raise_rejection(response, "scrape URL")
            raise WebsiteCrawlProviderError(f"Failed to scrape URL. Status code: {response.status_code}")

    def verify_job(self, credential: ProviderCredential, job_id: str) -> None:
        status = self.get_progress(credential, job_id).status
        if not isinstance(status, str) or status not in _JobState:
            raise WebsiteCrawlJobError("Invalid crawl status response")

    def _collect_all_pages(
        self, first_page: dict[str, Any], total: int, credential: ProviderCredential
    ) -> tuple[CrawledPage, ...]:
        """Collect every result page by following pagination links.

        Any failed page request fails the whole read, so partial data never contradicts the reported total.
        Pages processed are capped at ``total`` to stop a server that keeps returning a ``next`` link.
        """
        pages: list[CrawledPage] = []
        current_page: dict[str, Any] | None = first_page
        pages_processed = 0
        while current_page is not None:
            items = current_page.get("data", [])
            if not isinstance(items, list):
                raise WebsiteCrawlProviderError(_INVALID_RESPONSE)
            pages.extend(
                _page(item) for item in items if isinstance(item, dict) and "metadata" in item and "markdown" in item
            )
            next_url = current_page.get("next")
            pages_processed += 1
            if next_url and pages_processed < total:
                if not isinstance(next_url, str):
                    raise WebsiteCrawlProviderError(_INVALID_RESPONSE)
                response = self._get(next_url, credential)
                if response.status_code != 200:
                    _raise_rejection(response, "fetch next crawl page")
                current_page = _object(response)
            else:
                current_page = None
        return tuple(pages)

    def _post(self, url: str, data: dict[str, Any], credential: ProviderCredential) -> httpx.Response:
        return self._with_retries(
            lambda: self._http.post(
                url, headers=_headers(credential), json=data, timeout=_REQUEST_TIMEOUT, max_retries=0
            )
        )

    def _get(self, url: str, credential: ProviderCredential) -> httpx.Response:
        return self._with_retries(
            lambda: self._http.get(url, headers=_headers(credential), timeout=_REQUEST_TIMEOUT, max_retries=0)
        )

    def _with_retries(self, send: Callable[[], httpx.Response]) -> httpx.Response:
        """Retry a bad-gateway answer with backoff; return the last response when retries run out."""
        response = send()
        attempt = 0
        while response.status_code == 502 and attempt < _RETRIES:
            self._sleep(_BACKOFF_FACTOR * (2**attempt))
            if attempt < _RETRIES - 1:
                response = send()
            attempt += 1
        return response


def _base_url(credential: ProviderCredential) -> str:
    base_url = credential.base_url or WebsiteCrawlProvider.FIRECRAWL.traits.default_base_url
    if credential.api_key is None and base_url == WebsiteCrawlProvider.FIRECRAWL.traits.default_base_url:
        raise WebsiteCrawlCredentialError("No API key provided")
    # Exactly one slash between base and path, regardless of the configured base URL.
    return base_url.rstrip("/")


def _headers(credential: ProviderCredential) -> dict[str, str]:
    return {"Content-Type": "application/json", "Authorization": f"Bearer {credential.api_key}"}


def _object(response: httpx.Response) -> dict[str, Any]:
    return json_object(response.json(), invalid=_INVALID_RESPONSE)


def _count(payload: dict[str, Any], field: str) -> int:
    value = payload.get(field) or 0
    if not isinstance(value, int):
        raise WebsiteCrawlProviderError(_INVALID_RESPONSE)
    return value


def _page(item: dict[str, Any]) -> CrawledPage:
    metadata = json_object(item.get("metadata", {}), invalid=_INVALID_RESPONSE)
    return CrawledPage(
        title=metadata.get("title"),
        description=metadata.get("description"),
        source_url=metadata.get("sourceURL"),
        markdown=item.get("markdown"),
    )


def _raise_rejection(response: httpx.Response, action: str) -> None:
    error_message = response.text or "Unknown error occurred"
    try:
        payload = response.json()
    except json.JSONDecodeError:
        payload = None
    if isinstance(payload, dict):
        error_message = payload.get("error") or payload.get("message") or error_message
    raise WebsiteCrawlProviderError(f"Failed to {action}. Status code: {response.status_code}. Error: {error_message}")
