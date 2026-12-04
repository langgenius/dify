"""Supported crawl providers and the identity of one provider endpoint."""

from enum import StrEnum
from hashlib import sha256
from urllib.parse import SplitResult, urlsplit, urlunsplit

from domain.website_crawl.errors import InvalidCrawlProviderError, InvalidProviderEndpointError


class WebsiteCrawlProvider(StrEnum):
    """A crawl provider a workspace can configure. Values are the identifiers stored with knowledge sources."""

    FIRECRAWL = "firecrawl"
    WATERCRAWL = "watercrawl"
    JINA_READER = "jinareader"

    @property
    def plugin_id(self) -> str:
        """The datasource plugin that owns this provider's workspace credential."""
        return _PLUGIN_IDS[self]

    @property
    def credential_key(self) -> str:
        """The field of the workspace credential that holds this provider's API key."""
        return "firecrawl_api_key" if self is WebsiteCrawlProvider.FIRECRAWL else "api_key"

    @property
    def default_base_url(self) -> str:
        return _DEFAULT_BASE_URLS[self]

    @property
    def retains_completed_results(self) -> bool:
        """Whether completed crawl pages are kept so a later import does not depend on the provider."""
        return self is WebsiteCrawlProvider.FIRECRAWL

    @property
    def proves_job_ownership_remotely(self) -> bool:
        """Whether a job lookup is authenticated per account, so access through a credential proves ownership."""
        return self is not WebsiteCrawlProvider.JINA_READER

    @property
    def reads_single_page_without_job(self) -> bool:
        """Whether a single-page read returns the page directly instead of creating a job."""
        return self is WebsiteCrawlProvider.JINA_READER

    def instance_id(self, base_url: str | None = None) -> str:
        """Return the stable, non-secret identity of the endpoint a credential points to.

        Jina Reader has one fixed endpoint, so a configured base URL is ignored. WaterCrawl is identified by
        origin only; Firecrawl also by path. Raises ``InvalidProviderEndpointError`` for an unusable URL.
        """
        if self is WebsiteCrawlProvider.JINA_READER:
            effective_url = self.default_base_url
        else:
            effective_url = base_url or self.default_base_url
        canonical_url = _normalize_base_url(effective_url, origin_only=self is WebsiteCrawlProvider.WATERCRAWL)
        return sha256(f"{self.value}\0{canonical_url}".encode()).hexdigest()


_PLUGIN_IDS = {
    WebsiteCrawlProvider.FIRECRAWL: "langgenius/firecrawl_datasource",
    WebsiteCrawlProvider.WATERCRAWL: "watercrawl/watercrawl_datasource",
    WebsiteCrawlProvider.JINA_READER: "langgenius/jina_datasource",
}

_DEFAULT_BASE_URLS = {
    WebsiteCrawlProvider.FIRECRAWL: "https://api.firecrawl.dev",
    WebsiteCrawlProvider.WATERCRAWL: "https://app.watercrawl.dev",
    WebsiteCrawlProvider.JINA_READER: "https://adaptivecrawl-kir3wx7b3a-uc.a.run.app",
}


def parse_provider(value: object) -> WebsiteCrawlProvider:
    """Return the supported provider named by ``value`` or raise ``InvalidCrawlProviderError``."""
    if isinstance(value, str):
        try:
            return WebsiteCrawlProvider(value)
        except ValueError:
            pass
    raise InvalidCrawlProviderError


def is_provider_instance_id(value: object) -> bool:
    """Whether ``value`` has the shape ``WebsiteCrawlProvider.instance_id`` produces."""
    return isinstance(value, str) and len(value) == 64 and all(char in "0123456789abcdef" for char in value)


def _normalize_base_url(value: str, *, origin_only: bool) -> str:
    parsed = urlsplit(value.strip())
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise InvalidProviderEndpointError
    if parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment:
        raise InvalidProviderEndpointError
    try:
        port = parsed.port
    except ValueError as error:
        raise InvalidProviderEndpointError from error
    host = parsed.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    default_port = 443 if parsed.scheme.lower() == "https" else 80
    authority = host if port is None or port == default_port else f"{host}:{port}"
    path = "" if origin_only else parsed.path.rstrip("/")
    return urlunsplit(SplitResult(parsed.scheme.lower(), authority, path, "", ""))
