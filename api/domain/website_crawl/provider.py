"""Supported crawl providers and the identity of one provider endpoint."""

from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from urllib.parse import SplitResult, urlsplit, urlunsplit

from domain.website_crawl.errors import InvalidCrawlProviderError, InvalidProviderEndpointError


@dataclass(frozen=True, slots=True, kw_only=True)
class WebsiteCrawlProviderTraits:
    """The facts that differ between crawl providers."""

    plugin_id: str
    """The datasource plugin that owns this provider's workspace credential."""
    credential_key: str
    """The field of the workspace credential that holds this provider's API key."""
    default_base_url: str
    retains_completed_results: bool
    """Whether completed crawl pages are kept so a later import does not depend on the provider."""
    proves_job_ownership_remotely: bool
    """Whether a job lookup is authenticated per account, so access through a credential proves ownership."""
    reads_single_page_without_job: bool
    """Whether a single-page read returns the page directly instead of creating a job."""
    has_fixed_endpoint: bool
    """Whether the provider has one endpoint, so a configured base URL is ignored."""
    identified_by_origin_only: bool
    """Whether the endpoint identity ignores the URL path."""


class WebsiteCrawlProvider(StrEnum):
    """A crawl provider a workspace can configure. Values are the identifiers stored with knowledge sources."""

    # Everything that differs between providers travels with the member itself.
    traits: WebsiteCrawlProviderTraits

    def __new__(cls, value: str, traits: WebsiteCrawlProviderTraits) -> "WebsiteCrawlProvider":
        member = str.__new__(cls, value)
        member._value_ = value
        member.traits = traits
        return member

    FIRECRAWL = (
        "firecrawl",
        WebsiteCrawlProviderTraits(
            plugin_id="langgenius/firecrawl_datasource",
            credential_key="firecrawl_api_key",
            default_base_url="https://api.firecrawl.dev",
            retains_completed_results=True,
            proves_job_ownership_remotely=True,
            reads_single_page_without_job=False,
            has_fixed_endpoint=False,
            identified_by_origin_only=False,
        ),
    )
    WATERCRAWL = (
        "watercrawl",
        WebsiteCrawlProviderTraits(
            plugin_id="watercrawl/watercrawl_datasource",
            credential_key="api_key",
            default_base_url="https://app.watercrawl.dev",
            retains_completed_results=False,
            proves_job_ownership_remotely=True,
            reads_single_page_without_job=False,
            has_fixed_endpoint=False,
            identified_by_origin_only=True,
        ),
    )
    JINA_READER = (
        "jinareader",
        WebsiteCrawlProviderTraits(
            plugin_id="langgenius/jina_datasource",
            credential_key="api_key",
            default_base_url="https://adaptivecrawl-kir3wx7b3a-uc.a.run.app",
            retains_completed_results=False,
            proves_job_ownership_remotely=False,
            reads_single_page_without_job=True,
            has_fixed_endpoint=True,
            identified_by_origin_only=False,
        ),
    )

    def instance_id(self, base_url: str | None = None) -> str:
        """Return the stable, non-secret identity of the endpoint a credential points to.

        Raises ``InvalidProviderEndpointError`` for an unusable URL.
        """
        traits = self.traits
        effective_url = traits.default_base_url
        if not traits.has_fixed_endpoint and base_url:
            effective_url = base_url
        canonical_url = _normalize_base_url(effective_url, origin_only=traits.identified_by_origin_only)
        return sha256(f"{self.value}\0{canonical_url}".encode()).hexdigest()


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
