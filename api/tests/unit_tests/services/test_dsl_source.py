"""Fetching a DSL document from a link: URL selection, limits and failure translation."""

from collections.abc import Iterator

import httpx
import pytest

from core.file import remote_fetcher
from core.tools.errors import ToolSSRFError
from services.dsl_content import DSL_MAX_SIZE
from services.dsl_source import YamlUrlFetchError, fetch_yaml_url


def _respond_with(
    monkeypatch: pytest.MonkeyPatch, *, content: bytes = b"kind: rag_pipeline", status: int = 200
) -> list[str]:
    requested: list[str] = []

    def fetch(method: str, url: str, **_kwargs: object) -> httpx.Response:
        requested.append(url)
        return httpx.Response(status, request=httpx.Request(method, url), content=content)

    monkeypatch.setattr(remote_fetcher, "make_request", fetch)
    return requested


def _fail_with(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    def fetch(_method: str, _url: str, **_kwargs: object) -> httpx.Response:
        raise error

    monkeypatch.setattr(remote_fetcher, "make_request", fetch)


@pytest.mark.parametrize(
    ("url", "download_url"),
    [
        ("https://example.com/download", "https://example.com/download"),
        (" https://example.com/flow.yml ", "https://example.com/flow.yml"),
        (
            "https://github.com/org/repo/blob/main/templates/flow.yaml?source=/blob/file",
            "https://raw.githubusercontent.com/org/repo/main/templates/flow.yaml?source=/blob/file",
        ),
        (
            "https://github.com/org/repo/raw/main/templates/flow.yaml",
            "https://github.com/org/repo/raw/main/templates/flow.yaml",
        ),
        ("https://github.com/org/repo/blob/main/README", "https://raw.githubusercontent.com/org/repo/main/README"),
    ],
)
def test_fetch_reads_a_github_file_page_from_its_raw_file(
    monkeypatch: pytest.MonkeyPatch, url: str, download_url: str
) -> None:
    requested = _respond_with(monkeypatch)

    assert fetch_yaml_url(url) == "kind: rag_pipeline"
    assert requested == [download_url]


def test_fetch_refuses_an_empty_document(monkeypatch: pytest.MonkeyPatch) -> None:
    _respond_with(monkeypatch, content=b"")

    with pytest.raises(YamlUrlFetchError, match="^Empty content from url$"):
        fetch_yaml_url("https://example.com/flow.yml")


def test_fetch_stops_reading_a_document_that_passes_the_size_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    chunk = b"a" * (1024 * 1024)
    chunks_in_limit = DSL_MAX_SIZE // len(chunk)
    sent: list[bytes] = []

    def endless() -> Iterator[bytes]:
        for _ in range(chunks_in_limit * 10):
            sent.append(chunk)
            yield chunk

    def fetch(method: str, url: str, **_kwargs: object) -> httpx.Response:
        return httpx.Response(200, request=httpx.Request(method, url), content=endless())

    monkeypatch.setattr(remote_fetcher, "make_request", fetch)

    with pytest.raises(YamlUrlFetchError, match="^File size exceeds the limit of 10MB$"):
        fetch_yaml_url("https://example.com/flow.yml")
    assert len(sent) == chunks_in_limit + 1


def test_fetch_refuses_a_compressed_response_that_could_expand_past_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    def fetch(method: str, url: str, **_kwargs: object) -> httpx.Response:
        return httpx.Response(
            200,
            request=httpx.Request(method, url),
            headers={"content-encoding": "gzip"},
            stream=httpx.ByteStream(b"compressed"),
        )

    monkeypatch.setattr(remote_fetcher, "make_request", fetch)

    with pytest.raises(
        YamlUrlFetchError, match="^Error fetching YAML from URL: Compressed HTTP import responses are not supported$"
    ):
        fetch_yaml_url("https://example.com/flow.yml")


def test_fetch_reports_an_error_status(monkeypatch: pytest.MonkeyPatch) -> None:
    _respond_with(monkeypatch, status=404)

    with pytest.raises(YamlUrlFetchError, match="^Error fetching YAML from URL: Client error '404 Not Found'"):
        fetch_yaml_url("https://example.com/flow.yml")


def test_fetch_reports_a_document_that_is_not_utf8(monkeypatch: pytest.MonkeyPatch) -> None:
    _respond_with(monkeypatch, content=b"\xff\xfe")

    with pytest.raises(YamlUrlFetchError, match="^Error fetching YAML from URL: 'utf-8' codec can't decode"):
        fetch_yaml_url("https://example.com/flow.yml")


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("connection refused"),
        httpx.InvalidURL("Invalid port"),
        remote_fetcher.max_retries_exceeded_error("Reached maximum retries"),
        ToolSSRFError("Access to the host is blocked"),
    ],
    ids=["transport", "invalid-url", "retries-exhausted", "ssrf-blocked"],
)
def test_fetch_reports_a_failed_request(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    _fail_with(monkeypatch, error)

    with pytest.raises(YamlUrlFetchError) as raised:
        fetch_yaml_url("https://example.com/flow.yml")

    assert str(raised.value) == f"Error fetching YAML from URL: {error}"
    assert raised.value.__cause__ is error


def test_fetch_reports_a_malformed_host_without_requesting_it(monkeypatch: pytest.MonkeyPatch) -> None:
    requested = _respond_with(monkeypatch)

    with pytest.raises(YamlUrlFetchError, match="^Error fetching YAML from URL: Invalid IPv6 URL$"):
        fetch_yaml_url("https://[::1/flow.yml")

    assert requested == []


def test_any_other_fault_while_fetching_is_reported_as_a_fetch_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    error = OSError("stored file is gone")
    _fail_with(monkeypatch, error)

    with pytest.raises(YamlUrlFetchError) as raised:
        fetch_yaml_url("https://example.com/flow.yml")

    assert str(raised.value) == "Error fetching YAML from URL: stored file is gone"
    assert raised.value.__cause__ is error
