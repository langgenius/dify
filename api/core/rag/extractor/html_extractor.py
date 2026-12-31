"""Abstract interface for document loader implementations."""

from typing import override

from bs4 import BeautifulSoup, NavigableString, Tag

from core.rag.extractor.extractor_base import BaseExtractor
from core.rag.models.document import Document

# Elements that render as separate blocks. Without an explicit separator,
# BeautifulSoup's ``get_text()`` concatenates their text directly, merging
# the last word of one block with the first word of the next
# (e.g. ``<h1>Title</h1><p>Hello</p>`` becomes ``TitleHello``).
_BLOCK_ELEMENTS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "dd",
        "div",
        "dl",
        "dt",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "title",
        "tr",
        "ul",
    }
)

# Table cells render side by side, so they are separated by a space while
# the enclosing row (a block element) ends with a newline.
_CELL_ELEMENTS = frozenset({"td", "th"})


class HtmlExtractor(BaseExtractor):
    """
    Load html files.


    Args:
        file_path: Path to the file to load.
    """

    def __init__(self, file_path: str):
        """Initialize with file path."""
        self._file_path = file_path

    @override
    def extract(self) -> list[Document]:
        return [Document(page_content=self._load_as_text())]

    def _load_as_text(self) -> str:
        text: str = ""
        with open(self._file_path, "rb") as fp:
            soup = BeautifulSoup(fp, "html.parser")
            self._insert_block_boundaries(soup)
            text = soup.get_text()
            text = text.strip() if text else ""

        return text

    @staticmethod
    def _insert_block_boundaries(soup: BeautifulSoup) -> None:
        """Insert line breaks at block boundaries, keeping inline text intact.

        Inline elements (``<b>``, ``<a>``, ...) are left alone so a sentence
        containing them stays on one line, unlike ``get_text(separator="\\n")``
        which would split every text node onto its own line.
        """
        for line_break in soup.find_all("br"):
            line_break.replace_with("\n")

        for element in soup.find_all(list(_BLOCK_ELEMENTS)):
            # Text or an inline element directly before a block (e.g.
            # ``Hello<p>World</p>``) would otherwise merge with the block's
            # first word, because only the block's end gets a separator.
            previous = element.previous_sibling
            if (isinstance(previous, NavigableString) and previous.strip()) or (
                isinstance(previous, Tag) and previous.name not in _BLOCK_ELEMENTS | _CELL_ELEMENTS
            ):
                element.insert_before(NavigableString("\n"))
            element.append(NavigableString("\n"))

        for cell in soup.find_all(list(_CELL_ELEMENTS)):
            cell.append(NavigableString(" "))
