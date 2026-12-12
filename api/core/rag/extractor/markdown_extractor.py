"""Abstract interface for document loader implementations."""

import re
from pathlib import Path
from typing import override

from core.rag.extractor.extractor_base import BaseExtractor
from core.rag.extractor.helpers import detect_file_encodings
from core.rag.models.document import Document

# A list marker ("- ", "* ", "+ ", "1. ", "1) ") that starts a line, possibly nested.
_LIST_MARKER = r" {0,3}(?:[-*+]|\d{1,9}[.)])(?:[ \t]+|(?=\r?$))"
# A fenced code block may open on the same line as one or more list markers ("- ```sh").
_FENCE_OPEN_RE = re.compile(r"^(?P<prefix>(?:" + _LIST_MARKER + r")*) {0,3}(?P<fence>`{3,}|~{3,})(?P<info>.*)$")
_FENCE_LINE_RE = re.compile(r"^(?P<indent>[ \t]*)(?P<fence>`{3,}|~{3,})[ \t\r]*$")
# ATX headings allow up to three leading spaces and one to six "#" (CommonMark).
_ATX_HEADING_RE = re.compile(r"^ {0,3}#{1,6}(?:[ \t]+[^\n]*?)?[ \t]*\r?$")


def _columns(text: str) -> int:
    return len(text.expandtabs(4))


class _OpenFence:
    """A fenced code block that the scanner is inside."""

    def __init__(self, marker: str, length: int, content_column: int, list_content_column: int | None):
        self.marker = marker
        self.length = length
        self.content_column = content_column
        self.list_content_column = list_content_column

    @classmethod
    def opened_by(cls, line: str) -> "_OpenFence | None":
        match = _FENCE_OPEN_RE.match(line)
        if not match:
            return None
        fence = match.group("fence")
        info = match.group("info")
        if fence[0] == "`" and "`" in info:
            return None
        prefix = match.group("prefix")
        content_column = _columns(prefix)
        return cls(
            marker=fence[0],
            length=len(fence),
            content_column=content_column,
            list_content_column=content_column if prefix else None,
        )

    def is_closed_by(self, line: str) -> bool:
        match = _FENCE_LINE_RE.match(line)
        if not match or match.group("fence")[0] != self.marker or len(match.group("fence")) < self.length:
            return False
        indent = _columns(match.group("indent"))
        return self.content_column <= indent <= self.content_column + 3

    def list_item_ended_before(self, line: str) -> bool:
        if self.list_content_column is None or line.strip() == "":
            return False
        indent = len(line) - len(line.lstrip(" \t"))
        return _columns(line[:indent]) < self.list_content_column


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
        fence: _OpenFence | None = None

        index = 0
        while index < len(lines):
            line = lines[index]
            if fence is not None:
                if fence.is_closed_by(line):
                    fence = None
                elif fence.list_item_ended_before(line):
                    # The enclosing list item ended, which also ends its unclosed fence.
                    fence = None
                    continue
                current_text += line + "\n"
                index += 1
                continue
            fence = _OpenFence.opened_by(line)
            if fence is not None:
                current_text += line + "\n"
            elif _ATX_HEADING_RE.match(line):
                markdown_tups.append((current_header, current_text))
                current_header = line
                current_text = ""
            else:
                current_text += line + "\n"
            index += 1
        markdown_tups.append((current_header, current_text))

        markdown_tups = [
            (re.sub(r"#", "", key).strip() if key else None, re.sub(r"<.*?>", "", value))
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
