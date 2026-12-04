"""Provider identity: supported providers and the stable identity of a provider endpoint."""

import pytest

from domain.website_crawl.errors import InvalidCrawlProviderError, InvalidProviderEndpointError
from domain.website_crawl.provider import WebsiteCrawlProvider, is_provider_instance_id, parse_provider

# Instance ids are part of every storage key, so they are pinned to the values earlier releases produced.
FIRECRAWL_DEFAULT = "ce9f1d3a249cf1516fed4c4f9d2849f4c11faf1bccfea1b8080d53fecc2e4797"
FIRECRAWL_SELF_HOSTED = "fe429456ce66828dfbd03555281218bb021f414c2152f09eebf6b0a7f75380b0"
WATERCRAWL_DEFAULT = "3bdf7f3cb15def0d182824a2abab54043891335ea7776f9702de7720b5e5030e"
WATERCRAWL_SELF_HOSTED = "7544c5da55dd51ffe42c90cae6dc3af56b28898f837dcdd6e7024af8c80d70d3"
JINA_READER = "b1f29bbf5f0f7bb49859bf04c53bdda5d53d0d17624c79c2f20f20c9f89785cb"


@pytest.mark.parametrize(
    ("provider", "base_url", "expected"),
    [
        (WebsiteCrawlProvider.FIRECRAWL, None, FIRECRAWL_DEFAULT),
        (WebsiteCrawlProvider.FIRECRAWL, "", FIRECRAWL_DEFAULT),
        (WebsiteCrawlProvider.FIRECRAWL, "https://API.firecrawl.dev/", FIRECRAWL_DEFAULT),
        (WebsiteCrawlProvider.FIRECRAWL, "https://api.firecrawl.dev:443", FIRECRAWL_DEFAULT),
        (WebsiteCrawlProvider.FIRECRAWL, "http://fc.internal:3002/v1/", FIRECRAWL_SELF_HOSTED),
        (WebsiteCrawlProvider.WATERCRAWL, None, WATERCRAWL_DEFAULT),
        (WebsiteCrawlProvider.WATERCRAWL, "https://wc.example.com:8443/api/", WATERCRAWL_SELF_HOSTED),
        (WebsiteCrawlProvider.WATERCRAWL, "https://wc.example.com:8443/other", WATERCRAWL_SELF_HOSTED),
        (WebsiteCrawlProvider.JINA_READER, None, JINA_READER),
        (WebsiteCrawlProvider.JINA_READER, "https://ignored.example.com", JINA_READER),
    ],
)
def test_instance_id_matches_the_recorded_identity(
    provider: WebsiteCrawlProvider, base_url: str | None, expected: str
) -> None:
    assert provider.instance_id(base_url) == expected


def test_firecrawl_paths_are_distinct_instances() -> None:
    first = WebsiteCrawlProvider.FIRECRAWL.instance_id("http://fc.internal:3002/v1")
    second = WebsiteCrawlProvider.FIRECRAWL.instance_id("http://fc.internal:3002/v2")

    assert first != second


@pytest.mark.parametrize(
    "base_url",
    [
        "ftp://example.com",
        "example.com",
        "https://",
        "https://user:secret@example.com",
        "https://example.com?token=1",
        "https://example.com#fragment",
        "https://example.com:notaport",
    ],
)
def test_instance_id_rejects_an_unusable_endpoint(base_url: str) -> None:
    with pytest.raises(InvalidProviderEndpointError, match="Invalid provider base URL"):
        WebsiteCrawlProvider.FIRECRAWL.instance_id(base_url)


@pytest.mark.parametrize(
    ("provider", "plugin_id", "credential_key"),
    [
        (WebsiteCrawlProvider.FIRECRAWL, "langgenius/firecrawl_datasource", "firecrawl_api_key"),
        (WebsiteCrawlProvider.WATERCRAWL, "watercrawl/watercrawl_datasource", "api_key"),
        (WebsiteCrawlProvider.JINA_READER, "langgenius/jina_datasource", "api_key"),
    ],
)
def test_provider_names_its_plugin_and_credential_field(
    provider: WebsiteCrawlProvider, plugin_id: str, credential_key: str
) -> None:
    assert provider.traits.plugin_id == plugin_id
    assert provider.traits.credential_key == credential_key


def test_provider_capabilities() -> None:
    assert [p for p in WebsiteCrawlProvider if p.traits.retains_completed_results] == [WebsiteCrawlProvider.FIRECRAWL]
    assert [p for p in WebsiteCrawlProvider if p.traits.reads_single_page_without_job] == [
        WebsiteCrawlProvider.JINA_READER
    ]
    assert [p for p in WebsiteCrawlProvider if not p.traits.proves_job_ownership_remotely] == [
        WebsiteCrawlProvider.JINA_READER
    ]


@pytest.mark.parametrize("value", ["firecrawl", "watercrawl", "jinareader"])
def test_parse_provider_accepts_stored_identifiers(value: str) -> None:
    assert parse_provider(value).value == value


@pytest.mark.parametrize("value", ["notion", "", "Firecrawl", None, 1])
def test_parse_provider_rejects_anything_else(value: object) -> None:
    with pytest.raises(InvalidCrawlProviderError, match="Invalid provider"):
        parse_provider(value)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (FIRECRAWL_DEFAULT, True),
        (FIRECRAWL_DEFAULT.upper(), False),
        (FIRECRAWL_DEFAULT[:-1], False),
        (FIRECRAWL_DEFAULT + "0", False),
        ("g" * 64, False),
        (None, False),
    ],
)
def test_is_provider_instance_id(value: object, expected: bool) -> None:
    assert is_provider_instance_id(value) is expected
