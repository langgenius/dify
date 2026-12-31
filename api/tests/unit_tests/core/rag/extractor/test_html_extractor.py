from pathlib import Path

from core.rag.extractor.html_extractor import HtmlExtractor


def _extract(tmp_path: Path, html: str) -> str:
    file_path = tmp_path / "sample.html"
    file_path.write_text(html, encoding="utf-8")
    docs = HtmlExtractor(str(file_path)).extract()
    assert len(docs) == 1
    return docs[0].page_content


class TestHtmlExtractor:
    def test_extract_returns_text_content(self, tmp_path: Path) -> None:
        content = _extract(tmp_path, "<html><body><h1>Title</h1><p>Hello</p></body></html>")

        assert content == "Title\nHello"

    def test_block_boundaries_do_not_merge_words(self, tmp_path: Path) -> None:
        content = _extract(
            tmp_path,
            "<html><head><title>Guide</title></head><body>"
            "<h1>Refund Policy</h1>"
            "<p>Customers may request a refund</p>"
            "<p>within 30 days.</p>"
            "</body></html>",
        )

        assert content == "Guide\nRefund Policy\nCustomers may request a refund\nwithin 30 days."

    def test_list_items_and_table_cells_are_separated(self, tmp_path: Path) -> None:
        content = _extract(
            tmp_path,
            "<ul><li>First item</li><li>Second item</li></ul>"
            "<table><tr><th>Name</th><th>Price</th></tr>"
            "<tr><td>Apple</td><td>10</td></tr></table>",
        )

        assert "First item\nSecond item" in content
        assert "Name Price" in content
        assert "Apple 10" in content
        assert "NamePrice" not in content

    def test_inline_elements_stay_on_the_same_line(self, tmp_path: Path) -> None:
        content = _extract(
            tmp_path,
            "<p>Price: <b>10</b> dollars, see <a href='/refund'>the policy</a> for details.</p><p>Next paragraph.</p>",
        )

        assert content == "Price: 10 dollars, see the policy for details.\nNext paragraph."

    def test_text_before_a_block_is_not_merged(self, tmp_path: Path) -> None:
        content = _extract(tmp_path, "<body>Hello<p>World</p>Again</body>")

        assert content == "Hello\nWorld\nAgain"

    def test_br_becomes_a_line_break(self, tmp_path: Path) -> None:
        content = _extract(tmp_path, "<p>Line one<br>Line two</p>")

        assert content == "Line one\nLine two"

    def test_load_as_text_strips_whitespace_and_handles_empty(self, tmp_path: Path) -> None:
        file_path = tmp_path / "sample.html"
        file_path.write_text("<html><body>   \n  </body></html>", encoding="utf-8")

        extractor = HtmlExtractor(str(file_path))

        assert extractor._load_as_text() == ""
