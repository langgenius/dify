import zipfile
from pathlib import Path

import pytest

from core.rag.extractor.odt_extractor import OdtExtractor

_CONTENT_XML = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-content
    xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
    xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
    xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0">
  <office:body>
    <office:text>
      <text:h>公司年度报告</text:h>
      <text:p>今年营业收入增长百分之二十，<text:span>净利润</text:span>达到五千万元。</text:p>
      <text:list>
        <text:list-item><text:p>第一项</text:p></text:list-item>
      </text:list>
      <table:table>
        <table:table-row>
          <table:table-cell><text:p>单元格内容</text:p></table:table-cell>
        </table:table-row>
      </table:table>
      <text:p></text:p>
    </office:text>
  </office:body>
</office:document-content>
"""


def _write_odt(path: Path, content_xml: str = _CONTENT_XML) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "mimetype",
            "application/vnd.oasis.opendocument.text",
            compress_type=zipfile.ZIP_STORED,
        )
        archive.writestr("content.xml", content_xml)
        archive.writestr(
            "META-INF/manifest.xml",
            '<?xml version="1.0"?>'
            '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"/>',
        )
    return path


class TestOdtExtractor:
    def test_extracts_headings_paragraphs_lists_and_tables(self, tmp_path: Path) -> None:
        file_path = _write_odt(tmp_path / "report.odt")

        docs = OdtExtractor(str(file_path)).extract()

        assert len(docs) == 1
        expected = "公司年度报告\n今年营业收入增长百分之二十，净利润达到五千万元。\n第一项\n单元格内容"
        assert docs[0].page_content == expected
        assert docs[0].metadata == {"source": str(file_path)}

    def test_rejects_file_that_is_not_a_zip_archive(self, tmp_path: Path) -> None:
        file_path = tmp_path / "broken.odt"
        file_path.write_bytes(b"not a zip archive")

        with pytest.raises(ValueError, match="not a valid ODT document"):
            OdtExtractor(str(file_path)).extract()

    def test_rejects_archive_without_content_xml(self, tmp_path: Path) -> None:
        file_path = tmp_path / "empty.odt"
        with zipfile.ZipFile(file_path, "w") as archive:
            archive.writestr("mimetype", "application/vnd.oasis.opendocument.text")

        with pytest.raises(ValueError, match="not a valid ODT document"):
            OdtExtractor(str(file_path)).extract()
