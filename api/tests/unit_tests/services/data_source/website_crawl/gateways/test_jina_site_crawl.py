"""Bounded link discovery against the Reader HTTP boundary."""

import datetime
import json

import httpx
import pytest

from services.data_source.website_crawl.errors import WebsiteCrawlInputError
from services.data_source.website_crawl.gateways.jina_site_crawl import crawl_jina_site, jina_crawl_url
from tests.helpers.unit.services.website_crawl_fakes import MockTransportHttp
from tests.unit_tests.services.data_source.website_crawl.conftest import NOW, Clock

SEED = "https://docs.example.com/start"


@pytest.mark.parametrize(
    "url",
    [
        "relative/path",
        "ftp://docs.example.com/",
        "https://user:password@docs.example.com",
        "https://",
        "https://docs.example.com:invalid/",
    ],
)
def test_rejects_an_unusable_seed(url: str) -> None:
    with pytest.raises(WebsiteCrawlInputError, match="Invalid website URL"):
        jina_crawl_url(url)


def test_normalizes_absolute_urls_without_fragments() -> None:
    assert str(jina_crawl_url("https://DOCS.example.com#heading")) == "https://docs.example.com/"


@pytest.mark.parametrize(
    ("api_key", "authorization"),
    [(None, None), ("", None), ("  ", None), ("key", "Bearer key"), (" key ", "Bearer key")],
)
def test_page_reads_use_the_normalized_optional_api_key(api_key: str | None, authorization: str | None) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://r.jina.ai/"
        assert request.headers.get("Authorization") == authorization
        assert request.headers["X-With-Links-Summary"] == "all"
        return httpx.Response(200, json={"code": 200, "data": {"content": "# Start"}})

    http = MockTransportHttp(handler)
    attempted, pages = crawl_jina_site(http, SEED, api_key, 1, NOW + datetime.timedelta(minutes=1), clock=Clock())

    assert attempted == 1
    assert [page.markdown for page in pages] == ["# Start"]
    assert http.sent[0].follow_redirects is False
    assert http.sent[0].max_retries == 0
    assert http.sent[0].timeout == httpx.Timeout(20.0, connect=5.0)


def test_seed_redirect_defines_the_origin_and_subpage_redirects_do_not_expand_it() -> None:
    final_seed = "https://new.example.com/start"
    child = "https://new.example.com/child"
    leaf = "https://new.example.com/leaf"
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = json.loads(request.content)["url"]
        requests.append(url)
        data = {
            SEED: {
                "finalUrl": final_seed,
                "content": "Start",
                "links": {
                    "Seed": final_seed,
                    "Child": child,
                    "Old origin": "https://docs.example.com/other",
                    "Invalid": "relative/path",
                    "Leaf": leaf,
                },
            },
            child: {
                "finalUrl": "https://external.example.org/",
                "content": "Other origin",
                "links": {"Other": "https://new.example.com/extra"},
            },
            leaf: {"content": "Leaf"},
        }[url]
        return httpx.Response(200, json={"code": 200, "data": data})

    attempted, pages = crawl_jina_site(
        MockTransportHttp(handler), SEED, "key", 10, NOW + datetime.timedelta(minutes=1), clock=Clock()
    )

    assert requests == [SEED, child, leaf]
    assert attempted == 3
    assert [page.source_url for page in pages] == [SEED, leaf]


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(502),
        httpx.Response(200, text="<html>"),
        httpx.Response(200, json={"code": 402, "data": {}}),
        httpx.Response(200, json={"code": 200, "data": {"content": "error", "httpStatus": 404}}),
        httpx.Response(200, json={"code": 200, "data": {"links": {}}}),
    ],
)
def test_an_unusable_reader_answer_counts_as_an_unsuccessful_attempt(response: httpx.Response) -> None:
    attempted, pages = crawl_jina_site(
        MockTransportHttp(lambda _: response), SEED, "key", 1, NOW + datetime.timedelta(minutes=1), clock=Clock()
    )

    assert (attempted, pages) == (1, ())


def test_stops_starting_reads_at_the_deadline() -> None:
    clock = Clock()

    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["url"] == SEED
        clock.advance(seconds=6)
        return httpx.Response(
            200,
            json={"code": 200, "data": {"content": "Start", "links": {"Child": "https://docs.example.com/child"}}},
        )

    attempted, pages = crawl_jina_site(
        MockTransportHttp(handler), SEED, "key", 3, NOW + datetime.timedelta(seconds=5), clock=clock
    )

    assert attempted == 1
    assert [page.source_url for page in pages] == [SEED]


def test_discovers_duplicate_anchor_links_from_pair_list_and_ignores_malformed_entries() -> None:
    page_a = "https://docs.example.com/a"
    page_b = "https://docs.example.com/b"
    page_c = "https://docs.example.com/c"
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-With-Links-Summary"] == "all"
        url = json.loads(request.content)["url"]
        requests.append(url)
        data = {
            SEED: {
                "content": "Start",
                "links": [
                    ["Read more", page_a],
                    ["Read more", page_b],
                    ["Duplicate fragment", f"{page_a}#section"],
                    ["External", "https://other.example.org/out"],
                    ["Only label"],
                    ["Non-string href", 123],
                    ["Too", "many", "https://docs.example.com/ignored"],
                    "not-a-pair",
                    None,
                    ["Relative", "relative/path"],
                ],
            },
            page_a: {"content": "Page A", "links": {"Valid": page_c, "Broken": 42}},
            page_b: {"content": "Page B", "links": "unexpected-scalar"},
            page_c: {"content": "Page C", "links": None},
        }[url]
        return httpx.Response(200, json={"code": 200, "data": data})

    attempted, pages = crawl_jina_site(
        MockTransportHttp(handler), SEED, "key", 10, NOW + datetime.timedelta(minutes=1), clock=Clock()
    )

    assert requests == [SEED, page_a, page_b, page_c]
    assert attempted == 4
    assert [page.source_url for page in pages] == [SEED, page_a, page_b, page_c]
