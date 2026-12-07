"""Application errors of the website crawl slice.

Messages are user-facing: the console reports them as the crawl failure reason, and knowledge indexing
stores them on the failed document. None carries protocol status or response shape.

The two families tell a caller who has to act. A rejection is about what was asked: the request, the
selected job, the stored credential, or an answer the provider gave that cannot be used. Everything else is
a dependency that failed and may work on a retry.

A credential refresh that is temporarily unavailable is not a crawl error: the shared
``CredentialRefreshUnavailableError`` passes through the slice, so each caller keeps its own retry response.
"""

from collections.abc import Generator
from contextlib import contextmanager

from domain.website_crawl.errors import InvalidCrawlProviderError, WebsiteCrawlDomainError


class WebsiteCrawlError(Exception):
    """Base class for expected website crawl failures."""


class WebsiteCrawlRejectedError(WebsiteCrawlError):
    """What was asked cannot be served; repeating it unchanged fails again."""


class WebsiteCrawlInputError(WebsiteCrawlRejectedError):
    """The request names an unsupported provider, omits a required value, or sends one of the wrong type."""


class WebsiteCrawlCredentialError(WebsiteCrawlRejectedError):
    """The workspace's provider credential is missing, unreadable, or stored in an unusable form."""


class WebsiteCrawlJobError(WebsiteCrawlRejectedError):
    """The job is unknown, malformed, not claimable by the workspace, or recorded on another endpoint."""


class WebsiteCrawlProviderAnswerError(WebsiteCrawlRejectedError):
    """The provider answered with something that cannot be used, or its endpoint may not be called."""


class WebsiteCrawlProviderError(WebsiteCrawlError):
    """The provider or the network failed or refused the request."""


class WebsiteCrawlStorageError(WebsiteCrawlError):
    """Crawl results or ownership records could not be read or stored."""


@contextmanager
def domain_rules() -> Generator[None]:
    """Translate crawl rule violations into the slice's application errors, keeping their messages."""
    try:
        yield
    except InvalidCrawlProviderError as error:
        raise WebsiteCrawlInputError(str(error)) from error
    except WebsiteCrawlDomainError as error:
        raise WebsiteCrawlJobError(str(error)) from error
