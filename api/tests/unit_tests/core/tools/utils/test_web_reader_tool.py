from dataclasses import dataclass, field

import pytest

from core.tools.utils.web_reader_tool import (
    HtmlArticleParser,
    HttpResponse,
    ReadabilityArticlePayload,
    ReadabilityTextBlock,
    RequestTimeout,
    WebFetcher,
    extract_using_readabilipy,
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
class _InMemoryWebFetcher:
    """In-memory implementation of :class:`WebFetcher` for network I/O boundaries."""

    head_response: FakeResponse | None = None
    get_response: FakeResponse | None = None
    scraper_response: FakeResponse | None = None
    loaded_url_text: str = ""
    loaded_urls: list[str] = field(default_factory=list)
    scraper_urls: list[str] = field(default_factory=list)
    seen_headers: list[dict[str, str]] = field(default_factory=list)

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        follow_redirects: bool = True,
        timeout: RequestTimeout = None,
    ) -> HttpResponse:
        del url, follow_redirects, timeout
        self.seen_headers.append(dict(headers))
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

    def load_from_url(self, url: str) -> str:
        self.loaded_urls.append(url)
        return self.loaded_url_text


def _static_html_parser(payload: ReadabilityArticlePayload) -> HtmlArticleParser:
    def _parse(html: str) -> ReadabilityArticlePayload:
        del html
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
    fetcher: WebFetcher = _InMemoryWebFetcher(
        head_response=FakeResponse(
            status_code=200,
            headers={"Content-Type": "image/png"},  # not supported
        )
    )

    result = get_url("https://x.test/file.png", fetcher=fetcher)
    assert result == "Unsupported content-type [image/png] of URL."


def test_get_url_supported_binary_type_uses_extract_processor() -> None:
    """
    When content-type is in SUPPORT_URL_CONTENT_TYPES,
    should call load_from_url and return its text.
    """
    fetcher = _InMemoryWebFetcher(
        head_response=FakeResponse(
            status_code=200,
            headers={"Content-Type": "application/pdf"},
        ),
        loaded_url_text="PDF extracted text",
    )

    result = get_url("https://x.test/doc.pdf", fetcher=fetcher)
    assert fetcher.loaded_urls == ["https://x.test/doc.pdf"]
    assert result == "PDF extracted text"


def test_get_url_html_flow_with_chardet_and_readability() -> None:
    """200 + text/html → GET, real charset_normalizer + readabilipy extract and template the article."""
    html = b"<html><head><title>My Title</title></head><body><p>Hello world</p></body></html>"
    fetcher = _InMemoryWebFetcher(
        head_response=FakeResponse(status_code=200, headers={"Content-Type": "text/html"}),
        get_response=FakeResponse(status_code=200, headers={"Content-Type": "text/html"}, content=html),
    )

    out = get_url("https://x.test/page", user_agent="CustomAgent/1.0", fetcher=fetcher)
    assert fetcher.seen_headers[0]["User-Agent"] == "CustomAgent/1.0"
    assert "TITLE: My Title" in out
    assert "AUTHOR: " in out
    assert "Hello world" in out


def test_get_url_html_flow_empty_article_text_returns_empty() -> None:
    """If readability yields only strippable tags and no article text, should return empty string."""
    html = b"<html><body><p>&lt;empty&gt;</p></body></html>"
    fetcher = _InMemoryWebFetcher(
        head_response=FakeResponse(status_code=200, headers={"Content-Type": "text/html"}),
        get_response=FakeResponse(status_code=200, headers={"Content-Type": "text/html"}, content=html),
    )

    out = get_url("https://x.test/empty", fetcher=fetcher)
    assert out == ""


def test_get_url_403_cloudscraper_fallback() -> None:
    """HEAD 403 → use scraper fallback, then proceed."""
    html = b"<html><head><title>T</title></head><body><p>X</p></body></html>"
    fetcher = _InMemoryWebFetcher(
        head_response=FakeResponse(status_code=403, headers={}),
        scraper_response=FakeResponse(status_code=200, headers={"Content-Type": "text/html"}, content=html),
    )

    out = get_url("https://x.test/403", fetcher=fetcher)
    assert fetcher.scraper_urls == ["https://x.test/403"]
    assert "TITLE: T" in out
    assert "X" in out


def test_get_url_head_non_200_returns_status() -> None:
    """HEAD returns non-200 and non-403 → should directly return code message."""
    fetcher = _InMemoryWebFetcher(head_response=FakeResponse(status_code=500))

    out = get_url("https://x.test/fail", fetcher=fetcher)
    assert out == "URL returned status code 500."


def test_get_url_content_disposition_filename_detection() -> None:
    """
    If HEAD 200 with no Content-Type but Content-Disposition filename suggests a supported type,
    it should route to load_from_url.
    """
    fetcher = _InMemoryWebFetcher(
        head_response=FakeResponse(
            status_code=200,
            headers={"Content-Disposition": 'attachment; filename="doc.pdf"'},
        ),
        loaded_url_text="From ExtractProcessor via filename",
    )

    out = get_url("https://x.test/fname", fetcher=fetcher)
    assert fetcher.loaded_urls == ["https://x.test/fname"]
    assert out == "From ExtractProcessor via filename"


@pytest.mark.parametrize(
    "content_disposition",
    [
        "attachment; filename=doc.pdf",
        "attachment; filename=doc.pdf; size=123",
        "attachment; filename=doc.pdf   ",
        'attachment; filename="a;b.pdf"',
        "attachment; filename*=UTF-8''my%20doc.pdf",
        "attachment; filename*=utf-8'en'my%20doc.pdf",
        "attachment; filename=\"fallback.unknownext\"; filename*=UTF-8''report.pdf",
    ],
)
def test_get_url_content_disposition_unquoted_and_extended_filename(content_disposition: str) -> None:
    """
    If HEAD 200 with no Content-Type but Content-Disposition uses an unquoted filename,
    quoted filename with semicolons, or an RFC 5987 filename*, it should route to load_from_url.
    """
    fetcher = _InMemoryWebFetcher(
        head_response=FakeResponse(
            status_code=200,
            headers={"Content-Disposition": content_disposition},
        ),
        loaded_url_text="PDF extracted text",
    )

    result = get_url("https://x.test/doc.pdf", fetcher=fetcher)
    assert result == "PDF extracted text"
    assert fetcher.loaded_urls == ["https://x.test/doc.pdf"]


@pytest.mark.parametrize(
    "content_disposition",
    [
        "attachment; filename=noext",
        "attachment; x-filename=doc.pdf",
        "attachment; filename=\"fallback.pdf\"; filename*=UTF-8''report.unknownext",
    ],
)
def test_get_url_content_disposition_ignores_invalid_or_overridden_filenames(content_disposition: str) -> None:
    """
    Content-Disposition headers without an extension, with only a non-filename parameter,
    or where filename* overrides filename with an unsupported extension should not route to load_from_url.
    """
    fetcher = _InMemoryWebFetcher(
        head_response=FakeResponse(
            status_code=200,
            headers={"Content-Disposition": content_disposition},
        ),
        loaded_url_text="PDF extracted text",
    )

    result = get_url("https://x.test/doc.pdf", fetcher=fetcher)
    assert result == "Unsupported content-type [None] of URL."
    assert fetcher.loaded_urls == []


def test_get_url_html_encoding_fallback_when_decode_fails() -> None:
    """
    If charset_normalizer cannot detect encoding and UTF-8 decode fails, should fallback to response.text.
    """
    fetcher = _InMemoryWebFetcher(
        head_response=FakeResponse(status_code=200, headers={"Content-Type": "text/html"}),
        get_response=FakeResponse(
            status_code=200,
            headers={"Content-Type": "text/html"},
            content=b"\xff\xfe\x00\x00\xff",
            text="<html><body><p>ok</p></body></html>",
        ),
    )

    out = get_url("https://x.test/enc-fallback", fetcher=fetcher)
    assert "ok" in out


# ---------------------------
# Tests: extract_using_readabilipy
# ---------------------------


def test_extract_using_readabilipy_field_mapping_and_defaults() -> None:
    article = extract_using_readabilipy(
        "<html>...</html>",
        html_parser=_static_html_parser(
            ReadabilityArticlePayload(
                title="Hello",
                byline="Alice",
                plain_text=[ReadabilityTextBlock(type="text", text="world")],
            )
        ),
    )
    assert article.title == "Hello"
    assert article.author == "Alice"
    assert article.text == "world"


def test_extract_using_readabilipy_flattens_plain_text_items() -> None:
    """readabilipy returns plain_text as a list of blocks; the article text must be clean joined text,
    not the Python repr of that list, and HTML tags inside items must be stripped."""
    article = extract_using_readabilipy(
        "<html>...</html>",
        html_parser=_static_html_parser(
            ReadabilityArticlePayload(
                title="T",
                byline="A",
                plain_text=[
                    ReadabilityTextBlock(type="text", text="<p>First paragraph.</p>"),
                    ReadabilityTextBlock(type="text", text="Second paragraph."),
                    ReadabilityTextBlock(type="text", text=""),
                    "not-a-dict",
                ],
            )
        ),
    )
    assert article.text == "First paragraph.\nSecond paragraph."


def test_extract_using_readabilipy_defaults_when_missing() -> None:
    article = extract_using_readabilipy(
        "<html>...</html>", html_parser=_static_html_parser(ReadabilityArticlePayload())
    )
    assert article.title == ""
    assert article.author == ""
    assert article.text == ""
