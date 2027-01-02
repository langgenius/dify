import re
from typing import Any

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")
_EXTRA_NEWLINES_RE = re.compile(r"\n{3,}")
_EXTRA_SPACES_RE = re.compile(r"[\t\f\r\x20\u00a0\u1680\u180e\u2000-\u200a\u202f\u205f\u3000]{2,}")
_MARKDOWN_LINK_RE = re.compile(r"\[([^\]]*)\]\((https?://[^)]+)\)")
_MARKDOWN_IMAGE_RE = re.compile(r"!\[.*?\]\((https?://[^)]+)\)")
_EMAIL_LOCAL_CHAR = r"[a-zA-Z0-9_.+-]"
_EMAIL_DOMAIN = r"@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+"
_EMAIL_RE = re.compile(
    rf"{_EMAIL_LOCAL_CHAR}(?<!{_EMAIL_LOCAL_CHAR}.){_EMAIL_LOCAL_CHAR}*{_EMAIL_DOMAIN}(?:{_EMAIL_LOCAL_CHAR}+{_EMAIL_DOMAIN})*+"
)
_URL_RE = re.compile(r"https?://\S+")
_PLACEHOLDER_RE = re.compile(r"__MARKDOWN_PLACEHOLDER_(\d+)__")


class CleanProcessor:
    @classmethod
    def clean(cls, text: str, process_rule: dict[str, Any] | None) -> str:
        # default clean
        # remove invalid symbol
        if "<|" in text:
            text = text.replace("<|", "<")
        if "|>" in text:
            text = text.replace("|>", ">")
        text = _CONTROL_CHARS_RE.sub("", text)
        # Unicode U+FFFE
        if "\ufffe" in text:
            text = text.replace("\ufffe", "")

        rules = (process_rule.get("rules") or {}) if process_rule else {}
        if "pre_processing_rules" in rules:
            pre_processing_rules = rules["pre_processing_rules"]
            for pre_processing_rule in pre_processing_rules:
                if pre_processing_rule["id"] == "remove_extra_spaces" and pre_processing_rule["enabled"] is True:
                    # Remove extra spaces
                    text = _EXTRA_NEWLINES_RE.sub("\n\n", text)
                    text = _EXTRA_SPACES_RE.sub(" ", text)
                elif pre_processing_rule["id"] == "remove_urls_emails" and pre_processing_rule["enabled"] is True:
                    # Remove URL but keep Markdown image URLs and link URLs
                    # Replace the ENTIRE markdown link/image with a single placeholder to protect
                    # the link text (which might also be a URL) from being removed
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

                    if "http" in text:
                        # Protect markdown links first
                        text = _MARKDOWN_LINK_RE.sub(replace_markdown_with_placeholder, text)
                        # Then protect markdown images
                        text = _MARKDOWN_IMAGE_RE.sub(replace_image_with_placeholder, text)

                    # Remove email (after protection so Markdown link/image URLs are left intact)
                    # Same output as removing r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", in linear time.
                    # The lookbehind lets a full match attempt start only at the first character of a local-part
                    # run, so each position gets bounded work instead of a re-scan of the rest of the run. The
                    # trailing repeat removes an email that starts where a removed one ends ("_d@e.f" after
                    # "a@b.c"), which the unanchored pattern removed as a separate match; it is possessive so it
                    # keeps no backtracking state per email.
                    if "@" in text:
                        text = _EMAIL_RE.sub("", text)

                    # Now remove all remaining URLs
                    if "http" in text:
                        text = _URL_RE.sub("", text)

                    # Restore the Markdown links and images in a single pass
                    if placeholders:

                        def restore_placeholder(match: re.Match[str], placeholders=placeholders) -> str:
                            idx = int(match.group(1))
                            if idx >= len(placeholders):
                                return match.group(0)
                            link_type, text_or_alt, url = placeholders[idx]
                            if link_type == "link":
                                return f"[{text_or_alt}]({url})"
                            return f"![{text_or_alt}]({url})"

                        text = _PLACEHOLDER_RE.sub(restore_placeholder, text)
        return text

    def filter_string(self, text):
        return text
