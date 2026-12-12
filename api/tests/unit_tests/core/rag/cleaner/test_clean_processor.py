import time

import pytest

from core.rag.cleaner.clean_processor import CleanProcessor


class TestCleanProcessor:
    """Test cases for CleanProcessor.clean method."""

    def test_clean_default_removal_of_invalid_symbols(self) -> None:
        """Test default cleaning removes invalid symbols."""
        # Test <| replacement
        assert CleanProcessor.clean("text<|with<|invalid", None) == "text<with<invalid"

        # Test |> replacement
        assert CleanProcessor.clean("text|>with|>invalid", None) == "text>with>invalid"

        # Test removal of control characters
        text_with_control = "normal\x00text\x1fwith\x07control\x7fchars"
        expected = "normaltextwithcontrolchars"
        assert CleanProcessor.clean(text_with_control, None) == expected

        # Test U+FFFE removal
        text_with_ufffe = "normal\ufffepadding"
        expected = "normalpadding"
        assert CleanProcessor.clean(text_with_ufffe, None) == expected

    def test_clean_preserves_valid_extended_characters(self) -> None:
        """Default cleaning must not strip valid printable characters.

        The invalid-symbol filter used to include the UTF-8 bytes of U+FFFE
        (0xEF 0xBF 0xBE) inside a character class. On a decoded string those
        bytes are the code points U+00EF, U+00BF and U+00BE, i.e. the valid
        characters 'ï', '¿' and '¾', so words like "naïve" and Spanish
        questions like "¿Cómo?" were being silently corrupted on ingest.
        """
        assert CleanProcessor.clean("naïve", None) == "naïve"
        assert CleanProcessor.clean("¿Cómo estás?", None) == "¿Cómo estás?"
        assert CleanProcessor.clean("¾ cup sugar", None) == "¾ cup sugar"
        assert CleanProcessor.clean("ï¿¾", None) == "ï¿¾"

        # The U+FFFE noncharacter is still stripped by its dedicated substitution.
        assert CleanProcessor.clean("keep\ufffedrop", None) == "keepdrop"

    def test_clean_with_none_process_rule(self) -> None:
        """Test cleaning with None process_rule - only default cleaning applied."""
        text = "Hello<|World\x00"
        expected = "Hello<World"
        assert CleanProcessor.clean(text, None) == expected

    def test_clean_with_empty_process_rule(self) -> None:
        """Test cleaning with empty process_rule dict - only default cleaning applied."""
        text = "Hello<|World\x00"
        expected = "Hello<World"
        assert CleanProcessor.clean(text, {}) == expected

    def test_clean_with_empty_rules(self) -> None:
        """Test cleaning with empty rules - only default cleaning applied."""
        text = "Hello<|World\x00"
        expected = "Hello<World"
        assert CleanProcessor.clean(text, {"rules": {}}) == expected

    def test_clean_with_none_rules(self) -> None:
        """Test cleaning with None rules - only default cleaning applied."""
        text = "Hello<|World\x00"
        expected = "Hello<World"
        assert CleanProcessor.clean(text, {"rules": None}) == expected

    def test_clean_with_missing_rules_key(self) -> None:
        """Test cleaning with process_rule missing 'rules' key - only default cleaning applied."""
        text = "Hello<|World\x00"
        expected = "Hello<World"
        assert CleanProcessor.clean(text, {"mode": "automatic"}) == expected

    def test_clean_remove_extra_spaces_enabled(self) -> None:
        """Test remove_extra_spaces rule when enabled."""
        process_rule = {"rules": {"pre_processing_rules": [{"id": "remove_extra_spaces", "enabled": True}]}}

        # Test multiple newlines reduced to two
        text = "Line1\n\n\n\n\nLine2"
        expected = "Line1\n\nLine2"
        assert CleanProcessor.clean(text, process_rule) == expected

        # Test various whitespace characters reduced to single space
        text = "word1\u2000\u2001\t\t  \u3000word2"
        expected = "word1 word2"
        assert CleanProcessor.clean(text, process_rule) == expected

        # Test combination of newlines and spaces
        text = "Line1\n\n\n\n  \t  Line2"
        expected = "Line1\n\n Line2"
        assert CleanProcessor.clean(text, process_rule) == expected

    def test_clean_remove_extra_spaces_disabled(self) -> None:
        """Test remove_extra_spaces rule when disabled."""
        process_rule = {"rules": {"pre_processing_rules": [{"id": "remove_extra_spaces", "enabled": False}]}}

        text = "Line1\n\n\n\n\nLine2  with  spaces"
        # Should only apply default cleaning (no invalid symbols here)
        assert CleanProcessor.clean(text, process_rule) == text

    def test_clean_remove_urls_emails_enabled(self) -> None:
        """Test remove_urls_emails rule when enabled."""
        process_rule = {"rules": {"pre_processing_rules": [{"id": "remove_urls_emails", "enabled": True}]}}

        # Test email removal
        text = "Contact us at test@example.com for more info"
        expected = "Contact us at  for more info"
        assert CleanProcessor.clean(text, process_rule) == expected

        # Test URL removal
        text = "Visit https://example.com or http://test.org"
        expected = "Visit  or "
        assert CleanProcessor.clean(text, process_rule) == expected

        # Test both email and URL
        text = "Email me@test.com and visit https://site.com"
        expected = "Email  and visit "
        assert CleanProcessor.clean(text, process_rule) == expected

    def test_clean_preserve_markdown_links_and_images(self) -> None:
        """Test that markdown links and images are preserved when removing URLs."""
        process_rule = {"rules": {"pre_processing_rules": [{"id": "remove_urls_emails", "enabled": True}]}}

        # Test markdown link preservation
        text = "Check [Google](https://google.com) for info"
        expected = "Check [Google](https://google.com) for info"
        assert CleanProcessor.clean(text, process_rule) == expected

        # Test markdown image preservation
        text = "Image: ![alt](https://example.com/image.png)"
        expected = "Image: ![alt](https://example.com/image.png)"
        assert CleanProcessor.clean(text, process_rule) == expected

        # Test both link and image preservation
        text = "[Link](https://link.com) and ![Image](https://image.com/img.jpg)"
        expected = "[Link](https://link.com) and ![Image](https://image.com/img.jpg)"
        assert CleanProcessor.clean(text, process_rule) == expected

        # Test that non-markdown URLs are still removed
        text = "Check [Link](https://keep.com) but remove https://remove.com"
        expected = "Check [Link](https://keep.com) but remove "
        assert CleanProcessor.clean(text, process_rule) == expected

        # Test email removal alongside markdown preservation
        text = "Email: test@test.com, link: [Click](https://site.com)"
        expected = "Email: , link: [Click](https://site.com)"
        assert CleanProcessor.clean(text, process_rule) == expected

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("官网地址https://dify.ai，欢迎访问。", "官网地址，欢迎访问。"),
            ("詳しくはhttps://example.com/。次のページへ", "詳しくは。次のページへ"),
            ("詳しくは https://example.com/path。次のページへ", "詳しくは 。次のページへ"),
            ("https://example.com，欢迎访问。", "，欢迎访问。"),
            ("자세한 내용은https://example.com，감사합니다.", "자세한 내용은，감사합니다."),
            ("文档https://example.com:8080/a%20b，欢迎访问。", "文档，欢迎访问。"),
            ("参考https://one.example，https://two.example/path。下文", "参考，。下文"),
            (
                "前往https://example.com，参见[文档](https://例え.テスト/資料)和![图](https://example.com/図.png)",
                "前往，参见[文档](https://例え.テスト/資料)和![图](https://example.com/図.png)",
            ),
        ],
    )
    def test_clean_remove_urls_emails_preserves_cjk_prose(self, text: str, expected: str) -> None:
        """A CJK sentence boundary can end a plain URL without whitespace."""
        process_rule = {"rules": {"pre_processing_rules": [{"id": "remove_urls_emails", "enabled": True}]}}

        assert CleanProcessor.clean(text, process_rule) == expected

    @pytest.mark.parametrize(
        "url",
        [
            "https://例え.テスト/path",
            "https://例え。テスト/path",
            "https://example.com。テスト/path",
            "https://example.com/中文/path?ticket=123#anchor",
            "https://example.com/佐々木（小説）/赤、青/a〜b",
            "https://example.com/wiki/「作品」",
            "https://example.com/products，資料",
            "https://example.com/。次のページへ",
            "https://example.com/?text=你好，世界",
            "https://example.com/#你好，世界",
        ],
    )
    def test_clean_remove_urls_emails_removes_unicode_urls(self, url: str) -> None:
        """Unicode hostnames, paths, queries and fragments can be part of a bare URL."""
        process_rule = {"rules": {"pre_processing_rules": [{"id": "remove_urls_emails", "enabled": True}]}}

        assert CleanProcessor.clean(url, process_rule) == ""

    def test_clean_remove_urls_emails_keeps_url_continuation_with_cjk_punctuation(self) -> None:
        """URL syntax following CJK punctuation can indicate that the path continues."""
        process_rule = {"rules": {"pre_processing_rules": [{"id": "remove_urls_emails", "enabled": True}]}}

        assert CleanProcessor.clean("说明https://example.com/products，資料/path", process_rule) == "说明"
        assert CleanProcessor.clean("说明https://example.com/products，資料?ticket=123#anchor", process_rule) == "说明"

    def test_clean_remove_urls_emails_keeps_email_like_text_in_markdown_urls(self) -> None:
        """Email-like text inside protected Markdown link/image URLs must not be stripped."""
        process_rule = {"rules": {"pre_processing_rules": [{"id": "remove_urls_emails", "enabled": True}]}}

        text = "[cal](https://x.io/a?u=bob@corp.com&z=1) and ![img](https://x.io/i.png?u=bob@corp.com)"
        assert CleanProcessor.clean(text, process_rule) == text

        # Emails in plain prose are still removed
        assert CleanProcessor.clean("mail bob@corp.com [cal](https://x.io/?u=bob@corp.com)", process_rule) == (
            "mail  [cal](https://x.io/?u=bob@corp.com)"
        )

    def test_clean_remove_urls_emails_disabled(self) -> None:
        """Test remove_urls_emails rule when disabled."""
        process_rule = {"rules": {"pre_processing_rules": [{"id": "remove_urls_emails", "enabled": False}]}}

        text = "Email test@example.com visit https://example.com"
        # Should only apply default cleaning
        assert CleanProcessor.clean(text, process_rule) == text

    def test_clean_both_rules_enabled(self) -> None:
        """Test both pre-processing rules enabled together."""
        process_rule = {
            "rules": {
                "pre_processing_rules": [
                    {"id": "remove_extra_spaces", "enabled": True},
                    {"id": "remove_urls_emails", "enabled": True},
                ]
            }
        }

        text = "Hello\n\n\n\n  World  test@example.com  \n\n\nhttps://example.com"
        expected = "Hello\n\n World  \n\n"
        assert CleanProcessor.clean(text, process_rule) == expected

    def test_clean_with_markdown_link_and_extra_spaces(self) -> None:
        """Test markdown link preservation with extra spaces removal."""
        process_rule = {
            "rules": {
                "pre_processing_rules": [
                    {"id": "remove_extra_spaces", "enabled": True},
                    {"id": "remove_urls_emails", "enabled": True},
                ]
            }
        }

        text = "[Link](https://example.com)\n\n\n\n  Text  https://remove.com"
        expected = "[Link](https://example.com)\n\n Text "
        assert CleanProcessor.clean(text, process_rule) == expected

    def test_clean_unknown_rule_id_ignored(self) -> None:
        """Test that unknown rule IDs are silently ignored."""
        process_rule = {"rules": {"pre_processing_rules": [{"id": "unknown_rule", "enabled": True}]}}

        text = "Hello<|World\x00"
        expected = "Hello<World"
        # Only default cleaning should be applied
        assert CleanProcessor.clean(text, process_rule) == expected

    def test_clean_empty_text(self) -> None:
        """Test cleaning empty text."""
        assert CleanProcessor.clean("", None) == ""
        assert CleanProcessor.clean("", {}) == ""
        assert CleanProcessor.clean("", {"rules": {}}) == ""

    def test_clean_text_with_only_invalid_symbols(self) -> None:
        """Test text containing only invalid symbols."""
        text = "<|<|\x00\x01\x02\ufffe|>|>"
        # <| becomes <, |> becomes >, control chars and U+FFFE are removed
        assert CleanProcessor.clean(text, None) == "<<>>"

    def test_clean_multiple_markdown_links_preserved(self) -> None:
        """Test multiple markdown links are all preserved."""
        process_rule = {"rules": {"pre_processing_rules": [{"id": "remove_urls_emails", "enabled": True}]}}

        text = "[One](https://one.com) [Two](http://two.org) [Three](https://three.net)"
        expected = "[One](https://one.com) [Two](http://two.org) [Three](https://three.net)"
        assert CleanProcessor.clean(text, process_rule) == expected

    def test_clean_markdown_link_text_as_url(self) -> None:
        """Test markdown link where the link text itself is a URL."""
        process_rule = {"rules": {"pre_processing_rules": [{"id": "remove_urls_emails", "enabled": True}]}}

        # Link text that looks like URL should be preserved
        text = "[https://text-url.com](https://actual-url.com)"
        expected = "[https://text-url.com](https://actual-url.com)"
        assert CleanProcessor.clean(text, process_rule) == expected

        # Text URL without markdown should be removed
        text = "https://text-url.com https://actual-url.com"
        expected = " "
        assert CleanProcessor.clean(text, process_rule) == expected

    def test_clean_complex_markdown_link_content(self) -> None:
        """Test markdown links with complex content - known limitation with brackets in link text."""
        process_rule = {"rules": {"pre_processing_rules": [{"id": "remove_urls_emails", "enabled": True}]}}

        # Note: The regex pattern [^\]]* cannot handle ] within link text
        # This is a known limitation - the pattern stops at the first ]
        text = "[Text with [brackets] and (parens)](https://example.com)"
        # Actual behavior: only matches up to first ], URL gets removed
        expected = "[Text with [brackets] and (parens)]("
        assert CleanProcessor.clean(text, process_rule) == expected

        # Test that properly formatted markdown links work
        text = "[Text with (parens) and symbols](https://example.com)"
        expected = "[Text with (parens) and symbols](https://example.com)"
        assert CleanProcessor.clean(text, process_rule) == expected

    def test_clean_remove_urls_emails_preserves_markdown_image_links(self) -> None:
        """Remove plain URLs and emails while preserving markdown image links."""
        process_rule = {"rules": {"pre_processing_rules": [{"id": "remove_urls_emails", "enabled": True}]}}
        text = "Email test@example.com and remove https://remove.com but keep ![diagram](https://example.com/image.png)"
        result = CleanProcessor.clean(text, process_rule)

        assert result == "Email  and remove  but keep ![diagram](https://example.com/image.png)"

    @pytest.mark.parametrize(
        "content",
        [
            "0123456789abcdef" * 12_500,
            "eyJhbGciOiJIUzI1NiJ9_-" * 9_091,
            "." * 200_000,
            "-" * 200_000,
            "a" * 200_000 + "@",
            "a" * 200_000 + "@localhost",
        ],
        ids=["hex", "base64url", "dots", "dashes", "run-then-at", "run-then-at-host"],
    )
    def test_clean_remove_urls_emails_handles_long_runs_in_linear_time(self, content: str) -> None:
        """A long run of local-part characters without an email must not be re-scanned from every position.

        With the previous unanchored email pattern, each of these 200k-character inputs took far over the 1 s bound.
        """
        process_rule = {"rules": {"pre_processing_rules": [{"id": "remove_urls_emails", "enabled": True}]}}
        assert len(content) >= 200_000

        # Use thread CPU time to exclude scheduling delays.
        started_at = time.thread_time()
        result = CleanProcessor.clean(content, process_rule)
        elapsed = time.thread_time() - started_at

        assert result == content
        assert elapsed < 1.0

    def test_clean_remove_urls_emails_removes_emails_after_removed_emails(self) -> None:
        """Emails are removed in prose, in lists, and when one directly follows a removed email."""
        process_rule = {"rules": {"pre_processing_rules": [{"id": "remove_urls_emails", "enabled": True}]}}

        # "_d@e.f" starts where "a@b.c" ends; the previous pattern removed it as a separate match.
        assert CleanProcessor.clean("a@b.c_d@e.f", process_rule) == ""
        assert CleanProcessor.clean("a@b.c+d@e.f", process_rule) == ""
        assert CleanProcessor.clean("see a@b.c_d@e.f+g@h.io now", process_rule) == "see  now"
        text = "Write to alice@example.com, bob.smith+tag@mail.example.org; or _carol@x.io."
        assert CleanProcessor.clean(text, process_rule) == "Write to , ; or "
        assert CleanProcessor.clean("é_a@b.c", process_rule) == "é"

    def test_clean_remove_urls_emails_keeps_text_that_is_not_an_email(self) -> None:
        """Incomplete email candidates, suffixes left after a greedy match, and protected Markdown URLs are kept."""
        process_rule = {"rules": {"pre_processing_rules": [{"id": "remove_urls_emails", "enabled": True}]}}

        for text in ["a@b", "@x.com", "x@.com", "a@b.", "a@b-c", "user@localhost", "中@x.com"]:
            assert CleanProcessor.clean(text, process_rule) == text
        assert CleanProcessor.clean("x.y@z.co_note", process_rule) == "_note"
        assert CleanProcessor.clean("a@b.c-d@e.f", process_rule) == "@e.f"
        assert CleanProcessor.clean("foo@bar.baz@qux.io", process_rule) == "@qux.io"
        text = "[profile](https://x.io/@alice.dev) and ![pic](https://x.io/u@b.c.png)"
        assert CleanProcessor.clean(text, process_rule) == text

    def test_filter_string_returns_input_text(self) -> None:
        """Test filter_string passthrough behavior."""
        processor = CleanProcessor()
        assert processor.filter_string("raw text") == "raw text"
