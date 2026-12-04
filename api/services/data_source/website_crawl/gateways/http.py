"""Shared HTTP plumbing for crawl provider gateways."""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Any, Protocol

import httpx

from services.data_source.website_crawl.errors import WebsiteCrawlError, WebsiteCrawlProviderError


class SsrfSafeHttp(Protocol):
    """Outbound HTTP that refuses internal destinations, for endpoints a workspace configures itself."""

    def get(self, url: str, max_retries: int = ..., **kwargs: Any) -> httpx.Response: ...

    def post(self, url: str, max_retries: int = ..., **kwargs: Any) -> httpx.Response: ...

    def make_request(self, method: str, url: str, max_retries: int = ..., **kwargs: Any) -> httpx.Response: ...


@contextmanager
def provider_failures() -> Generator[None]:
    """Report network failures and unusable provider payloads as ``WebsiteCrawlProviderError``.

    The original text is kept as the message because it is what callers are shown.
    """
    try:
        yield
    except WebsiteCrawlError:
        raise
    # ``InvalidURL`` and ``StreamError`` are httpx failures that do not derive from ``HTTPError``.
    except (
        httpx.HTTPError,
        httpx.InvalidURL,
        httpx.StreamError,
        ValueError,
        LookupError,
        TypeError,
        AttributeError,
    ) as error:
        raise WebsiteCrawlProviderError(str(error)) from error
