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
    WebsiteCrawlInputError,
    WebsiteCrawlJobError,
    domain_rules,
)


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
