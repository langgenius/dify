"""Jina Reader gateway: single-page reads and bounded link discovery."""

import datetime
from collections.abc import Callable, Mapping
from typing import Any

import httpx

from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.contracts import (
    CrawledPage,
    CrawlStatus,
    PageCrawled,
    ProviderCredential,
)
from services.data_source.website_crawl.errors import WebsiteCrawlProviderAnswerError
from services.data_source.website_crawl.gateways.http import SsrfSafeHttp, provider_failures
from services.data_source.website_crawl.gateways.jina_site_crawl import crawl_jina_site, jina_crawl_url

_READER_URL = WebsiteCrawlProvider.JINA_READER.traits.default_base_url
_INVALID_RESPONSE = "Invalid Jina Reader response"


class JinaReaderGateway:
    """Read from Jina's fixed endpoint with bounded timeouts."""

    def __init__(
        self,
        *,
        reader_client: httpx.Client,
        http: SsrfSafeHttp,
        clock: Callable[[], datetime.datetime],
    ) -> None:
        self._reader_client = reader_client
        self._http = http
        self._clock = clock

    def read_single_page(self, credential: ProviderCredential, url: str) -> PageCrawled:
        """Return the provider's single-page fields directly, without starting a job.

        Single-page rejections expose only a short printable provider message or a concise fallback.
        """
        with provider_failures():
            response = self._read(credential, url)
            fallback = "Jina Reader failed to crawl the page."
            try:
                payload = response.json()
            except ValueError as error:
                raise WebsiteCrawlProviderAnswerError(fallback) from error
            if not isinstance(payload, dict):
                raise WebsiteCrawlProviderAnswerError(fallback)
            if payload.get("code") == 200:
                return PageCrawled(status=CrawlStatus.ACTIVE, data=_single_page(payload.get("data")))

            message = payload.get("message")
            if isinstance(message, str):
                message = message.strip()
                if 0 < len(message) <= 256 and message.isprintable():
                    raise WebsiteCrawlProviderAnswerError(message)
            raise WebsiteCrawlProviderAnswerError(fallback)

    def normalize_site_url(self, url: str) -> str:
        """Return the normalized seed or reject a URL that is not crawlable."""
        return str(jina_crawl_url(url))

    def crawl_site(
        self, credential: ProviderCredential, url: str, limit: int, deadline: datetime.datetime
    ) -> tuple[int, tuple[CrawledPage, ...]]:
        """Return attempted and successful pages within the validated limit and deadline."""
        return crawl_jina_site(self._http, url, credential.api_key, limit, deadline, clock=self._clock)

    def scrape(self, credential: ProviderCredential, url: str, *, only_main_content: bool) -> CrawledPage:
        """Read one page afresh. Jina Reader has no main-content switch."""
        with provider_failures():
            return _page(_response_data(self._read(credential, url)))

    def _read(self, credential: ProviderCredential, url: str) -> httpx.Response:
        """Read one page anonymously when the API key is missing or blank, returning the raw response."""
        headers = {"Accept": "application/json"}
        api_key = (credential.api_key or "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        return self._reader_client.get(f"{_READER_URL}/{url}", headers=headers)


def _response_data(response: httpx.Response) -> dict[str, Any]:
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("code") != 200:
        raise WebsiteCrawlProviderAnswerError(_INVALID_RESPONSE)
    data = payload.get("data")
    if not isinstance(data, dict) or not data:
        raise WebsiteCrawlProviderAnswerError(_INVALID_RESPONSE)
    return data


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
