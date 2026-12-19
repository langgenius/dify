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

    @pytest.mark.parametrize(
        "autolink",
        ["<https://example.com/help>", "<mailto:help@example.com>", "<help@example.com>"],
    )
    def test_markdown_to_tups_keeps_autolinks(self, autolink: str) -> None:
        markdown = f"Support: {autolink}"

        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups(markdown)

        assert tups == [(None, markdown + "\n")]

    @pytest.mark.parametrize(
        "span",
        ["`deploy <region>`", "``deploy `literal` <region>``", "`deploy\n<region>`"],
    )
    def test_markdown_to_tups_keeps_angle_brackets_in_inline_code(self, span: str) -> None:
        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups(f"Run {span}<br>next")

        assert tups == [(None, f"Run {span}next\n")]

    @pytest.mark.parametrize(
        ("opening", "body", "closing"),
        [
            ("```html", "<button>Retry</button>", "```"),
            ("~~~html", "`\n<button>Retry</button>", "~~~"),
            ("  ````html", "```\n<button>Retry</button>", "  ````` \t"),
        ],
    )
    def test_markdown_to_tups_keeps_angle_brackets_in_fenced_code(self, opening: str, body: str, closing: str) -> None:
        block = f"{opening}\n{body}\n{closing}\n"
        markdown = f"<div>Before</div>\n{block}a<br>b"

        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups(markdown)

        assert tups == [(None, f"Before\n{block}ab\n")]

    @pytest.mark.parametrize(
        ("markdown", "expected"),
        [
            ('<div align="center">Logo</div>', "Logo"),
            ("a<br>b", "ab"),
            ("a < b and c > d", "a  d"),
            (r"Support: \<https://example.com/help>", "Support: \\"),
            ("Run ``deploy <region>`.", "Run ``deploy `."),
        ],
    )
    def test_markdown_to_tups_keeps_prose_angle_bracket_cleanup(self, markdown: str, expected: str) -> None:
        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups(markdown)

        assert tups == [(None, expected + "\n")]

    @pytest.mark.parametrize(
        ("line", "cleaned_line"),
        [
            ("    <?php echo $a->b;\n", "    b;\n"),
            ("<!-- todo <b>x</b>\n", "x\n"),
        ],
        ids=["processing-instruction", "comment"],
    )
    @pytest.mark.timeout(2)
    def test_markdown_to_tups_bounds_unclosed_html_scan(self, line: str, cleaned_line: str) -> None:
        line_count = 20_000

        tups = MarkdownExtractor(file_path="dummy_path").markdown_to_tups(line * line_count)

        assert tups == [(None, cleaned_line * line_count + "\n")]

    def test_extract_keeps_markdown_code_and_autolinks_from_file(self, tmp_path: Path) -> None:
        markdown = "Support: <https://example.com/help>\nRun `kubectl logs <pod-name>`."
        markdown_file = tmp_path / "runbook.md"
        markdown_file.write_text(markdown, encoding="utf-8")

        documents = MarkdownExtractor(file_path=str(markdown_file), encoding="utf-8").extract()

        assert [document.page_content for document in documents] == [markdown]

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
            lambda _: [SimpleNamespace(encoding="bad-encoding"), SimpleNamespace(encoding="utf-8")],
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
