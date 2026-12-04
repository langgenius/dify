"""Jina Reader gateway: single-page reads and adaptive multi-page crawls."""

from collections.abc import Mapping
from typing import Any

import httpx

from services.data_source.website_crawl.contracts import (
    CrawledPage,
    CrawlOptions,
    CrawlStatus,
    ProviderCrawlProgress,
    ProviderCrawlStart,
    ProviderCredential,
)
from services.data_source.website_crawl.errors import WebsiteCrawlInputError, WebsiteCrawlProviderError
from services.data_source.website_crawl.gateways.http import provider_failures

_READER_URL = "https://r.jina.ai"
_ADAPTIVE_CRAWL_URL = "https://adaptivecrawl-kir3wx7b3a-uc.a.run.app"
_ADAPTIVE_CRAWL_STATUS_URL = "https://adaptivecrawlstatus-kir3wx7b3a-uc.a.run.app"
_STATUSES = frozenset({"active", "pending", "processing", "running", "completed", "failed", "cancelled"})


class JinaReaderGateway:
    """Calls Jina's fixed endpoints through pooled clients with bounded timeouts."""

    def __init__(self, *, reader_client: httpx.Client, adaptive_crawl_client: httpx.Client) -> None:
        self._reader_client = reader_client
        self._adaptive_crawl_client = adaptive_crawl_client

    def start_crawl(self, credential: ProviderCredential, url: str, options: CrawlOptions) -> ProviderCrawlStart:
        with provider_failures():
            if not options.crawl_sub_pages:
                response = self._read(credential, url)
                if response.json().get("code") != 200:
                    raise WebsiteCrawlProviderError("Failed to crawl:")
                return ProviderCrawlStart(status=CrawlStatus.ACTIVE, page=_single_page(response.json().get("data")))
            response = self._adaptive_crawl_client.post(
                _ADAPTIVE_CRAWL_URL,
                json={"url": url, "maxPages": options.limit, "useSitemap": options.use_sitemap},
                headers=_json_headers(credential),
            )
            if response.json().get("code") != 200:
                raise WebsiteCrawlProviderError("Failed to crawl")
            return ProviderCrawlStart(status=CrawlStatus.ACTIVE, job_id=response.json().get("data", {}).get("taskId"))

    def get_progress(self, credential: ProviderCredential, job_id: str) -> ProviderCrawlProgress:
        with provider_failures():
            data = self._job(credential, {"taskId": job_id}, job_id)
            status = data.get("status")
            if status not in _STATUSES:
                raise WebsiteCrawlProviderError("Invalid Jina Reader crawl status response")
            urls = data.get("urls", [])
            processed = data.get("processed", {})
            failed = data.get("failed", {})
            if not isinstance(urls, list) or not isinstance(processed, dict) or not isinstance(failed, dict):
                raise WebsiteCrawlProviderError("Invalid Jina Reader crawl status response")
            pages: tuple[CrawledPage, ...] = ()
            if status == CrawlStatus.COMPLETED:
                pages = tuple(
                    CrawledPage(
                        title=item.get("data", {}).get("title"),
                        description=item.get("data", {}).get("description"),
                        source_url=item.get("data", {}).get("url"),
                        markdown=item.get("data", {}).get("content"),
                    )
                    for item in self._processed(credential, job_id, list(processed.keys())).values()
                )
            return ProviderCrawlProgress(
                status=status,
                total=len(urls),
                current=len(processed) + len(failed),
                pages=pages,
                elapsed_seconds=data.get("duration", 0) / 1000,
            )

    def read_page(self, credential: ProviderCredential, job_id: str, url: str) -> CrawledPage | None:
        with provider_failures():
            if not job_id:
                return _page(_response_data(self._read(credential, url), expected_job_id=""))
            status = self._job(credential, {"taskId": job_id}, job_id)
            if status.get("status") != CrawlStatus.COMPLETED:
                raise WebsiteCrawlProviderError("Crawl job is not completed")
            processed = self._processed(credential, job_id, list(status.get("processed", {}).keys()))
            for item in processed.values():
                if item.get("data", {}).get("url") == url:
                    return _page(dict(item.get("data", {})))
            return None

    def scrape(self, credential: ProviderCredential, url: str, *, only_main_content: bool) -> CrawledPage:
        raise WebsiteCrawlInputError("Invalid provider")

    def verify_job(self, credential: ProviderCredential, job_id: str) -> None:
        # The adaptive crawl status endpoint is not authenticated per account, so it proves no ownership.
        raise WebsiteCrawlInputError("Invalid provider")

    def _read(self, credential: ProviderCredential, url: str) -> httpx.Response:
        return self._reader_client.get(
            f"{_READER_URL}/{url}",
            headers={"Accept": "application/json", "Authorization": f"Bearer {credential.api_key}"},
        )

    def _job(self, credential: ProviderCredential, request: dict[str, Any], job_id: str) -> dict[str, Any]:
        response = self._adaptive_crawl_client.post(
            _ADAPTIVE_CRAWL_STATUS_URL, headers=_json_headers(credential), json=request
        )
        return _response_data(response, expected_job_id=job_id)

    def _processed(self, credential: ProviderCredential, job_id: str, urls: list[str]) -> dict[str, Any]:
        data = self._job(credential, {"taskId": job_id, "urls": urls}, job_id)
        processed = data.get("processed", {})
        if not isinstance(processed, dict):
            raise WebsiteCrawlProviderError("Invalid Jina Reader crawl data response")
        return processed


def _json_headers(credential: ProviderCredential) -> dict[str, str]:
    return {"Content-Type": "application/json", "Authorization": f"Bearer {credential.api_key}"}


def _response_data(response: httpx.Response, *, expected_job_id: str) -> dict[str, Any]:
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("code") != 200:
        raise WebsiteCrawlProviderError("Invalid Jina Reader response")
    data = payload.get("data")
    if not isinstance(data, dict) or not data:
        raise WebsiteCrawlProviderError("Invalid Jina Reader response")
    response_job_id = data.get("_id", data.get("taskId"))
    # Adaptive status returns the task identity as `_id`; older proxies may use `taskId`. Bind either exactly.
    if expected_job_id and response_job_id is not None and response_job_id != expected_job_id:
        raise WebsiteCrawlProviderError("Jina Reader response does not match requested job")
    return data


def _page(data: dict[str, Any]) -> CrawledPage:
    return CrawledPage(
        title=data.get("title"),
        description=data.get("description"),
        source_url=data.get("url"),
        markdown=data.get("content", ""),
    )


def _single_page(page: object) -> Mapping[str, object]:
    """Accept a provider's single page, keeping the extra fields the provider sent."""
    if not isinstance(page, Mapping):
        raise WebsiteCrawlProviderError("Invalid crawled page")
    for field in ("title", "description", "url", "content"):
        value = page.get(field)
        if value is not None and not isinstance(value, str):
            raise WebsiteCrawlProviderError("Invalid crawled page")
    return dict(page)
