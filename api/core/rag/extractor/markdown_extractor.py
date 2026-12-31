"""Abstract interface for document loader implementations."""

import re
from pathlib import Path
from typing import override

from markdown_it.rules_inline.autolink import AUTOLINK_RE, EMAIL_RE

from core.rag.extractor.extractor_base import BaseExtractor
from core.rag.extractor.helpers import detect_file_encodings
from core.rag.models.document import Document

# A closing fence repeats the opening marker at least as many times.
_FENCED_CODE = re.compile(
    r"^ {0,3}(?:(?P<backticks>`{3,})[^`\n]*|(?P<tildes>~{3,})[^\n]*)\n"
    r"[\s\S]*?(?:^ {0,3}(?(backticks)(?P=backticks)`*|(?P=tildes)~*)[ \t]*(?:\n|\Z)|\Z)",
    re.MULTILINE,
)
_AUTOLINK = "|".join(pattern.pattern.removeprefix("^").removesuffix("$") for pattern in (AUTOLINK_RE, EMAIL_RE))
# HTML tokens stay on one line, so each unclosed token stops scanning at the newline.
_HTML_SPACE = r"[^\S\n]"
_HTML_ATTRIBUTE_VALUE = r"""(?:[^"'=<>`\x00-\x20]+|'[^'\n]*'|"[^"\n]*")"""
_HTML_ATTRIBUTE = (
    rf"(?:{_HTML_SPACE}+[A-Za-z_:][A-Za-z0-9:._-]*"
    rf"(?:{_HTML_SPACE}*={_HTML_SPACE}*{_HTML_ATTRIBUTE_VALUE})?)"
)
_HTML_TOKEN = (
    rf"<[A-Za-z][A-Za-z0-9-]*{_HTML_ATTRIBUTE}*{_HTML_SPACE}*/?>"
    rf"|</[A-Za-z][A-Za-z0-9-]*{_HTML_SPACE}*>"
    r"|<!---?>|<!--(?:[^-\n]|-[^-\n]|--[^>\n])*-->"
    r"|<\?.*?\?>|<![A-Za-z][^>\n]*>|<!\[CDATA\[.*?\]\]>"
)
# Possessive backtick runs keep an unmatched delimiter from being split into shorter ones.
_INLINE_MARKUP = re.compile(
    r"\\[\\`<]|"
    rf"{_HTML_TOKEN}|"
    rf"(?P<autolink><(?:{_AUTOLINK})>)|"
    r"(?P<code>(?P<ticks>`++)(?:[^`\n]++|`++|\n(?![ \t]*\n))*?(?<!`)(?P=ticks)(?!`))|`++"
)
_ANGLE_TEXT = re.compile(r"<.*?>")


def _strip_html_outside_code_and_autolinks(text: str) -> str:
    """Clean a Markdown section body, preserving fenced code, code spans, and autolinks verbatim.

    Apply the legacy angle-bracket substitution to prose. Return the original
    formatting outside the removed ranges, with no I/O.
    """
    if "<" not in text or ">" not in text:
        return text

    def strip_prose(prose: str) -> str:
        # Match escapes and HTML tokens too, so their contents cannot start a code span or autolink.
        parts = []
        start = 0
        for match in _INLINE_MARKUP.finditer(prose):
            if match.lastgroup in {"autolink", "code"}:
                parts.extend((_ANGLE_TEXT.sub("", prose[start : match.start()]), match[0]))
                start = match.end()
        parts.append(_ANGLE_TEXT.sub("", prose[start:]))
        return "".join(parts)

    parts = []
    start = 0
    for fence in _FENCED_CODE.finditer(text):
        parts.extend((strip_prose(text[start : fence.start()]), fence[0]))
        start = fence.end()
    parts.append(strip_prose(text[start:]))
    return "".join(parts)


class MarkdownExtractor(BaseExtractor):
    """Load Markdown files.


    Args:
        file_path: Path to the file to load.
    """

    def __init__(
        self,
        file_path: str,
        remove_hyperlinks: bool = False,
        remove_images: bool = False,
        encoding: str | None = None,
        autodetect_encoding: bool = True,
    ):
        """Initialize with file path."""
        self._file_path = file_path
        self._remove_hyperlinks = remove_hyperlinks
        self._remove_images = remove_images
        self._encoding = encoding
        self._autodetect_encoding = autodetect_encoding

    @override
    def extract(self) -> list[Document]:
        """Load from file path."""
        tups = self.parse_tups(self._file_path)
        documents = []
        for header, value in tups:
            value = value.strip()
            if header is None:
                documents.append(Document(page_content=value))
            else:
                documents.append(Document(page_content=f"\n\n{header}\n{value}"))

        return documents

    def markdown_to_tups(self, markdown_text: str) -> list[tuple[str | None, str]]:
        """Convert a markdown file to a dictionary.

        The keys are the headers and the values are the text under each header.

        """
        markdown_tups: list[tuple[str | None, str]] = []
        lines = markdown_text.split("\n")

        current_header = None
        current_text = ""
        fence_marker = None
        fence_length = 0

        for line in lines:
            fence_match = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
            if fence_marker is not None:
                if (
                    fence_match
                    and fence_match.group(1)[0] == fence_marker
                    and len(fence_match.group(1)) >= fence_length
                    and re.fullmatch(r"[ \t]*", fence_match.group(2))
                ):
                    fence_marker = None
                    fence_length = 0
                current_text += line + "\n"
                continue
            if fence_match:
                marker = fence_match.group(1)
                info = fence_match.group(2)
                if marker[0] == "~" or "`" not in info:
                    fence_marker = marker[0]
                    fence_length = len(marker)
                    current_text += line + "\n"
                    continue
            header_match = re.match(r"^#+\s", line)
            if header_match:
                markdown_tups.append((current_header, current_text))
                current_header = line
                current_text = ""
            else:
                current_text += line + "\n"
        markdown_tups.append((current_header, current_text))

        markdown_tups = [
            (re.sub(r"#", "", key).strip() if key else None, _strip_html_outside_code_and_autolinks(value))
            for key, value in markdown_tups
        ]

        return markdown_tups

    def remove_images(self, content: str) -> str:
        """Get a dictionary of a markdown file from its path."""
        pattern = r"!{1}\[\[(.*)\]\]"
        content = re.sub(pattern, "", content)
        return content

    def remove_hyperlinks(self, content: str) -> str:
        """Get a dictionary of a markdown file from its path."""
        pattern = r"\[(.*?)\]\((.*?)\)"
        content = re.sub(pattern, r"\1", content)
        return content

    def parse_tups(self, filepath: str) -> list[tuple[str | None, str]]:
        """Parse file into tuples."""
        content = ""
        try:
            content = Path(filepath).read_text(encoding=self._encoding)
        except UnicodeDecodeError as e:
            if self._autodetect_encoding:
                detected_encodings = detect_file_encodings(filepath)
                for encoding in detected_encodings:
                    try:
                        content = Path(filepath).read_text(encoding=encoding.encoding)
                        break
                    except UnicodeDecodeError:
                        continue
            else:
                raise RuntimeError(f"Error loading {filepath}") from e
        except Exception as e:
            raise RuntimeError(f"Error loading {filepath}") from e

        if self._remove_hyperlinks:
            content = self.remove_hyperlinks(content)

        if self._remove_images:
            content = self.remove_images(content)

        return self.markdown_to_tups(content)
