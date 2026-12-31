"""OpenDocument Text (.odt) extractor used for RAG ingestion.

An .odt file is a ZIP archive whose ``content.xml`` holds the document body
in the ODF text namespace. Parsing it with the standard library avoids a new
dependency for what is, structurally, paragraphs and headings in XML.
"""

import zipfile
from typing import override
from xml.etree import ElementTree

from core.rag.extractor.extractor_base import BaseExtractor
from core.rag.models.document import Document

_TEXT_NS = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
_PARAGRAPH_TAGS = {f"{{{_TEXT_NS}}}p", f"{{{_TEXT_NS}}}h"}


class OdtExtractor(BaseExtractor):
    """Load odt files.

    Args:
        file_path: Path to the file to load.
    """

    def __init__(self, file_path: str):
        """Initialize with file path."""
        self._file_path = file_path

    @override
    def extract(self) -> list[Document]:
        return [Document(page_content=self._load_as_text(), metadata={"source": self._file_path})]

    def _load_as_text(self) -> str:
        try:
            with zipfile.ZipFile(self._file_path) as archive:
                content_xml = archive.read("content.xml")
        except (zipfile.BadZipFile, KeyError) as e:
            raise ValueError(f"File {self._file_path} is not a valid ODT document: {e}") from e

        root = ElementTree.fromstring(content_xml)
        # Paragraphs and headings appear in document order, including those
        # nested in lists and table cells, so one pass collects them all.
        paragraphs = ["".join(elem.itertext()).strip() for elem in root.iter() if elem.tag in _PARAGRAPH_TAGS]
        return "\n".join(paragraph for paragraph in paragraphs if paragraph)
