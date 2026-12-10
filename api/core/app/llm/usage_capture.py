"""Per-invocation observation of raw plugin usage, before runtime normalization."""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from graphon.model_runtime.entities.llm_entities import LLMResultChunk, LLMUsage


@dataclass
class RawLLMUsageTracker:
    """Latest cumulative usage from one invocation, not a sum of chunks.

    None means no raw chunk has carried usage; an explicit zero usage is present.
    Only the owning invocation updates this tracker.
    """

    latest_usage: LLMUsage | None = None

    @property
    def usage_present(self) -> bool:
        return self.latest_usage is not None

    def observe_chunk(self, chunk: LLMResultChunk) -> None:
        """Replace the snapshot only for non-None raw usage, before downstream mutation."""
        usage = chunk.delta.usage
        if usage is not None:
            self.latest_usage = usage.model_copy(deep=True)


_active_tracker: ContextVar[RawLLMUsageTracker | None] = ContextVar("raw_llm_usage_tracker", default=None)


@contextmanager
def capture_raw_llm_usage(tracker: RawLLMUsageTracker) -> Generator[None]:
    """Bind a tracker to exactly one invocation and restore the previous scope on exit.

    Use around synchronous invocation, or around each advancement of a lazy
    stream. Do not keep this scope open across a downstream yield.
    """
    token = _active_tracker.set(tracker)
    try:
        yield
    finally:
        _active_tracker.reset(token)


def get_raw_llm_usage_tracker() -> RawLLMUsageTracker | None:
    """Return the current invocation's tracker, or None for legacy calls."""
    return _active_tracker.get()


def observe_raw_chunks(inner: Generator[LLMResultChunk], tracker: RawLLMUsageTracker) -> Generator[LLMResultChunk]:
    """Observe and deliver raw chunks one at a time, closing the source on exit."""
    try:
        for chunk in inner:
            tracker.observe_chunk(chunk)
            yield chunk
    finally:
        inner.close()


def stream_with_usage_capture(
    invoke: Callable[[], Generator[LLMResultChunk]],
    tracker: RawLLMUsageTracker,
    on_finish: Callable[[RawLLMUsageTracker], None],
) -> Generator[LLMResultChunk]:
    """Advance a runtime-backed stream lazily and finalize once after closing it.

    The runtime's raw-chunk hook supplies usage; downstream synthetic chunks
    are deliberately not observed. Invoke is called on first advancement, so
    reservation should also be lazy. A consumer stopping early must close the
    started generator (e.g. contextlib.closing around a for-loop).
    on_finish receives the tracker even on invocation/iteration/close failure.
    """
    inner = None
    try:
        with capture_raw_llm_usage(tracker):
            inner = invoke()
        completed = False
        while not completed:
            with capture_raw_llm_usage(tracker):
                chunk = next(inner, None)
            if chunk is None:
                completed = True
            else:
                yield chunk
    finally:
        try:
            if inner is not None:
                with capture_raw_llm_usage(tracker):
                    inner.close()
        finally:
            on_finish(tracker)
