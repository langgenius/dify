"""Preserve the full-text timeout classification in existing diagnostic events."""

from typing import ClassVar

from services.knowledge_fs.search_deadline import SearchDeadline, SearchTimeoutError


class TextSearchTimeoutError(SearchTimeoutError):
    """The text search must stop without returning a successful empty result."""


class TextSearchDeadline(SearchDeadline):
    timeout_error: ClassVar[type[SearchTimeoutError]] = TextSearchTimeoutError
