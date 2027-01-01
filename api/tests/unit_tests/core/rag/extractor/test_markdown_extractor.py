from pathlib import Path
from types import SimpleNamespace
from typing import NoReturn

import pytest

import core.rag.extractor.markdown_extractor as markdown_module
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

        assert updated_output == [
            (None, "\nthis is some text without header\n\n"),
            ("title 1", "this is balabala text\n\n"),
            ("title 2", "this is more specific text.\n        \n"),
        ]

    @pytest.mark.parametrize(
        "fence",
        [
            "~~~python\n# example comment\n~~~~ \t",
            "  ```python\n# example comment\n  ```",
            "````python\n```\n# example comment\n````",
            "~~~python\n```\n# example comment\n~~~",
            "```python\n# example comment\nprint('x')\n```\nafter fence",
        ],
    )
    def test_extract_ignores_headings_inside_fenced_code(self, fence: str, tmp_path: Path) -> None:
        markdown = f"# Intro\nbefore\n{fence}\n# Next\nafter"
        markdown_file = tmp_path / "example.md"
        markdown_file.write_text(markdown, encoding="utf-8")

        documents = MarkdownExtractor(
            file_path=str(markdown_file), encoding="utf-8", autodetect_encoding=False
        ).extract()

        # The first document is the empty text before the first heading.
        assert [document.page_content for document in documents] == [
            "",
            f"\n\nIntro\nbefore\n{fence.rstrip()}",
            "\n\nNext\nafter",
        ]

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

        assert tups == [(None, ""), ("Header", "Text with link and \n")]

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
            lambda _: [SimpleNamespace(encoding="bad-encoding"), SimpleNamespace(encoding="utf-8")],
        )

        tups = extractor.parse_tups("dummy_path")

        assert tups == [(None, ""), ("H", "content\n")]
        assert calls == [None, "bad-encoding", "utf-8"]

    def test_parse_tups_decode_error_with_autodetect_disabled_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        extractor = MarkdownExtractor(file_path="dummy_path", autodetect_encoding=False)

        def raise_decode(_self, encoding: str | None = None) -> NoReturn:
            raise UnicodeDecodeError("utf-8", b"x", 0, 1, "fail")

        monkeypatch.setattr(Path, "read_text", raise_decode, raising=True)

        with pytest.raises(RuntimeError, match="Error loading dummy_path"):
            extractor.parse_tups("dummy_path")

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


class TestMarkdownExtractorListFencesAndIndentedHeadings:
    """Regression cases for https://github.com/langgenius/dify/issues/48059."""

    ISSUE_MARKDOWN = (
        "Intro\n\n- ```sh\n  # This is a shell comment\n  ```\n\nOutside the list.\n\n   ## Details\nMore text.\n"
    )

    def test_extract_splits_at_indented_heading_after_list_contained_fence(self, tmp_path: Path) -> None:
        markdown_file = tmp_path / "issue.md"
        markdown_file.write_text(self.ISSUE_MARKDOWN, encoding="utf-8")

        documents = MarkdownExtractor(
            file_path=str(markdown_file), encoding="utf-8", autodetect_encoding=False
        ).extract()

        assert len(documents) == 2
        assert "# This is a shell comment" in documents[0].page_content
        assert "Details" not in documents[0].page_content
        assert documents[1].page_content.startswith("\n\nDetails\n")

    def test_list_contained_fence_does_not_hide_following_heading(self) -> None:
        markdown = (
            "Intro\n\n- ```sh\n  # This is a shell comment\n  ```\n\nOutside the list.\n\n## Details\nMore text.\n"
        )

        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups(markdown)

        assert [header for header, _ in tups] == [None, "Details"]
        assert "# This is a shell comment" in tups[0][1]

    @pytest.mark.parametrize(
        "opener",
        ["1. ```", "* ~~~python", "  - ```", "- - ```"],
    )
    def test_fence_opened_after_list_markers_keeps_code_literal(self, opener: str) -> None:
        markdown = f"{opener}\n    # not a heading\n    ```\n    ~~~\n\n## After\n"

        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups(markdown)

        assert [header for header, _ in tups if header is not None] == ["After"]

    def test_unclosed_list_fence_ends_with_its_list_item(self) -> None:
        markdown = "- ```\n  code\n\n## After\n"

        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups(markdown)

        assert [header for header, _ in tups] == [None, "After"]

    def test_heading_may_be_indented_up_to_three_spaces(self) -> None:
        markdown = "a\n   ## H\nb\n\n    ## code\n"

        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups(markdown)

        assert [header for header, _ in tups] == [None, "H"]
        assert "    ## code" in tups[1][1]

    def test_seven_hashes_is_not_a_heading(self) -> None:
        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups("Intro\n####### not a heading\nmore\n")

        assert [header for header, _ in tups] == [None]

    def test_crlf_headings_are_still_headings(self) -> None:
        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups("# A\r\nx\r\n## B\r\ny\r\n")

        assert [header for header, _ in tups] == [None, "A", "B"]
