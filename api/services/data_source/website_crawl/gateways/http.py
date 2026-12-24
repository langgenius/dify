"""Shared HTTP plumbing for crawl provider gateways."""

import json
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any, Protocol

import httpx

from core.tools.errors import ToolSSRFError
from services.data_source.website_crawl.errors import WebsiteCrawlProviderAnswerError, WebsiteCrawlProviderError


class SsrfSafeHttp(Protocol):
    """Outbound HTTP that refuses internal destinations, for endpoints a workspace configures itself."""

    def get(self, url: str, max_retries: int = ..., **kwargs: Any) -> httpx.Response: ...

    def post(self, url: str, max_retries: int = ..., **kwargs: Any) -> httpx.Response: ...


@contextmanager
def provider_failures() -> Generator[None]:
    """Report a failed exchange with a provider as the slice's provider errors.

    A network failure is a ``WebsiteCrawlProviderError``. A body that is not JSON and an endpoint the
    outbound proxy refuses are a ``WebsiteCrawlProviderAnswerError``. The original text is kept as the
    message because it is what callers are shown. Payload shapes are checked by the gateways themselves.
    """
    try:
        yield
    # ``InvalidURL`` and ``StreamError`` are httpx failures that do not derive from ``HTTPError``.
    except (httpx.HTTPError, httpx.InvalidURL, httpx.StreamError) as error:
        raise WebsiteCrawlProviderError(str(error)) from error
    except (json.JSONDecodeError, UnicodeDecodeError, ToolSSRFError) as error:
        raise WebsiteCrawlProviderAnswerError(str(error)) from error


def json_object(value: object, *, invalid: str) -> dict[str, Any]:
    """Return a decoded JSON object, or raise ``WebsiteCrawlProviderError(invalid)`` for any other JSON value."""
    if not isinstance(value, dict):
        raise WebsiteCrawlProviderError(invalid)
    return value
