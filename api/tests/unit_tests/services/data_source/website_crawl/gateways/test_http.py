"""Which provider-call failures are reported as crawl errors, and what is left alone."""

import json

import httpx
import pytest

from core.tools.errors import ToolSSRFError
from services.data_source.website_crawl.errors import (
    WebsiteCrawlInputError,
    WebsiteCrawlProviderAnswerError,
    WebsiteCrawlProviderError,
)
from services.data_source.website_crawl.gateways.http import json_object, provider_failures


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectError("connection refused"),
        httpx.InvalidURL("Invalid non-printable ASCII character in URL"),
        httpx.StreamConsumed(),
    ],
)
def test_a_network_failure_is_a_provider_failure(failure: Exception) -> None:
    with pytest.raises(WebsiteCrawlProviderError) as raised, provider_failures():
        raise failure

    assert str(raised.value) == str(failure)
    assert raised.value.__cause__ is failure


@pytest.mark.parametrize(
    "failure",
    [
        json.JSONDecodeError("Expecting value", "<html>", 0),
        UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"),
        ToolSSRFError("Access to 'http://127.0.0.1' was blocked by SSRF protection."),
    ],
)
def test_an_unreadable_body_or_a_refused_endpoint_is_an_unusable_answer(failure: Exception) -> None:
    with pytest.raises(WebsiteCrawlProviderAnswerError) as raised, provider_failures():
        raise failure

    assert str(raised.value) == str(failure)
    assert raised.value.__cause__ is failure


def test_a_crawl_error_passes_through_unchanged() -> None:
    error = WebsiteCrawlInputError("Invalid provider")

    with pytest.raises(WebsiteCrawlInputError) as raised, provider_failures():
        raise error

    assert raised.value is error


@pytest.mark.parametrize(
    "failure",
    [
        ValueError("a bug"),
        KeyError("data"),
        TypeError("'NoneType' object is not subscriptable"),
        AttributeError("'list' object has no attribute 'get'"),
        RuntimeError("boom"),
    ],
)
def test_a_programming_error_is_not_relabelled(failure: Exception) -> None:
    with pytest.raises(type(failure)) as raised, provider_failures():
        raise failure

    assert raised.value is failure


def test_a_json_object_is_returned_as_is() -> None:
    assert json_object({"id": "job-1"}, invalid="Invalid response") == {"id": "job-1"}


@pytest.mark.parametrize("value", [None, [], "text", 5])
def test_any_other_json_value_is_a_named_provider_failure(value: object) -> None:
    with pytest.raises(WebsiteCrawlProviderError, match="Invalid response"):
        json_object(value, invalid="Invalid response")
