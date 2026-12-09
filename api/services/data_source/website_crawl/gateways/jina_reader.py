"""Jina Reader gateway: single-page reads and adaptive multi-page crawls."""

from collections.abc import Mapping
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
    WebsiteCrawlJobError,
    WebsiteCrawlProviderAnswerError,
    WebsiteCrawlProviderError,
)
from services.data_source.website_crawl.gateways.http import json_object, provider_failures

_READER_URL = "https://r.jina.ai"
_ADAPTIVE_CRAWL_URL = WebsiteCrawlProvider.JINA_READER.traits.default_base_url
_ADAPTIVE_CRAWL_STATUS_URL = "https://adaptivecrawlstatus-kir3wx7b3a-uc.a.run.app"
_INVALID_RESPONSE = "Invalid Jina Reader response"
_INVALID_STATUS_RESPONSE = "Invalid Jina Reader crawl status response"
_INVALID_DATA_RESPONSE = "Invalid Jina Reader crawl data response"


class _JobState(StrEnum):
    """The adaptive crawl states this gateway accepts. They are reported to callers as sent."""

    ACTIVE = "active"
    PENDING = "pending"
    PROCESSING = "processing"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JinaReaderGateway:
    """Calls Jina's fixed endpoints through pooled clients with bounded timeouts."""

    def __init__(self, *, reader_client: httpx.Client, adaptive_crawl_client: httpx.Client) -> None:
        self._reader_client = reader_client
        self._adaptive_crawl_client = adaptive_crawl_client

    def start_crawl(self, credential: ProviderCredential, url: str, options: CrawlOptions) -> ProviderCrawlStart:
        """Start a crawl with the workspace credential, returning a validated page or an adaptive job.

        Single-page rejections expose only a short printable provider message or a concise fallback.
        """
        with provider_failures():
            if not options.crawl_sub_pages:
                response = self._read(credential, url)
                fallback = "Jina Reader failed to crawl the page."
                try:
                    payload = response.json()
                except ValueError as error:
                    raise WebsiteCrawlProviderAnswerError(fallback) from error
                if not isinstance(payload, dict):
                    raise WebsiteCrawlProviderAnswerError(fallback)
                if payload.get("code") == 200:
                    return ProviderCrawlStart(status=CrawlStatus.ACTIVE, page=_single_page(payload.get("data")))

                message = payload.get("message")
                if isinstance(message, str):
                    message = message.strip()
                    if 0 < len(message) <= 256 and message.isprintable():
                        raise WebsiteCrawlProviderAnswerError(message)
                raise WebsiteCrawlProviderAnswerError(fallback)

            response = self._adaptive_crawl_client.post(
                _ADAPTIVE_CRAWL_URL,
                json={"url": url, "maxPages": options.limit, "useSitemap": options.use_sitemap},
                headers=_json_headers(credential),
            )
            payload = json_object(response.json(), invalid=_INVALID_RESPONSE)
            if payload.get("code") != 200:
                raise WebsiteCrawlProviderAnswerError("Failed to crawl")
            data = json_object(payload.get("data", {}), invalid=_INVALID_RESPONSE)
            return ProviderCrawlStart(status=CrawlStatus.ACTIVE, job_id=data.get("taskId"))

    def get_progress(self, credential: ProviderCredential, job_id: str) -> ProviderCrawlProgress:
        with provider_failures():
            data = self._job(credential, {"taskId": job_id}, job_id)
            status = data.get("status")
            if not isinstance(status, str) or status not in _JobState:
                raise WebsiteCrawlProviderAnswerError(_INVALID_STATUS_RESPONSE)
            urls = data.get("urls", [])
            processed = data.get("processed", {})
            failed = data.get("failed", {})
            if not isinstance(urls, list) or not isinstance(processed, dict) or not isinstance(failed, dict):
                raise WebsiteCrawlProviderAnswerError(_INVALID_STATUS_RESPONSE)
            duration = data.get("duration", 0)
            if not isinstance(duration, int | float):
                raise WebsiteCrawlProviderError(_INVALID_STATUS_RESPONSE)
            pages: tuple[CrawledPage, ...] = ()
            if status == CrawlStatus.COMPLETED:
                pages = tuple(
                    _job_page(item) for item in self._processed(credential, job_id, list(processed.keys())).values()
                )
            return ProviderCrawlProgress(
                status=status,
                total=len(urls),
                current=len(processed) + len(failed),
                pages=pages,
                elapsed_seconds=duration / 1000,
            )

    def scrape(self, credential: ProviderCredential, url: str, *, only_main_content: bool) -> CrawledPage:
        """Read one page afresh. Jina Reader has no main-content switch."""
        with provider_failures():
            return _page(_response_data(self._read(credential, url), expected_job_id=""))

    def read_job_page(self, credential: ProviderCredential, job_id: str, url: str) -> CrawledPage | None:
        with provider_failures():
            status = self._job(credential, {"taskId": job_id}, job_id)
            if status.get("status") != CrawlStatus.COMPLETED:
                raise WebsiteCrawlJobError("Crawl job is not completed")
            done = json_object(status.get("processed", {}), invalid=_INVALID_STATUS_RESPONSE)
            pages = (_item_data(item) for item in self._processed(credential, job_id, list(done.keys())).values())
            return next((_page(page) for page in pages if page.get("url") == url), None)

    def _read(self, credential: ProviderCredential, url: str) -> httpx.Response:
        """Read one page anonymously when the API key is missing or blank, returning the raw response."""
        headers = {"Accept": "application/json"}
        api_key = (credential.api_key or "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        return self._reader_client.get(f"{_READER_URL}/{url}", headers=headers)

    def _job(self, credential: ProviderCredential, request: dict[str, Any], job_id: str) -> dict[str, Any]:
        response = self._adaptive_crawl_client.post(
            _ADAPTIVE_CRAWL_STATUS_URL, headers=_json_headers(credential), json=request
        )
        return _response_data(response, expected_job_id=job_id)

    def _processed(self, credential: ProviderCredential, job_id: str, urls: list[str]) -> dict[str, Any]:
        data = self._job(credential, {"taskId": job_id, "urls": urls}, job_id)
        processed = data.get("processed", {})
        if not isinstance(processed, dict):
            raise WebsiteCrawlProviderAnswerError(_INVALID_DATA_RESPONSE)
        return processed


def _json_headers(credential: ProviderCredential) -> dict[str, str]:
    return {"Content-Type": "application/json", "Authorization": f"Bearer {credential.api_key}"}


def _response_data(response: httpx.Response, *, expected_job_id: str) -> dict[str, Any]:
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("code") != 200:
        raise WebsiteCrawlProviderAnswerError(_INVALID_RESPONSE)
    data = payload.get("data")
    if not isinstance(data, dict) or not data:
        raise WebsiteCrawlProviderAnswerError(_INVALID_RESPONSE)
    response_job_id = data.get("_id", data.get("taskId"))
    # Adaptive status returns the task identity as `_id`; older proxies may use `taskId`. Bind either exactly.
    if expected_job_id and response_job_id is not None and response_job_id != expected_job_id:
        raise WebsiteCrawlProviderAnswerError("Jina Reader response does not match requested job")
    return data


def _item_data(item: object) -> dict[str, Any]:
    """The page fields of one processed item of a job."""
    return json_object(
        json_object(item, invalid=_INVALID_DATA_RESPONSE).get("data", {}), invalid=_INVALID_DATA_RESPONSE
    )


def _job_page(item: object) -> CrawledPage:
    """One processed page of a job, as the crawl status reports it."""
    data = _item_data(item)
    return CrawledPage(
        title=data.get("title"),
        description=data.get("description"),
        source_url=data.get("url"),
        markdown=data.get("content"),
    )


def _page(data: dict[str, Any]) -> CrawledPage:
    """One page read for indexing. A page without content reads as empty."""
    return CrawledPage(
        title=data.get("title"),
        description=data.get("description"),
        source_url=data.get("url"),
        markdown=data.get("content", ""),
    )


def _single_page(page: object) -> Mapping[str, object]:
    """Accept a provider's single page, keeping the extra fields the provider sent."""
    if not isinstance(page, Mapping):
        raise WebsiteCrawlProviderAnswerError("Invalid crawled page")
    for field in ("title", "description", "url", "content"):
        value = page.get(field)
        if value is not None and not isinstance(value, str):
            raise WebsiteCrawlProviderAnswerError("Invalid crawled page")
    return dict(page)
