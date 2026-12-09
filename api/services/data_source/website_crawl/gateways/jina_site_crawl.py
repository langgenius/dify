"""Bounded same-origin link discovery through Jina Reader."""

import datetime
from collections import deque
from collections.abc import Callable, Iterator
from typing import Literal

import httpx
from pydantic import BaseModel, Field, ValidationError

from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.contracts import CrawledPage
from services.data_source.website_crawl.errors import (
    WebsiteCrawlInputError,
    WebsiteCrawlProviderAnswerError,
    WebsiteCrawlProviderError,
)
from services.data_source.website_crawl.gateways.http import SsrfSafeHttp, provider_failures

_READER_URL = WebsiteCrawlProvider.JINA_READER.traits.default_base_url + "/"


class _ReaderPage(BaseModel):
    title: str | None = None
    description: str | None = None
    content: str
    final_url: str | None = Field(default=None, alias="finalUrl")
    http_status: int | None = Field(default=None, alias="httpStatus")
    links: object = None


def _iter_page_links(links: object) -> Iterator[str]:
    """Yield candidate URLs from Jina Reader's links summary (pair list or label mapping)."""
    if isinstance(links, dict):
        for href in links.values():
            if isinstance(href, str):
                yield href
    elif isinstance(links, list):
        for item in links:
            if isinstance(item, list | tuple) and len(item) == 2 and isinstance(item[1], str):
                yield item[1]


class _ReaderResponse(BaseModel):
    code: Literal[200]
    data: _ReaderPage


def jina_crawl_url(value: str) -> httpx.URL:
    """Accept an absolute HTTP(S) URL without credentials and remove its fragment."""
    try:
        url = httpx.URL(value)
    except httpx.InvalidURL as error:
        raise WebsiteCrawlInputError("Invalid website URL") from error
    if url.scheme not in {"http", "https"} or not url.host or url.userinfo:
        raise WebsiteCrawlInputError("Invalid website URL")
    url = url.copy_with(fragment=None)
    return url.copy_with(path="/") if url.raw_path == b"/" else url


def _read_page(http: SsrfSafeHttp, url: httpx.URL, api_key: str | None) -> _ReaderPage:
    """Read one page and its links from the fixed Reader endpoint or raise on failure."""
    headers = {"Accept": "application/json", "X-With-Links-Summary": "all"}
    api_key = (api_key or "").strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    with provider_failures():
        response = http.post(
            _READER_URL,
            json={"url": str(url)},
            headers=headers,
            timeout=httpx.Timeout(20.0, connect=5.0),
            follow_redirects=False,
            max_retries=0,
        )
        response.raise_for_status()
    try:
        page = _ReaderResponse.model_validate_json(response.content).data
    except ValidationError as error:
        raise WebsiteCrawlProviderAnswerError("Invalid Jina Reader response") from error
    if page.http_status is not None and page.http_status >= 400:
        raise WebsiteCrawlProviderAnswerError("Jina Reader could not read the website page")
    return page


def crawl_jina_site(
    http: SsrfSafeHttp,
    url: str,
    api_key: str | None,
    limit: int,
    deadline: datetime.datetime,
    *,
    clock: Callable[[], datetime.datetime],
) -> tuple[int, tuple[CrawledPage, ...]]:
    """Traverse links breadth-first within the seed page's final origin.

    The seed must be an absolute HTTP(S) URL. Count each request against the positive limit, skip failed pages,
    and stop starting requests at the deadline. Return the attempt count and successfully read pages in order.
    """
    seed = jina_crawl_url(url)
    origin = (seed.scheme, seed.netloc)
    pending = deque([seed])
    seen = {seed}
    attempted = 0
    pages: list[CrawledPage] = []

    while pending and attempted < limit and clock() < deadline:
        current = pending.popleft()
        attempted += 1
        try:
            page = _read_page(http, current, api_key)
            final_url = jina_crawl_url(page.final_url) if page.final_url else current
        except (WebsiteCrawlProviderError, WebsiteCrawlProviderAnswerError, WebsiteCrawlInputError):
            page = None
            final_url = current

        final_origin = (final_url.scheme, final_url.netloc)
        if attempted == 1:
            origin = final_origin
        if page is not None and final_origin == origin:
            seen.add(final_url)
            pages.append(
                CrawledPage(
                    title=page.title, description=page.description, source_url=str(current), markdown=page.content
                )
            )
            links = _iter_page_links(page.links)
            link = next(links, None)
            while link is not None and attempted + len(pending) < limit:
                try:
                    candidate = jina_crawl_url(link)
                except WebsiteCrawlInputError:
                    candidate = None
                if candidate is not None and (candidate.scheme, candidate.netloc) == origin and candidate not in seen:
                    seen.add(candidate)
                    pending.append(candidate)
                link = next(links, None)

    return attempted, tuple(pages)
