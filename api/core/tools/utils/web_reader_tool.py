import mimetypes
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import unquote

import charset_normalizer
import cloudscraper
from pydantic import BaseModel
from readabilipy import simple_json_from_html_string

from core.file import remote_fetcher
from services.extraction.processor import SUPPORT_URL_CONTENT_TYPES, ExtractProcessor

FULL_TEMPLATE = """
TITLE: {title}
AUTHOR: {author}
TEXT:

{text}
"""

type RequestTimeout = tuple[int, int] | float | None


class ReadabilityTextBlock(BaseModel):
    type: str | None = None
    text: str | None = None


class ReadabilityArticlePayload(BaseModel):
    title: str | None = None
    byline: str | None = None
    plain_text: Sequence[ReadabilityTextBlock | str] | None = None


type HtmlArticleParser = Callable[[str], ReadabilityArticlePayload]


class HttpResponse(Protocol):
    """Minimal HTTP response surface consumed by :func:`get_url`."""

    @property
    def status_code(self) -> int: ...
    @property
    def headers(self) -> Mapping[str, str]: ...
    @property
    def content(self) -> bytes: ...
    @property
    def text(self) -> str: ...


class WebFetcher(Protocol):
    """External network I/O boundary consumed by :func:`get_url`."""

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        follow_redirects: bool = True,
        timeout: RequestTimeout = None,
    ) -> HttpResponse: ...
    def fetch_with_scraper(
        self, url: str, *, headers: dict[str, str], timeout: RequestTimeout = None
    ) -> HttpResponse: ...
    def load_from_url(self, url: str) -> str: ...


class _DefaultWebFetcher:
    """Production :class:`WebFetcher` backed by ``remote_fetcher``, ``cloudscraper``, and ``ExtractProcessor``."""

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        follow_redirects: bool = True,
        timeout: RequestTimeout = None,
    ) -> HttpResponse:
        return remote_fetcher.make_request(
            method, url, headers=headers, follow_redirects=follow_redirects, timeout=timeout
        )

    def fetch_with_scraper(self, url: str, *, headers: dict[str, str], timeout: RequestTimeout = None) -> HttpResponse:
        scraper = cloudscraper.create_scraper()
        object.__setattr__(scraper, "perform_request", remote_fetcher.make_request)
        return scraper.get(url, headers=headers, timeout=timeout)

    def load_from_url(self, url: str) -> str:
        return ExtractProcessor.load_from_url(url, return_text=True)


def _parse_html_with_readabilipy(html: str) -> ReadabilityArticlePayload:
    return ReadabilityArticlePayload.model_validate(simple_json_from_html_string(html, use_readability=False))


def page_result(text: str, cursor: int, max_length: int) -> str:
    """Page through `text` and return a substring of `max_length` characters starting from `cursor`."""
    return text[cursor : cursor + max_length]


def _extract_content_disposition_filename(content_disposition: str) -> str | None:
    """Extract filename from a Content-Disposition header, preferring RFC 5987 filename*."""
    if not content_disposition:
        return None

    extended_filename: str | None = None
    fallback_filename: str | None = None

    for match in re.finditer(
        r'(?:^|;)\s*([^=;\s]+)\s*=\s*(?:"([^"]*)"|([^;]*))',
        content_disposition,
    ):
        param_name = match.group(1).lower()
        quoted_val, unquoted_val = match.group(2), match.group(3)
        if param_name == "filename*" and extended_filename is None:
            raw_val = (quoted_val if quoted_val is not None else unquoted_val).strip()
            if not raw_val:
                continue
            parts = raw_val.split("'", 2)
            if len(parts) == 3:
                charset, _, encoded = parts
                try:
                    decoded = unquote(encoded, encoding=charset or "utf-8")
                except LookupError:
                    decoded = unquote(encoded)
            else:
                decoded = unquote(raw_val)
            if decoded:
                extended_filename = decoded
        elif param_name == "filename" and fallback_filename is None:
            raw_val = quoted_val if quoted_val is not None else unquoted_val.strip()
            if raw_val:
                fallback_filename = unquote(raw_val)

    return extended_filename or fallback_filename


def get_url(url: str, user_agent: str | None = None, *, fetcher: WebFetcher | None = None) -> str:
    """Fetch URL and return the contents as a string.

    Preconditions: ``url`` is the target URL; when provided, ``fetcher`` satisfies :class:`WebFetcher`.
    Postconditions: returns extracted text, formatted article text, empty string if no text, or an error message.
    """
    active_fetcher: WebFetcher = fetcher if fetcher is not None else _DefaultWebFetcher()
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko)"
        " Chrome/91.0.4472.124 Safari/537.36"
    }
    if user_agent:
        headers["User-Agent"] = user_agent

    main_content_type = None
    supported_content_types = SUPPORT_URL_CONTENT_TYPES + ["text/html"]
    response = active_fetcher.request("HEAD", url, headers=headers, follow_redirects=True, timeout=(5, 10))

    if response.status_code == 200:
        # check content-type
        content_type = response.headers.get("Content-Type")
        if content_type:
            main_content_type = content_type.split(";")[0].strip()
        else:
            content_disposition = response.headers.get("Content-Disposition", "")
            filename = _extract_content_disposition_filename(content_disposition)
            if filename:
                extension = re.search(r"\.(\w+)$", filename)
                if extension:
                    main_content_type = mimetypes.guess_type(filename)[0]

        if main_content_type not in supported_content_types:
            return f"Unsupported content-type [{main_content_type}] of URL."

        if main_content_type in SUPPORT_URL_CONTENT_TYPES:
            return active_fetcher.load_from_url(url)

        response = active_fetcher.request("GET", url, headers=headers, follow_redirects=True, timeout=(120, 300))
    elif response.status_code == 403:
        response = active_fetcher.fetch_with_scraper(url, headers=headers, timeout=(120, 300))

    if response.status_code != 200:
        return f"URL returned status code {response.status_code}."

    # Detect encoding using charset_normalizer
    detected_encoding = charset_normalizer.from_bytes(response.content).best()
    encoding = detected_encoding.encoding if detected_encoding else "utf-8"
    try:
        content = response.content.decode(encoding)
    except (UnicodeDecodeError, TypeError):
        content = response.text

    article = extract_using_readabilipy(content)

    if not article.text:
        return ""

    res = FULL_TEMPLATE.format(
        title=article.title,
        author=article.author,
        text=article.text,
    )

    return res


@dataclass
class Article:
    title: str
    author: str
    text: str


def extract_using_readabilipy(html: str, *, html_parser: HtmlArticleParser | None = None) -> Article:
    """Extract an :class:`Article` from HTML using readabilipy or an injected parser.

    Preconditions: ``html`` is decoded HTML text; when provided, ``html_parser`` returns a parsed payload.
    Postconditions: returns an :class:`Article` with missing fields defaulted to ``""`` and stripped text blocks.
    """
    parser: HtmlArticleParser = html_parser if html_parser is not None else _parse_html_with_readabilipy
    parsed = parser(html)
    # readabilipy returns plain_text blocks whose "text" values contain the
    # (possibly HTML-tagged) paragraph content; flatten them into a single clean text block.
    text = "\n".join(
        stripped
        for item in (parsed.plain_text or ())
        if isinstance(item, ReadabilityTextBlock) and (stripped := re.sub(r"<[^>]+>", "", item.text or "").strip())
    )
    return Article(
        title=parsed.title or "",
        author=parsed.byline or "",
        text=text,
    )
