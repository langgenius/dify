import re
from typing import Any

_CJK_LETTER_RANGES = r"\u1100-\u11ff\u3041-\u3096\u30a1-\u30fa\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7a3"
_CJK_SENTENCE_PUNCTUATION = "，。！？；、"
_CJK_PROSE_PREFIX = rf"[{_CJK_LETTER_RANGES}{_CJK_SENTENCE_PUNCTUATION}：]"
# A slash, query or fragment marker after the punctuation can indicate that the URL continues.
_CJK_PROSE_SUFFIX = rf"(?:[{_CJK_LETTER_RANGES}](?![^\s{_CJK_SENTENCE_PUNCTUATION}/?#]*+[/?#])|https?://)"
_ASCII_URL_AUTHORITY = r"[A-Za-z0-9-]++(?:\.[A-Za-z0-9-]++)++(?::[0-9]++)?"
_BARE_URL_PATTERN = re.compile(
    # Keep a shared literal prefix so the regex engine can skip URL-free text.
    r"http(?:"
    # A path can contain CJK punctuation. Require neighboring CJK prose before
    # treating it as a separator after an otherwise ASCII path.
    rf"(?:(?<={_CJK_PROSE_PREFIX}http)|(?<={_CJK_PROSE_PREFIX} http))"
    rf"s?://{_ASCII_URL_AUTHORITY}/[A-Za-z0-9._~!$&'()*+,;=:@%/-]*+"
    rf"(?=[{_CJK_SENTENCE_PUNCTUATION}]{_CJK_PROSE_SUFFIX})"
    # U+3002 can separate labels in an IDN host. Keep it in the fallback along
    # with URLs that lack evidence of an adjacent prose boundary.
    rf"|s?://(?:{_ASCII_URL_AUTHORITY}(?=[，！？；、]{_CJK_PROSE_SUFFIX})|\S+))"
)


class CleanProcessor:
    @classmethod
    def clean(cls, text: str, process_rule: dict[str, Any] | None) -> str:
        """Return cleaned document text without modifying the supplied rule.

        When enabled by the supplied preprocessing rules, URL/email removal
        preserves recognized Markdown and leaves inferred CJK prose boundaries in the text.
        """
        # default clean
        # remove invalid symbol
        text = re.sub(r"<\|", "<", text)
        text = re.sub(r"\|>", ">", text)
        text = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]", "", text)
        # Unicode  U+FFFE
        text = re.sub("\ufffe", "", text)

        rules = (process_rule.get("rules") or {}) if process_rule else {}
        if "pre_processing_rules" in rules:
            pre_processing_rules = rules["pre_processing_rules"]
            for pre_processing_rule in pre_processing_rules:
                if pre_processing_rule["id"] == "remove_extra_spaces" and pre_processing_rule["enabled"] is True:
                    # Remove extra spaces
                    pattern = r"\n{3,}"
                    text = re.sub(pattern, "\n\n", text)
                    pattern = r"[\t\f\r\x20\u00a0\u1680\u180e\u2000-\u200a\u202f\u205f\u3000]{2,}"
                    text = re.sub(pattern, " ", text)
                elif pre_processing_rule["id"] == "remove_urls_emails" and pre_processing_rule["enabled"] is True:
                    # Remove URL but keep Markdown image URLs and link URLs
                    # Replace the ENTIRE markdown link/image with a single placeholder to protect
                    # the link text (which might also be a URL) from being removed
                    markdown_link_pattern = r"\[([^\]]*)\]\((https?://[^)]+)\)"
                    markdown_image_pattern = r"!\[.*?\]\((https?://[^)]+)\)"
                    placeholders: list[tuple[str, str, str]] = []  # (type, text, url)

                    def replace_markdown_with_placeholder(match, placeholders=placeholders):
                        link_type = "link"
                        link_text = match.group(1)
                        url = match.group(2)
                        placeholder = f"__MARKDOWN_PLACEHOLDER_{len(placeholders)}__"
                        placeholders.append((link_type, link_text, url))
                        return placeholder

                    def replace_image_with_placeholder(match, placeholders=placeholders):
                        link_type = "image"
                        url = match.group(1)
                        placeholder = f"__MARKDOWN_PLACEHOLDER_{len(placeholders)}__"
                        placeholders.append((link_type, "image", url))
                        return placeholder

                    # Protect markdown links first
                    text = re.sub(markdown_link_pattern, replace_markdown_with_placeholder, text)
                    # Then protect markdown images
                    text = re.sub(markdown_image_pattern, replace_image_with_placeholder, text)

                    # Remove email (after protection so Markdown link/image URLs are left intact)
                    # Same output as removing r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", in linear time.
                    # The lookbehind lets a full match attempt start only at the first character of a local-part
                    # run, so each position gets bounded work instead of a re-scan of the rest of the run. The
                    # trailing repeat removes an email that starts where a removed one ends ("_d@e.f" after
                    # "a@b.c"), which the unanchored pattern removed as a separate match; it is possessive so it
                    # keeps no backtracking state per email.
                    local_char = r"[a-zA-Z0-9_.+-]"
                    domain = r"@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+"
                    pattern = rf"{local_char}(?<!{local_char}.){local_char}*{domain}(?:{local_char}+{domain})*+"
                    text = re.sub(pattern, "", text)

                    text = _BARE_URL_PATTERN.sub("", text)

                    # Restore the Markdown links and images
                    for i, (link_type, text_or_alt, url) in enumerate(placeholders):
                        placeholder = f"__MARKDOWN_PLACEHOLDER_{i}__"
                        if link_type == "link":
                            text = text.replace(placeholder, f"[{text_or_alt}]({url})")
                        else:  # image
                            text = text.replace(placeholder, f"![{text_or_alt}]({url})")
        return text

    def filter_string(self, text):
        return text
