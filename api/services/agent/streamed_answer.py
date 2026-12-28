"""Reconcile process text with the final answer of one Agent App turn."""

import re

# The parent can echo a child's short-lived transfer link in Markdown or plain text.
# Only the separately authorized file card is an end-user download.
_CALL_URL = r"""(?:https?://[^\s/?#"'<>()]+)?/files/agent-call/(?:download|upload)\?[^\s"'<>)]*"""
_MARKDOWN = re.compile(rf"!?\[([^\[\]\n]*)\]\(\s*<?{_CALL_URL}>?\s*\)", re.IGNORECASE)
_BARE = re.compile(_CALL_URL, re.IGNORECASE)
_CANDIDATE = re.compile(r"\[|/|https?:|h(?:t(?:t(?:p(?:s)?)?)?)?$", re.IGNORECASE)


def without_transfer_links(text: str) -> str:
    """Keep the label of a file link, never its runtime transport credential."""
    return _BARE.sub("", _MARKDOWN.sub(r"\1", text))


class FileReplyText:
    """Withhold only potentially linked tails of a file reply until the full URL is known."""

    def __init__(self) -> None:
        self._pending: list[str] = []

    def push(self, delta: str) -> str:
        """Return the prefix that can be safely sent even if the next delta continues a URL."""
        if self._pending:
            self._pending.append(delta)
            return ""
        match = _CANDIDATE.search(delta)
        if match is None:
            return delta
        self._pending.append(delta[match.start() :])
        return delta[: match.start()]

    def finish(self) -> str:
        """Render the complete held suffix once, using the terminal answer's rules."""
        text = "".join(self._pending)
        self._pending.clear()
        return without_transfer_links(text)


def remaining_answer(streamed: str, answer: str) -> str:
    """Return the unseen tail, preserving unrelated text and repetitions within an answer.

    A final answer may extend streamed text or already be the suffix of an
    intermediate explanation. Matching individual tokens would eat valid text
    at coincidental word boundaries.
    """
    if answer.startswith(streamed):
        return answer[len(streamed) :]
    if streamed.endswith(answer):
        return ""
    return answer
