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

    @pytest.mark.parametrize("indent", ["   ", ""], ids=["three-spaces", "column-zero"])
    def test_extract_splits_heading_after_list_contained_fenced_code(self, indent: str, tmp_path: Path) -> None:
        markdown = f"""Intro

- ```sh
  # This is a shell comment
  ```

Outside the list.

{indent}## Details
More text.
"""
        markdown_file = tmp_path / "example.md"
        markdown_file.write_text(markdown, encoding="utf-8")

        documents = MarkdownExtractor(
            file_path=str(markdown_file), encoding="utf-8", autodetect_encoding=False
        ).extract()

        assert len(documents) == 2
        assert "- ```sh\n  # This is a shell comment\n  ```" in documents[0].page_content
        assert documents[1].page_content == "\n\nDetails\nMore text."

    def test_markdown_to_tups_keeps_seven_hashes_in_body(self) -> None:
        markdown = "Intro\n\n####### not a heading\nMore text."

        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups(markdown)

        assert tups == [(None, f"{markdown}\n")]

    def test_markdown_to_tups_splits_three_space_heading_but_keeps_four_space_code(self) -> None:
        markdown = "Intro\n\n   ## Details\n    ## Code\nMore text."

        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups(markdown)

        assert tups == [(None, "Intro\n\n"), ("Details", "    ## Code\nMore text.\n")]

    def test_markdown_to_tups_splits_after_unclosed_list_fence_dedent(self) -> None:
        markdown = "Intro\n\n- ```sh\n  # shell comment\n\nDedented body.\n\n# Following heading\nEnd."

        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups(markdown)

        assert len(tups) == 2
        assert tups[0] == (None, "Intro\n\n- ```sh\n  # shell comment\n\nDedented body.\n\n")
        assert tups[1] == ("Following heading", "End.\n")

    def test_markdown_to_tups_splits_crlf_indented_heading_without_carriage_return(self) -> None:
        markdown = "Intro\r\n\r\n   ## Details\r\nMore text."

        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups(markdown)

        assert len(tups) == 2
        assert tups[1][0] == "Details"
        assert "\r" not in tups[1][0]
        assert "More text." in tups[1][1]

    def test_markdown_to_tups_splits_crlf_after_fenced_code(self) -> None:
        markdowns = (
            """# Intro
Before
```sh
# shell comment
```
After
## Details
More text.
""".replace("\n", "\r\n"),
            """# Intro
Before
```sh
# shell comment
```
After
## Details
More text.
""".replace("\n", "\r"),
            """# Intro
Before

- ```sh
  # shell comment
  ```

Outside the list.

## Details
More text.
""".replace("\n", "\r\n"),
        )

        extractor = MarkdownExtractor(file_path="dummy_path")

        for markdown in markdowns:
            tups = extractor.markdown_to_tups(markdown)
            headed_tups = [(header, body) for header, body in tups if header is not None]

            assert [header for header, _ in headed_tups] == ["Intro", "Details"]
            assert "# shell comment" in headed_tups[0][1]
            assert headed_tups[1][0] == "Details"
            assert "More text." in headed_tups[1][1]

    def test_markdown_to_tups_only_splits_top_level_atx_headings(self) -> None:
        markdown = """# Intro

- ## List heading

> # Quote heading

Setext heading
---

```sh
# Code heading
# Still code"""

        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups(markdown)

        assert [header for header, _ in tups if header is not None] == ["Intro"]
        assert "## List heading" in tups[1][1]
        assert "> # Quote heading" in tups[1][1]
        assert "Setext heading\n---" in tups[1][1]
        assert "# Code heading\n# Still code" in tups[1][1]

    @pytest.mark.parametrize(
        "list_block",
        [
            "1. ```sh\n   # shell comment\n   ```",
            "- - ```sh\n      # shell comment\n      ```",
        ],
        ids=["ordered-list", "nested-list"],
    )
    def test_markdown_to_tups_keeps_list_fence_comment_and_splits_after_list(self, list_block: str) -> None:
        markdown = f"Intro\n\n{list_block}\n\n# After list\nMore text."

        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups(markdown)

        assert len(tups) == 2
        assert "# shell comment" in tups[0][1]
        assert tups[1] == ("After list", "More text.\n")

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
