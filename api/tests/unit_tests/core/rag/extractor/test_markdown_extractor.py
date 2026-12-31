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

    def test_markdown_to_tups_preserves_hash_and_angle_bracket_code(self) -> None:
        markdown = (
            "# C# basics\n"
            "Use `vector<int>` when a < b and c > d.\n\n"
            "```cpp\n"
            "std::vector<int> values;\n"
            "if (a < b && c > d) { run(); }\n"
            "```\n"
            "Text <br> hi <span>there</span>\n"
            "## Closing hashes ##\n"
            "done"
        )

        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups(markdown)

        assert tups[1][0] == "C# basics"
        assert "`vector<int>`" in tups[1][1]
        assert "a < b and c > d" in tups[1][1]
        assert "std::vector<int> values;" in tups[1][1]
        assert "if (a < b && c > d) { run(); }" in tups[1][1]
        # Prose HTML is still stripped.
        assert "Text  hi there" in tups[1][1]
        assert tups[2] == ("Closing hashes", "done\n")

    def test_markdown_to_tups_multi_backtick_code_span_closes_on_equal_run(self) -> None:
        markdown = (
            "# Title\n"
            "Use ``a `vector<int>` b`` here.\n"
            "Show ``foo ` <div>bar</div> ` baz`` now <br> done\n"
            "`unclosed <span>prose</span>"
        )

        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups(markdown)

        # Inner single backticks do not close a double-backtick span,
        # so angle-bracket content inside it is preserved verbatim.
        assert "Use ``a `vector<int>` b`` here." in tups[1][1]
        assert "Show ``foo ` <div>bar</div> ` baz`` now  done" in tups[1][1]
        # An unmatched backtick is prose, so its HTML is still stripped.
        assert "`unclosed prose" in tups[1][1]

    @pytest.mark.parametrize("heading", ["## ", "# #", "## ##"])
    def test_markdown_to_tups_empty_atx_heading_cleans_to_empty(self, heading: str) -> None:
        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups(f"{heading}\nbody")

        assert tups[1] == ("", "body\n")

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
