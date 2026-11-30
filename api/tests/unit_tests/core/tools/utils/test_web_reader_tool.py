from collections.abc import Sequence
from dataclasses import dataclass, field

import pytest

from core.tools.utils.web_reader_tool import (
    HtmlArticleParser,
    HttpResponse,
    ReadabilityArticlePayload,
    RequestTimeout,
    extract_using_readabilipy,
    get_image_upload_file_ids,
    get_url,
    page_result,
)


class FakeResponse:
    """Minimal fake HTTP response satisfying :class:`HttpResponse`."""

    status_code: int
    headers: dict[str, str]
    content: bytes
    text: str

    def __init__(
        self,
        *,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
        content: bytes = b"",
        text: str = "",
    ) -> None:
        self.status_code = status_code
        self.headers = headers or {}
        self.content = content
        self.text = text or content.decode("utf-8", errors="ignore")


@dataclass
class _FakeWebReaderClient:
    """In-memory fake implementing :class:`WebReaderClient` without monkeypatching."""

    head_response: FakeResponse | None = None
    get_response: FakeResponse | None = None
    scraper_response: FakeResponse | None = None
    loaded_url_text: str = ""
    detected_encoding: str | None = "utf-8"
    article_payload: ReadabilityArticlePayload = field(default_factory=lambda: ReadabilityArticlePayload())
    supported_content_types: Sequence[str] = ("application/pdf", "text/plain")
    loaded_urls: list[str] = field(default_factory=list)
    scraper_urls: list[str] = field(default_factory=list)

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        follow_redirects: bool = True,
        timeout: RequestTimeout = None,
    ) -> HttpResponse:
        del url, headers, follow_redirects, timeout
        if method == "HEAD" and self.head_response is not None:
            return self.head_response
        if method == "GET" and self.get_response is not None:
            return self.get_response
        raise AssertionError(f"unexpected remote fetcher method: {method}")

    def fetch_with_scraper(
        self,
        url: str,
        *,
        headers: dict[str, str],
        timeout: RequestTimeout = None,
    ) -> HttpResponse:
        del headers, timeout
        self.scraper_urls.append(url)
        if self.scraper_response is None:
            raise AssertionError("unexpected scraper request")
        return self.scraper_response

    def load_supported_url(self, url: str) -> str:
        self.loaded_urls.append(url)
        return self.loaded_url_text

    def detect_encoding(self, content: bytes) -> str | None:
        del content
        return self.detected_encoding

    def parse_html(self, html: str, *, use_readability: bool = False) -> ReadabilityArticlePayload:
        del html, use_readability
        return self.article_payload


def _static_html_parser(payload: ReadabilityArticlePayload) -> HtmlArticleParser:
    def _parse(html: str, *, use_readability: bool = False) -> ReadabilityArticlePayload:
        del html, use_readability
        return payload

    return _parse


# ---------------------------
# Tests: page_result
# ---------------------------
@pytest.mark.parametrize(
    ("text", "cursor", "maxlen", "expected"),
    [
        ("abcdef", 0, 3, "abc"),
        ("abcdef", 2, 10, "cdef"),  # maxlen beyond end
        ("abcdef", 6, 5, ""),  # cursor at end
        ("abcdef", 7, 5, ""),  # cursor beyond end
        ("", 0, 5, ""),  # empty text
    ],
)
def test_page_result(text: str, cursor: int, maxlen: int, expected: str) -> None:
    assert page_result(text, cursor, maxlen) == expected


# ---------------------------
# Tests: get_url
# ---------------------------
def test_get_url_unsupported_content_type() -> None:
    # HEAD 200 but content-type not supported and not text/html
    client = _FakeWebReaderClient(
        head_response=FakeResponse(
            status_code=200,
            headers={"Content-Type": "image/png"},  # not supported
        )
    )

    result = get_url("https://x.test/file.png", client=client)
    assert result == "Unsupported content-type [image/png] of URL."


def test_get_url_supported_binary_type_uses_extract_processor() -> None:
    """
    When content-type is in SUPPORT_URL_CONTENT_TYPES,
    should call load_supported_url and return its text.
    """
    client = _FakeWebReaderClient(
        head_response=FakeResponse(
            status_code=200,
            headers={"Content-Type": "application/pdf"},
        ),
        loaded_url_text="PDF extracted text",
    )

    result = get_url("https://x.test/doc.pdf", client=client)
    assert client.loaded_urls == ["https://x.test/doc.pdf"]
    assert result == "PDF extracted text"


def test_get_url_html_flow_with_chardet_and_readability() -> None:
    """200 + text/html → GET, chardet detects encoding, readability returns article which is templated."""
    html = b"<html><head><title>x</title></head><body>hello</body></html>"
    client = _FakeWebReaderClient(
        head_response=FakeResponse(status_code=200, headers={"Content-Type": "text/html"}),
        get_response=FakeResponse(status_code=200, headers={"Content-Type": "text/html"}, content=html),
        article_payload={
            "title": "My Title",
            "byline": "Bob",
            "plain_text": [{"type": "text", "text": "Hello world"}],
        },
    )

    out = get_url("https://x.test/page", client=client)
    assert "TITLE: My Title" in out
    assert "AUTHOR: Bob" in out
    assert "Hello world" in out


def test_get_url_html_flow_empty_article_text_returns_empty() -> None:
    """If readability returns no text, should return empty string."""
    client = _FakeWebReaderClient(
        head_response=FakeResponse(status_code=200, headers={"Content-Type": "text/html"}),
        get_response=FakeResponse(status_code=200, headers={"Content-Type": "text/html"}, content=b"<html/>"),
        article_payload={"plain_text": []},
    )

    out = get_url("https://x.test/empty", client=client)
    assert out == ""


def test_get_url_403_cloudscraper_fallback() -> None:
    """HEAD 403 → use scraper fallback, then proceed."""
    html = b"<html><body>hi</body></html>"
    client = _FakeWebReaderClient(
        head_response=FakeResponse(status_code=403, headers={}),
        scraper_response=FakeResponse(status_code=200, headers={"Content-Type": "text/html"}, content=html),
        article_payload={"title": "T", "byline": "A", "plain_text": [{"type": "text", "text": "X"}]},
    )

    out = get_url("https://x.test/403", client=client)
    assert client.scraper_urls == ["https://x.test/403"]
    assert "TITLE: T" in out
    assert "AUTHOR: A" in out
    assert "X" in out


def test_get_url_head_non_200_returns_status() -> None:
    """HEAD returns non-200 and non-403 → should directly return code message."""
    client = _FakeWebReaderClient(head_response=FakeResponse(status_code=500))

    out = get_url("https://x.test/fail", client=client)
    assert out == "URL returned status code 500."


def test_get_url_content_disposition_filename_detection() -> None:
    """
    If HEAD 200 with no Content-Type but Content-Disposition filename suggests a supported type,
    it should route to load_supported_url.
    """
    client = _FakeWebReaderClient(
        head_response=FakeResponse(
            status_code=200,
            headers={"Content-Disposition": 'attachment; filename="doc.pdf"'},
        ),
        loaded_url_text="From ExtractProcessor via filename",
    )

    out = get_url("https://x.test/fname", client=client)
    assert client.loaded_urls == ["https://x.test/fname"]
    assert out == "From ExtractProcessor via filename"


def test_get_url_html_encoding_fallback_when_decode_fails() -> None:
    """
    If chardet returns an encoding but content.decode raises, should fallback to response.text.
    """
    client = _FakeWebReaderClient(
        head_response=FakeResponse(status_code=200, headers={"Content-Type": "text/html"}),
        get_response=FakeResponse(
            status_code=200,
            headers={"Content-Type": "text/html"},
            content=b"\xff\xfe\xfa",  # likely to fail under utf-8
            text="<html>fallback text</html>",
        ),
        article_payload={"title": "", "byline": "", "plain_text": [{"type": "text", "text": "ok"}]},
    )

    out = get_url("https://x.test/enc-fallback", client=client)
    assert "ok" in out


# ---------------------------
# Tests: extract_using_readabilipy
# ---------------------------


def test_extract_using_readabilipy_field_mapping_and_defaults() -> None:
    article = extract_using_readabilipy(
        "<html>...</html>",
        html_parser=_static_html_parser(
            {
                "title": "Hello",
                "byline": "Alice",
                "plain_text": [{"type": "text", "text": "world"}],
            }
        ),
    )
    assert article.title == "Hello"
    assert article.author == "Alice"
    assert article.text == "world"


def test_extract_using_readabilipy_flattens_plain_text_items() -> None:
    """readabilipy returns plain_text as a list of dicts; the article text must be clean joined text,
    not the Python repr of that list, and HTML tags inside items must be stripped."""
    article = extract_using_readabilipy(
        "<html>...</html>",
        html_parser=_static_html_parser(
            {
                "title": "T",
                "byline": "A",
                "plain_text": [
                    {"type": "text", "text": "<p>First paragraph.</p>"},
                    {"type": "text", "text": "Second paragraph."},
                    {"type": "text", "text": ""},
                    "not-a-dict",
                ],
            }
        ),
    )
    assert article.text == "First paragraph.\nSecond paragraph."


def test_extract_using_readabilipy_defaults_when_missing() -> None:
    article = extract_using_readabilipy("<html>...</html>", html_parser=_static_html_parser({}))
    assert article.title == ""
    assert article.author == ""
    assert article.text == ""


# ---------------------------
# Tests: get_image_upload_file_ids
# ---------------------------
def test_get_image_upload_file_ids() -> None:
    # should extract id from https + file-preview
    content = "![image](https://example.com/a/b/files/abc123/file-preview)"
    assert get_image_upload_file_ids(content) == ["abc123"]

    # should extract id from http + image-preview
    content = "![image](http://host/files/xyz789/image-preview)"
    assert get_image_upload_file_ids(content) == ["xyz789"]

    # should not match invalid scheme 'htt://'
    content = "![image](htt://host/files/bad/file-preview)"
    assert get_image_upload_file_ids(content) == []

    # should extract multiple ids in order
    content = """
    some text
    ![image](https://h/files/id1/file-preview)
    middle
    ![image](http://h/files/id2/image-preview)
    end
    """
    assert get_image_upload_file_ids(content) == ["id1", "id2"]
