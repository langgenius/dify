"""Document creation claims the website job a caller selected and validates a stored website source."""

from collections.abc import Mapping

import pytest

from domain.website_crawl.provider import WebsiteCrawlProvider
from machinery.context import RequestContext
from services.credentials.refresh import CredentialRefreshUnavailableError
from services.data_source.website_crawl.errors import (
    WebsiteCrawlCredentialError,
    WebsiteCrawlError,
    WebsiteCrawlProviderError,
    WebsiteCrawlStorageError,
)
from services.knowledge.documents.adapters import DocumentSourceAuthorizationAdapter
from services.knowledge.entities.knowledge_entities import KnowledgeConfig
from tests.unit_tests.services.data_source.website_crawl.conftest import NOW, TENANT, CrawlWorld

FIRECRAWL = WebsiteCrawlProvider.FIRECRAWL
CONTEXT = RequestContext(request_id="request-1", trace_id=None, account_id="account-1", active_workspace_id=TENANT)


@pytest.fixture
def world() -> CrawlWorld:
    world = CrawlWorld()
    for provider in WebsiteCrawlProvider:
        world.configure(provider)
    return world


class _NoActorCredentials:
    def resolve(self, **_selection: str | None) -> dict[str, object]:
        raise AssertionError("a website source needs no actor credential")


def _adapter(world: CrawlWorld) -> DocumentSourceAuthorizationAdapter:
    return DocumentSourceAuthorizationAdapter(
        actor_credentials=_NoActorCredentials(),
        website_claims=world.claims,
        website_stored_sources=world.stored_sources,
    )


def _config(*, provider: str = "firecrawl", job_id: str = "job-1") -> KnowledgeConfig:
    return KnowledgeConfig.model_validate(
        {
            "indexing_technique": "high_quality",
            "process_rule": {"mode": "automatic"},
            "data_source": {
                "info_list": {
                    "data_source_type": "website_crawl",
                    "website_info_list": {"provider": provider, "job_id": job_id, "urls": ["https://example.com/a"]},
                }
            },
        }
    )


def _stored_source(**overrides: object) -> Mapping[str, object]:
    return {
        "provider": "firecrawl",
        "job_id": "job-1",
        "provider_instance_id": FIRECRAWL.instance_id(),
        "url": "https://example.com/a",
    } | overrides


def test_a_claimed_job_is_written_with_the_endpoint_it_ran_on(world: CrawlWorld) -> None:
    world.job_store.save_receipt(world.ref(FIRECRAWL, "job-1"), created_at=NOW)

    command = _adapter(world).authorize(CONTEXT, _config())

    assert command.data_source is not None
    website = command.data_source.website_source
    assert website is not None
    assert (website.provider, website.provider_instance_id, website.job_id) == (
        FIRECRAWL,
        FIRECRAWL.instance_id(),
        "job-1",
    )
    assert website.urls == ("https://example.com/a",)


@pytest.mark.parametrize(
    ("config", "message"),
    [
        (_config(provider="unknown"), "Invalid provider"),
        (_config(job_id="../etc"), "Invalid crawl job ID"),
        (_config(job_id=""), "Crawl job not found"),
    ],
)
def test_a_selection_that_names_no_claimable_job_is_refused_as_invalid_input(
    world: CrawlWorld, config: KnowledgeConfig, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        _adapter(world).authorize(CONTEXT, config)


def test_a_job_the_provider_does_not_confirm_is_refused_as_invalid_input(world: CrawlWorld) -> None:
    world.gateways[FIRECRAWL].verify_error = WebsiteCrawlCredentialError("No API key provided")

    with pytest.raises(ValueError, match="No API key provided"):
        _adapter(world).authorize(CONTEXT, _config())


@pytest.mark.parametrize(
    "failure",
    [
        WebsiteCrawlProviderError("Failed to check crawl status. Status code: 500. Error: boom"),
        WebsiteCrawlProviderError("connection refused"),
    ],
)
def test_a_provider_or_network_failure_while_proving_ownership_is_not_invalid_input(
    world: CrawlWorld, failure: WebsiteCrawlError
) -> None:
    world.gateways[FIRECRAWL].verify_error = failure

    with pytest.raises(WebsiteCrawlProviderError) as raised:
        _adapter(world).authorize(CONTEXT, _config())

    assert raised.value is failure
    assert not isinstance(raised.value, ValueError)


def test_a_credential_that_cannot_be_refreshed_is_not_invalid_input(world: CrawlWorld) -> None:
    world.credentials.error = CredentialRefreshUnavailableError()

    with pytest.raises(CredentialRefreshUnavailableError):
        _adapter(world).authorize(CONTEXT, _config())


def test_a_storage_outage_while_reading_the_receipt_is_not_invalid_input(world: CrawlWorld) -> None:
    world.storage.fail_on["exists"] = OSError("storage down")

    with pytest.raises(WebsiteCrawlStorageError, match="storage down"):
        _adapter(world).authorize(CONTEXT, _config())


def test_a_stored_source_on_the_current_endpoint_is_valid(world: CrawlWorld) -> None:
    _adapter(world).validate_stored_website(CONTEXT, _stored_source())


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (_stored_source(provider="unknown"), "Invalid provider"),
        (_stored_source(provider_instance_id="not-a-hash"), "Website source provider instance is invalid"),
        (_stored_source(provider_instance_id=FIRECRAWL.instance_id("http://fc.internal:3002")), "endpoint"),
    ],
)
def test_a_stored_source_that_cannot_be_used_is_refused_as_invalid_input(
    world: CrawlWorld, source: Mapping[str, object], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        _adapter(world).validate_stored_website(CONTEXT, source)


def test_a_refresh_failure_while_validating_a_stored_source_is_not_invalid_input(world: CrawlWorld) -> None:
    world.credentials.error = CredentialRefreshUnavailableError()

    with pytest.raises(CredentialRefreshUnavailableError):
        _adapter(world).validate_stored_website(CONTEXT, _stored_source())
