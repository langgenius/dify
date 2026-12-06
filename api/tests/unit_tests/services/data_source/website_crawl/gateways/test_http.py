"""Which provider-call failures are reported as crawl provider errors."""

import httpx
import pytest

from services.data_source.website_crawl.errors import WebsiteCrawlInputError, WebsiteCrawlProviderError
from services.data_source.website_crawl.gateways.http import provider_failures


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectError("connection refused"),
        httpx.InvalidURL("Invalid non-printable ASCII character in URL"),
        httpx.StreamConsumed(),
        ValueError("Expecting value: line 1 column 1 (char 0)"),
        KeyError("data"),
        TypeError("'NoneType' object is not subscriptable"),
        AttributeError("'list' object has no attribute 'get'"),
    ],
)
def test_network_and_payload_failures_become_provider_errors(failure: Exception) -> None:
    with pytest.raises(WebsiteCrawlProviderError) as raised:
        with provider_failures():
            raise failure

    assert str(raised.value) == str(failure)
    assert raised.value.__cause__ is failure


def test_a_crawl_error_passes_through_unchanged() -> None:
    error = WebsiteCrawlInputError("Invalid provider")

    with pytest.raises(WebsiteCrawlInputError) as raised:
        with provider_failures():
            raise error

    assert raised.value is error


def test_an_unrelated_failure_is_not_translated() -> None:
    with pytest.raises(RuntimeError, match="boom"):
        with provider_failures():
            raise RuntimeError("boom")
