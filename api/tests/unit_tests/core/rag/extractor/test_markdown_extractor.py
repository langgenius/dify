from pathlib import Path
from typing import NoReturn

import pytest

import core.rag.extractor.markdown_extractor as markdown_module
from core.rag.extractor.helpers import FileEncoding
from core.rag.extractor.markdown_extractor import MarkdownExtractor


class TestMarkdownExtractor:
    def test_markdown_to_tups(self) -> None:
        markdown = """
this is some text without header

# title 1
this is balabala text

## title 2
this is more specific text.
        """
        extractor = MarkdownExtractor(file_path="dummy_path")
        updated_output = extractor.markdown_to_tups(markdown)

        assert len(updated_output) == 3
        first = updated_output[0]
        assert first[0] is None
        assert first[1].strip() == "this is some text without header"

        title_1, value = updated_output[1]
        assert title_1 is not None
        assert title_1.strip() == "title 1"
        assert value.strip() == "this is balabala text"

    def test_markdown_to_tups_keeps_code_block_headers_literal(self) -> None:
        markdown = """# Header
before
```python
# this is not a heading
print('x')
```
after
"""
        extractor = MarkdownExtractor(file_path="dummy_path")

        tups = extractor.markdown_to_tups(markdown)

        assert len(tups) == 2
        assert tups[1][0] == "Header"
        assert "# this is not a heading" in tups[1][1]

    @pytest.mark.parametrize(
        "fence",
        [
            "~~~python\n# example comment\n~~~~ \t",
            "  ```python\n# example comment\n  ```",
            "````python\n```\n# example comment\n````",
            "~~~python\n```\n# example comment\n~~~",
        ],
    )
    def test_extract_ignores_headings_inside_fenced_code(self, fence: str, tmp_path: Path) -> None:
        markdown = f"# Intro\nbefore\n{fence}\n# Next\nafter"
        markdown_file = tmp_path / "example.md"
        markdown_file.write_text(markdown, encoding="utf-8")

        documents = MarkdownExtractor(
            file_path=str(markdown_file), encoding="utf-8", autodetect_encoding=False
        ).extract()
        nonempty_documents = [document.page_content for document in documents if document.page_content]

        assert len(nonempty_documents) == 2
        assert nonempty_documents[0].startswith("\n\nIntro\n")
        assert "# example comment" in nonempty_documents[0]
        assert nonempty_documents[1].startswith("\n\nNext\n")

    def test_markdown_to_tups_does_not_open_backtick_fence_with_backtick_in_info(self) -> None:
        markdown = "# Intro\n```py`thon\n# Next\nafter"

        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups(markdown)

        assert [header for header, _ in tups if header is not None] == ["Intro", "Next"]

    def test_remove_images_and_hyperlinks(self) -> None:
        extractor = MarkdownExtractor(file_path="dummy_path")

        with_images = "before ![[image.png]] after"
        with_links = "[OpenAI](https://openai.com)"

        assert extractor.remove_images(with_images) == "before  after"
        assert extractor.remove_hyperlinks(with_links) == "OpenAI"

    def test_parse_tups_reads_file_and_applies_options(self, tmp_path: Path) -> None:
        markdown_file = tmp_path / "doc.md"
        markdown_file.write_text("# Header\nText with [link](https://example.com) and ![[img.png]]", encoding="utf-8")

        extractor = MarkdownExtractor(
            file_path=str(markdown_file),
            remove_hyperlinks=True,
            remove_images=True,
            autodetect_encoding=False,
        )

        tups = extractor.parse_tups(str(markdown_file))

        assert len(tups) == 2
        assert tups[1][0] == "Header"
        assert "[link]" not in tups[1][1]
        assert "img.png" not in tups[1][1]

    def test_parse_tups_autodetects_encoding_after_decode_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        extractor = MarkdownExtractor(file_path="dummy_path", autodetect_encoding=True)

        calls: list[str | None] = []

        def fake_read_text(_self, encoding: str | None = None) -> str:
            calls.append(encoding)
            if encoding is None:
                raise UnicodeDecodeError("utf-8", b"x", 0, 1, "fail")
            if encoding == "bad-encoding":
                raise UnicodeDecodeError("utf-8", b"x", 0, 1, "fail")
            return "# H\ncontent"

        monkeypatch.setattr(Path, "read_text", fake_read_text, raising=True)
        monkeypatch.setattr(
            markdown_module,
            "detect_file_encodings",
            lambda _: [
                FileEncoding(encoding="bad-encoding", confidence=0.0, language=None),
                FileEncoding(encoding="utf-8", confidence=1.0, language=None),
            ],
        )

        tups = extractor.parse_tups("dummy_path")

        assert len(tups) == 2
        assert calls == [None, "bad-encoding", "utf-8"]

    def test_parse_tups_decode_error_with_autodetect_disabled_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        extractor = MarkdownExtractor(file_path="dummy_path", autodetect_encoding=False)

        def raise_decode(_self, encoding: str | None = None) -> NoReturn:
            raise UnicodeDecodeError("utf-8", b"x", 0, 1, "fail")

        monkeypatch.setattr(Path, "read_text", raise_decode, raising=True)

        with pytest.raises(RuntimeError, match="Error loading dummy_path"):
            extractor.parse_tups("dummy_path")

    def test_parse_tups_autodetect_all_attempts_fail_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        extractor = MarkdownExtractor(file_path="dummy_path", autodetect_encoding=True)

        def raise_decode(_self, encoding: str | None = None) -> NoReturn:
            raise UnicodeDecodeError("utf-8", b"x", 0, 1, "fail")

        monkeypatch.setattr(Path, "read_text", raise_decode, raising=True)
        monkeypatch.setattr(
            markdown_module,
            "detect_file_encodings",
            lambda _: [FileEncoding(encoding="bad", confidence=0.0, language=None)],
        )

        with pytest.raises(RuntimeError, match="all detected encodings failed"):
            extractor.parse_tups("dummy_path")

    def test_parse_tups_empty_detection_list_raises_with_original_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        extractor = MarkdownExtractor(file_path="dummy_path", autodetect_encoding=True)

        def raise_decode(_self, encoding: str | None = None) -> NoReturn:
            raise UnicodeDecodeError("utf-8", b"x", 0, 1, "detection found nothing")

        monkeypatch.setattr(Path, "read_text", raise_decode, raising=True)
        monkeypatch.setattr(markdown_module, "detect_file_encodings", lambda _: [])

        with pytest.raises(RuntimeError, match="all detected encodings failed") as excinfo:
            extractor.parse_tups("dummy_path")

        assert isinstance(excinfo.value.__cause__, UnicodeDecodeError)

    def test_parse_tups_other_exceptions_are_wrapped(self, monkeypatch: pytest.MonkeyPatch) -> None:
        extractor = MarkdownExtractor(file_path="dummy_path")

        def raise_other(_self, encoding: str | None = None) -> NoReturn:
            raise OSError("disk error")

        monkeypatch.setattr(Path, "read_text", raise_other, raising=True)

        with pytest.raises(RuntimeError, match="Error loading dummy_path"):
            extractor.parse_tups("dummy_path")

    def test_extract_builds_documents_for_header_and_non_header(self, monkeypatch: pytest.MonkeyPatch) -> None:
        extractor = MarkdownExtractor(file_path="dummy_path")
        monkeypatch.setattr(extractor, "parse_tups", lambda _: [(None, "plain"), ("Header", "value")])

        docs = extractor.extract()

        assert [doc.page_content for doc in docs] == ["plain", "\n\nHeader\nvalue"]
