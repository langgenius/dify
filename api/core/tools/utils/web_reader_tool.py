import mimetypes
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol, TypedDict
from urllib.parse import unquote

import charset_normalizer
import cloudscraper
from readabilipy import simple_json_from_html_string

from core.file import remote_fetcher
from core.rag.extractor import extract_processor
from core.rag.extractor.extract_processor import ExtractProcessor

FULL_TEMPLATE = """
TITLE: {title}
AUTHOR: {author}
TEXT:

{text}
"""

type RequestTimeout = tuple[int, int] | float | None


class ReadabilityTextBlock(TypedDict, total=False):
    type: str
    text: str


class ReadabilityArticlePayload(TypedDict, total=False):
    title: str
    byline: str
    plain_text: Sequence[ReadabilityTextBlock | str]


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


class HtmlArticleParser(Protocol):
    """Callable boundary wrapping ``readabilipy.simple_json_from_html_string``."""

    def __call__(self, html: str, *, use_readability: bool = False) -> ReadabilityArticlePayload: ...


class WebReaderClient(Protocol):
    """External I/O and parsing boundary consumed by :func:`get_url`."""

    @property
    def supported_content_types(self) -> Sequence[str]: ...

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
        self,
        url: str,
        *,
        headers: dict[str, str],
        timeout: RequestTimeout = None,
    ) -> HttpResponse: ...

    def load_supported_url(self, url: str) -> str: ...

    def detect_encoding(self, content: bytes) -> str | None: ...

    def parse_html(self, html: str, *, use_readability: bool = False) -> ReadabilityArticlePayload: ...


def _default_parse_html(html: str, *, use_readability: bool = False) -> ReadabilityArticlePayload:
    """Parse raw ``readabilipy`` output into a typed :class:`ReadabilityArticlePayload`."""
    raw = simple_json_from_html_string(html, use_readability=use_readability)
    payload: ReadabilityArticlePayload = {}
    title = raw.get("title")
    if isinstance(title, str):
        payload["title"] = title
    byline = raw.get("byline")
    if isinstance(byline, str):
        payload["byline"] = byline
    plain_text = raw.get("plain_text")
    if isinstance(plain_text, list):
        blocks: list[ReadabilityTextBlock | str] = []
        for item in plain_text:
            if isinstance(item, dict):
                block: ReadabilityTextBlock = {}
                item_type = item.get("type")
                if isinstance(item_type, str):
                    block["type"] = item_type
                item_text = item.get("text")
                if isinstance(item_text, str):
                    block["text"] = item_text
                blocks.append(block)
            elif isinstance(item, str):
                blocks.append(item)
        payload["plain_text"] = blocks
    return payload


class _DefaultWebReaderClient:
    """Production :class:`WebReaderClient` backed by ``remote_fetcher``, ``cloudscraper``, and ``ExtractProcessor``."""

    @property
    def supported_content_types(self) -> Sequence[str]:
        return extract_processor.SUPPORT_URL_CONTENT_TYPES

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
            method,
            url,
            headers=headers,
            follow_redirects=follow_redirects,
            timeout=timeout,
        )

    def fetch_with_scraper(
        self,
        url: str,
        *,
        headers: dict[str, str],
        timeout: RequestTimeout = None,
    ) -> HttpResponse:
        scraper = cloudscraper.create_scraper()
        object.__setattr__(scraper, "perform_request", remote_fetcher.make_request)
        return scraper.get(url, headers=headers, timeout=timeout)

    def load_supported_url(self, url: str) -> str:
        return ExtractProcessor.load_from_url(url, return_text=True)

    def detect_encoding(self, content: bytes) -> str | None:
        detected = charset_normalizer.from_bytes(content).best()
        return detected.encoding if detected else None

    def parse_html(self, html: str, *, use_readability: bool = False) -> ReadabilityArticlePayload:
        return _default_parse_html(html, use_readability=use_readability)


def page_result(text: str, cursor: int, max_length: int) -> str:
    """Page through `text` and return a substring of `max_length` characters starting from `cursor`."""
    return text[cursor : cursor + max_length]


def get_url(
    url: str,
    user_agent: str | None = None,
    *,
    client: WebReaderClient | None = None,
) -> str:
    """Fetch URL and return the contents as a string.

    Preconditions:
        ``url`` is the target URL string; when provided, ``client`` satisfies
        :class:`WebReaderClient`.

    Postconditions:
        Returns extracted document text, formatted article text, an empty string
        when no article text is extracted, or a status/content-type error message.
    """
    active_client: WebReaderClient = client if client is not None else _DefaultWebReaderClient()
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko)"
        " Chrome/91.0.4472.124 Safari/537.36"
    }
    if user_agent:
        headers["User-Agent"] = user_agent

    main_content_type = None
    client_supported_types = list(active_client.supported_content_types)
    supported_content_types = client_supported_types + ["text/html"]
    response = active_client.request("HEAD", url, headers=headers, follow_redirects=True, timeout=(5, 10))

    if response.status_code == 200:
        # check content-type
        content_type = response.headers.get("Content-Type")
        if content_type:
            main_content_type = content_type.split(";")[0].strip()
        else:
            content_disposition = response.headers.get("Content-Disposition", "")
            filename_match = re.search(r'filename="([^"]+)"', content_disposition)
            if filename_match:
                filename = unquote(filename_match.group(1))
                extension = re.search(r"\.(\w+)$", filename)
                if extension:
                    main_content_type = mimetypes.guess_type(filename)[0]

        if main_content_type not in supported_content_types:
            return f"Unsupported content-type [{main_content_type}] of URL."

        if main_content_type in client_supported_types:
            return active_client.load_supported_url(url)

        response = active_client.request("GET", url, headers=headers, follow_redirects=True, timeout=(120, 300))
    elif response.status_code == 403:
        response = active_client.fetch_with_scraper(url, headers=headers, timeout=(120, 300))

    if response.status_code != 200:
        return f"URL returned status code {response.status_code}."

    # Detect encoding using charset_normalizer
    encoding = active_client.detect_encoding(response.content) or "utf-8"
    try:
        content = response.content.decode(encoding)
    except (UnicodeDecodeError, TypeError):
        content = response.text

    article = extract_using_readabilipy(content, html_parser=active_client.parse_html)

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


def extract_using_readabilipy(
    html: str,
    *,
    html_parser: HtmlArticleParser | None = None,
) -> Article:
    """Extract an :class:`Article` from HTML using readabilipy or an injected parser.

    Preconditions:
        ``html`` is decoded HTML text; when provided, ``html_parser`` satisfies
        :class:`HtmlArticleParser`.

    Postconditions:
        Returns an :class:`Article` with missing fields defaulted to empty strings
        and ``plain_text`` items stripped of HTML tags and joined by newlines.
    """
    parser: HtmlArticleParser = html_parser if html_parser is not None else _default_parse_html
    json_article = parser(html, use_readability=False)
    # readabilipy returns plain_text as a list of dicts whose "text" values
    # contain the (possibly HTML-tagged) paragraph content; flatten them into
    # a single clean text block.
    plain_text = json_article.get("plain_text") or []
    text = "\n".join(
        stripped
        for item in plain_text
        if isinstance(item, dict) and (stripped := re.sub(r"<[^>]+>", "", str(item.get("text") or "")).strip())
    )
    article = Article(
        title=json_article.get("title") or "",
        author=json_article.get("byline") or "",
        text=text,
    )

    return article


def get_image_upload_file_ids(content: str) -> list[str]:
    pattern = r"!\[image\]\((https?://.*?(file-preview|image-preview))\)"
    matches = re.findall(pattern, content)
    image_upload_file_ids: list[str] = []
    for match in matches:
        if match[1] == "file-preview":
            content_pattern = r"files/([^/]+)/file-preview"
        else:
            content_pattern = r"files/([^/]+)/image-preview"
        content_match = re.search(content_pattern, match[0])
        if content_match:
            image_upload_file_id = content_match.group(1)
            image_upload_file_ids.append(image_upload_file_id)
    return image_upload_file_ids
