"""Business failures of website crawl rules.

Application services translate these into the slice's application errors. Each default message is the
text callers already receive for that failure.
"""


class WebsiteCrawlDomainError(Exception):
    """Base class for website crawl rule violations."""


class InvalidCrawlProviderError(WebsiteCrawlDomainError):
    def __init__(self, message: str = "Invalid provider") -> None:
        super().__init__(message)


class InvalidProviderEndpointError(WebsiteCrawlDomainError):
    def __init__(self, message: str = "Invalid provider base URL") -> None:
        super().__init__(message)


class InvalidProviderInstanceError(WebsiteCrawlDomainError):
    def __init__(self, message: str = "Invalid provider instance ID") -> None:
        super().__init__(message)


class InvalidCrawlJobIdError(WebsiteCrawlDomainError):
    def __init__(self, message: str = "Invalid crawl job ID") -> None:
        super().__init__(message)


class CrawlJobNotFoundError(WebsiteCrawlDomainError):
    def __init__(self, message: str = "Crawl job not found") -> None:
        super().__init__(message)


class CrawlJobUnclaimableError(WebsiteCrawlDomainError):
    def __init__(self, message: str = "Crawl job provider instance is not recorded") -> None:
        super().__init__(message)


class ProviderEndpointChangedError(WebsiteCrawlDomainError):
    def __init__(self, message: str = "Website provider endpoint has changed") -> None:
        super().__init__(message)


class StoredWebsiteSourceError(WebsiteCrawlDomainError):
    """A persisted website source cannot identify the job it was created from."""
