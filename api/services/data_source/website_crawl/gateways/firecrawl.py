"""Firecrawl gateway. API reference: https://docs.firecrawl.dev/api-reference"""

import json
import time
from collections.abc import Callable
from typing import Any

import httpx

from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.contracts import (
    CrawledPage,
    CrawlOptions,
    ProviderCrawlProgress,
    ProviderCrawlStart,
    ProviderCredential,
    ProviderPage,
    RetainedDocument,
)
from services.data_source.website_crawl.errors import WebsiteCrawlJobError, WebsiteCrawlProviderError
from services.data_source.website_crawl.gateways.http import SsrfSafeHttp, provider_failures

# Bound connect/read so a stalled Firecrawl endpoint fails fast instead of pinning a worker.
_REQUEST_TIMEOUT = httpx.Timeout(30.0, connect=5.0)
_RETRIES = 3
_BACKOFF_FACTOR = 0.5
_CLAIMABLE_STATUSES = frozenset(
    {
        "active",
        "pending",
        "processing",
        "running",
        "scraping",
        "completed",
        "error",
        "failed",
        "cancelled",
        "canceled",
    }
)


class FirecrawlGateway:
    def __init__(self, *, http: SsrfSafeHttp, sleep: Callable[[float], None] = time.sleep) -> None:
        self._http = http
        self._sleep = sleep

    def start_crawl(self, credential: ProviderCredential, url: str, options: CrawlOptions) -> ProviderCrawlStart:
        params: dict[str, Any] = {
            "includePaths": list(options.include_paths) if options.crawl_sub_pages else [],
            "excludePaths": list(options.exclude_paths) if options.crawl_sub_pages else [],
            "limit": options.limit if options.crawl_sub_pages else 1,
            "scrapeOptions": {"onlyMainContent": options.only_main_content},
        }
        # Optional prompt for Firecrawl v2 crawl-params compatibility.
        if options.prompt:
            params["prompt"] = options.prompt
        with provider_failures():
            base_url = _base_url(credential)
            response = self._post(f"{base_url}/v2/crawl", {"url": url, **params}, credential)
            if response.status_code != 200:
                _raise_rejection(response, "start crawl job")
            return ProviderCrawlStart(status="active", job_id=response.json().get("id"))

    def get_progress(self, credential: ProviderCredential, job_id: str) -> ProviderCrawlProgress:
        with provider_failures():
            base_url = _base_url(credential)
            response = self._get(f"{base_url}/v2/crawl/{job_id}", credential)
            if response.status_code != 200:
                _raise_rejection(response, "check crawl status")
            payload = response.json()
            documents: list[RetainedDocument] = []
            if payload.get("status") == "completed":
                # Normalize to avoid None bypassing the zero-guard when the API returns null.
                if (payload.get("total") or 0) <= 0:
                    raise WebsiteCrawlProviderError("Failed to check crawl status. Error: No page found")
                documents = self._collect_all_pages(payload, credential)
            return ProviderCrawlProgress(
                status=payload.get("status"),
                total=payload.get("total") or 0,
                current=payload.get("completed") or 0,
                pages=tuple(
                    CrawledPage(
                        title=document["title"],
                        description=document.get("description"),
                        source_url=document["source_url"],
                        markdown=document.get("markdown"),
                    )
                    for document in documents
                ),
                retained_documents=tuple(documents),
            )

    def scrape(self, credential: ProviderCredential, url: str, *, only_main_content: bool) -> ProviderPage:
        request = {"url": url, "formats": ["markdown"], "onlyMainContent": only_main_content, "timeout": 30000}
        with provider_failures():
            base_url = _base_url(credential)
            response = self._post(f"{base_url}/v2/scrape", request, credential)
            if response.status_code == 200:
                document = _document(response.json()["data"])
                return ProviderPage(
                    title=document["title"],
                    description=document["description"],
                    source_url=document["source_url"],
                    content=document["markdown"],
                )
            if response.status_code in {402, 409, 500, 429, 408}:
                _raise_rejection(response, "scrape URL")
            raise WebsiteCrawlProviderError(f"Failed to scrape URL. Status code: {response.status_code}")

    def verify_job(self, credential: ProviderCredential, job_id: str) -> None:
        if self.get_progress(credential, job_id).status not in _CLAIMABLE_STATUSES:
            raise WebsiteCrawlJobError("Invalid crawl status response")

    def _collect_all_pages(self, first_page: dict[str, Any], credential: ProviderCredential) -> list[RetainedDocument]:
        """Collect every result page by following pagination links.

        Any failed page request fails the whole read, so partial data never contradicts the reported total.
        Pages processed are capped at ``total`` to stop a server that keeps returning a ``next`` link.
        """
        total: int = first_page.get("total") or 0
        documents: list[RetainedDocument] = []
        current_page = first_page
        pages_processed = 0
        while True:
            for item in current_page.get("data", []):
                if isinstance(item, dict) and "metadata" in item and "markdown" in item:
                    documents.append(_document(item))
            next_url: str | None = current_page.get("next")
            pages_processed += 1
            if not next_url or pages_processed >= total:
                break
            response = self._get(next_url, credential)
            if response.status_code != 200:
                _raise_rejection(response, "fetch next crawl page")
            current_page = response.json()
        return documents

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
        for attempt in range(_RETRIES):
            if response.status_code != 502:
                break
            self._sleep(_BACKOFF_FACTOR * (2**attempt))
            if attempt < _RETRIES - 1:
                response = send()
        return response


def _base_url(credential: ProviderCredential) -> str:
    base_url = credential.base_url or WebsiteCrawlProvider.FIRECRAWL.default_base_url
    if credential.api_key is None and base_url == WebsiteCrawlProvider.FIRECRAWL.default_base_url:
        raise WebsiteCrawlProviderError("No API key provided")
    # Exactly one slash between base and path, regardless of the configured base URL.
    return base_url.rstrip("/")


def _headers(credential: ProviderCredential) -> dict[str, str]:
    return {"Content-Type": "application/json", "Authorization": f"Bearer {credential.api_key}"}


def _document(item: dict[str, Any]) -> dict[str, str | None]:
    return {
        "title": item.get("metadata", {}).get("title"),
        "description": item.get("metadata", {}).get("description"),
        "source_url": item.get("metadata", {}).get("sourceURL"),
        "markdown": item.get("markdown"),
    }


def _raise_rejection(response: httpx.Response, action: str) -> None:
    try:
        payload = response.json()
        error_message = payload.get("error") or payload.get("message") or response.text or "Unknown error occurred"
    except json.JSONDecodeError:
        error_message = response.text or "Unknown error occurred"
    raise WebsiteCrawlProviderError(f"Failed to {action}. Status code: {response.status_code}. Error: {error_message}")
