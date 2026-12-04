"""Application errors of the website crawl slice.

Messages are user-facing: the console reports them as the crawl failure reason, and knowledge indexing
stores them on the failed document. None carries protocol status or response shape.
"""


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
