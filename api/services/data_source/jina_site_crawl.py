import datetime
from collections import deque
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from core.helper import ssrf_proxy
from libs.datetime_utils import utc_now
from services.data_source.entities.website import CrawledPage


class _ReaderPage(BaseModel):
    title: str | None = None
    description: str | None = None
    content: str
    final_url: str | None = Field(default=None, alias="finalUrl")
    http_status: int | None = Field(default=None, alias="httpStatus")
    links: dict[str, str] | None = None


class _ReaderResponse(BaseModel):
    code: Literal[200]
    data: _ReaderPage


def jina_crawl_url(value: str) -> httpx.URL:
    """Accept an absolute HTTP(S) URL without credentials and remove its fragment."""
    try:
        url = httpx.URL(value)
    except httpx.InvalidURL as error:
        raise ValueError("Invalid website URL") from error
    if url.scheme not in {"http", "https"} or not url.host or url.userinfo:
        raise ValueError("Invalid website URL")
    url = url.copy_with(fragment=None)
    return url.copy_with(path="/") if url.raw_path == b"/" else url


def _read_page(url: httpx.URL, api_key: str | None) -> _ReaderPage:
    """Read one page and its links from the fixed Reader endpoint or raise on failure."""
    headers = {"Accept": "application/json", "X-With-Links-Summary": "true"}
    api_key = (api_key or "").strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    response = ssrf_proxy.post(
        "https://r.jina.ai/",
        json={"url": str(url)},
        headers=headers,
        timeout=httpx.Timeout(20.0, connect=5.0),
        follow_redirects=False,
        max_retries=0,
    )
    response.raise_for_status()
    page = _ReaderResponse.model_validate_json(response.content).data
    if page.http_status is not None and page.http_status >= 400:
        raise ValueError("Jina Reader could not read the website page")
    return page


def crawl_jina_site(
    url: str, api_key: str | None, limit: int, deadline: datetime.datetime
) -> tuple[int, list[CrawledPage]]:
    """Traverse links breadth-first within the seed page's final origin.

    The seed must be an absolute HTTP(S) URL. Count each request against the positive limit, skip failed pages,
    and stop starting requests at the deadline. Return the attempt count and the successfully read pages in order.
    """
    seed = jina_crawl_url(url)
    origin = (seed.scheme, seed.netloc)
    pending = deque([seed])
    seen = {seed}
    attempted = 0
    pages: list[CrawledPage] = []

    while pending and utc_now() < deadline:
        current = pending.popleft()
        attempted += 1
        try:
            page = _read_page(current, api_key)
            final_url = jina_crawl_url(page.final_url) if page.final_url else current
        except (httpx.HTTPError, ValueError):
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
            links = iter((page.links or {}).values())
            link = next(links, None)
            while link is not None and attempted + len(pending) < limit:
                try:
                    candidate = jina_crawl_url(link)
                except ValueError:
                    candidate = None
                if candidate is not None and (candidate.scheme, candidate.netloc) == origin and candidate not in seen:
                    seen.add(candidate)
                    pending.append(candidate)
                link = next(links, None)

    return attempted, pages
