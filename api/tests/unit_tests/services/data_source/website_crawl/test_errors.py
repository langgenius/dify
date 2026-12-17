"""The slice's error families and the translation of crawl rule violations."""

import pytest

from domain.website_crawl.errors import (
    InvalidCrawlJobIdError,
    InvalidCrawlProviderError,
    InvalidProviderEndpointError,
    InvalidProviderInstanceError,
    WebsiteCrawlDomainError,
)
from services.data_source.website_crawl.errors import (
    WebsiteCrawlCredentialError,
    WebsiteCrawlError,
    WebsiteCrawlInputError,
    WebsiteCrawlJobError,
    WebsiteCrawlProviderAnswerError,
    WebsiteCrawlProviderError,
    WebsiteCrawlRejectedError,
    WebsiteCrawlStorageError,
    domain_rules,
)


@pytest.mark.parametrize(
    "error_type",
    [WebsiteCrawlInputError, WebsiteCrawlCredentialError, WebsiteCrawlJobError, WebsiteCrawlProviderAnswerError],
)
def test_what_was_asked_is_a_rejection(error_type: type[WebsiteCrawlError]) -> None:
    assert issubclass(error_type, WebsiteCrawlRejectedError)


@pytest.mark.parametrize("error_type", [WebsiteCrawlProviderError, WebsiteCrawlStorageError])
def test_a_failed_dependency_is_a_crawl_error_but_not_a_rejection(error_type: type[WebsiteCrawlError]) -> None:
    assert issubclass(error_type, WebsiteCrawlError)
    assert not issubclass(error_type, WebsiteCrawlRejectedError)


def test_application_errors_are_not_domain_errors() -> None:
    assert not issubclass(WebsiteCrawlError, WebsiteCrawlDomainError)


def test_an_invalid_provider_becomes_an_input_error_with_its_message() -> None:
    with pytest.raises(WebsiteCrawlInputError, match="Invalid provider") as raised, domain_rules():
        raise InvalidCrawlProviderError

    assert isinstance(raised.value.__cause__, InvalidCrawlProviderError)


@pytest.mark.parametrize(
    ("violation", "message"),
    [
        (InvalidCrawlJobIdError, "Invalid crawl job ID"),
        (InvalidProviderEndpointError, "Invalid provider base URL"),
        (InvalidProviderInstanceError, "Invalid provider instance ID"),
    ],
)
def test_other_rule_violations_become_job_errors_with_their_message(
    violation: type[WebsiteCrawlDomainError], message: str
) -> None:
    with pytest.raises(WebsiteCrawlJobError, match=message), domain_rules():
        raise violation


def test_other_errors_pass_through_untouched() -> None:
    with pytest.raises(KeyError), domain_rules():
        raise KeyError("unrelated")
