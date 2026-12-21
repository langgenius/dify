"""One bounded budget for a packed or legacy search, including connection setup and cleanup."""

import time
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import ClassVar, Self

from gevent import Timeout


class SearchTimeoutError(RuntimeError):
    """The search must stop without returning a successful empty result."""


@dataclass(frozen=True)
class SearchDeadline:
    """A caller may shorten but never extend the bridge budget. All windows share this cutoff."""

    timeout_error: ClassVar[type[SearchTimeoutError]] = SearchTimeoutError
    expires_at: float

    @classmethod
    def from_epoch_ms(cls, deadline_ms: int | None) -> Self:
        """Accept an optional Unix millisecond cutoff. Reject expired work before opening a client."""
        # Old KFS callers have no header. They still must finish before the 60s bridge/client.
        seconds = 50.0 if deadline_ms is None else min(50.0, deadline_ms / 1000 - time.time())
        deadline = cls(time.monotonic() + seconds)
        deadline.remaining()
        return deadline

    def remaining(self) -> float:
        """Return a positive remaining duration or raise if the shared budget is exhausted."""
        seconds = self.expires_at - time.monotonic()
        if seconds <= 0:
            raise self.timeout_error("KnowledgeFS search deadline exceeded")
        return seconds

    @contextmanager
    def enforce(self) -> Generator[None]:
        """Interrupt cooperative I/O on timeout and reject late results from blocking providers."""
        # Dify's gevent workers can interrupt cooperative I/O, including endpoint discovery.
        # Socket timeouts and SQL execution hints additionally bound TiDB-side work.
        with Timeout(self.remaining(), self.timeout_error("KnowledgeFS search deadline exceeded")):
            yield
            self.remaining()
