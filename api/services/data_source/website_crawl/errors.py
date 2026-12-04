"""Application errors of the website crawl slice.

Messages are user-facing: the console reports them as the crawl failure reason, and knowledge indexing
stores them on the failed document. None carries protocol status or response shape.
"""

from collections.abc import Generator
from contextlib import contextmanager

from domain.website_crawl.errors import InvalidCrawlProviderError, WebsiteCrawlDomainError


class WebsiteCrawlError(Exception):
    """Base class for expected website crawl failures."""


class WebsiteCrawlInputError(WebsiteCrawlError):
    """The request names an unsupported provider or omits a required value."""


class WebsiteCrawlCredentialError(WebsiteCrawlError):
    """The workspace's provider credential could not be read or refreshed."""


class WebsiteCrawlJobError(WebsiteCrawlError):
    """The job is unknown, malformed, not claimable by the workspace, or recorded on another endpoint."""


class WebsiteCrawlProviderError(WebsiteCrawlError):
    """The provider or the network rejected the request, or the provider answered with an unusable payload."""


class WebsiteCrawlStorageError(WebsiteCrawlError):
    """Crawl results or ownership records could not be stored or are corrupt."""


@contextmanager
def domain_rules() -> Generator[None]:
    """Translate crawl rule violations into the slice's application errors, keeping their messages."""
    try:
        yield
    except InvalidCrawlProviderError as error:
        raise WebsiteCrawlInputError(str(error)) from error
    except WebsiteCrawlDomainError as error:
        raise WebsiteCrawlJobError(str(error)) from error
