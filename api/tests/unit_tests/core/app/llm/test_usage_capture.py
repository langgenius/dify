import json
from collections.abc import Generator
from contextlib import closing

import pytest

from core.app.llm.usage_capture import (
    RawLLMUsageTracker,
    capture_raw_llm_usage,
    get_raw_llm_usage_tracker,
    observe_raw_chunks,
    stream_with_usage_capture,
)
from graphon.model_runtime.entities.llm_entities import LLMResultChunk, LLMResultChunkDelta, LLMUsage
from graphon.model_runtime.entities.message_entities import AssistantPromptMessage


def _chunk(usage: LLMUsage | None) -> LLMResultChunk:
    return LLMResultChunk(
        model="gpt-4o-mini",
        prompt_messages=[],
        delta=LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content="test"), usage=usage),
    )


def test_raw_observer_accepts_an_iterator_without_close() -> None:
    tracker = RawLLMUsageTracker()
    chunks = [_chunk(None), _chunk(LLMUsage.empty_usage())]
    assert list(observe_raw_chunks(iter(chunks), tracker)) == chunks
    assert tracker.usage_present


def test_malformed_none_chunk_is_an_error_not_end_of_stream() -> None:
    tracker = RawLLMUsageTracker()
    finalized: list[RawLLMUsageTracker] = []

    def malformed() -> Generator[LLMResultChunk]:
        # Dynamic input from a malformed upstream iterator can violate its annotation.
        yield json.loads("null")

    stream = stream_with_usage_capture(malformed, tracker, finalized.append)
    with pytest.raises(TypeError, match="non-chunk value"):
        next(stream)
    assert finalized == [tracker]


def test_usage_distinguishes_absence_explicit_zero_and_latest_cumulative_snapshot() -> None:
    tracker = RawLLMUsageTracker()
    tracker.observe_chunk(_chunk(None))
    assert not tracker.usage_present
    assert tracker.latest_usage is None
    tracker.observe_chunk(_chunk(LLMUsage.empty_usage()))
    assert tracker.usage_present
    assert tracker.latest_usage == LLMUsage.empty_usage()
    tracker.observe_chunk(_chunk(LLMUsage.from_metadata({"prompt_tokens": 100, "completion_tokens": 20})))
    latest = LLMUsage.from_metadata({"prompt_tokens": 100, "completion_tokens": 50})
    tracker.observe_chunk(_chunk(latest))
    tracker.observe_chunk(_chunk(None))
    assert tracker.latest_usage == latest
    assert tracker.latest_usage.total_tokens == 150
    latest.completion_tokens = 1000
    assert tracker.latest_usage.completion_tokens == 50


@pytest.mark.parametrize("termination", ["normal", "timeout", "error", "close", "break", "first_error"])
def test_stream_delivers_incrementally_closes_and_finalizes_once(termination: str) -> None:
    tracker = RawLLMUsageTracker()
    events: list[str] = []
    finalized: list[RawLLMUsageTracker] = []
    first = _chunk(LLMUsage.from_metadata({"prompt_tokens": 25, "completion_tokens": 10}))
    last = _chunk(LLMUsage.from_metadata({"prompt_tokens": 25, "completion_tokens": 20}))

    def raw() -> Generator[LLMResultChunk]:
        try:
            assert get_raw_llm_usage_tracker() is tracker
            events.append("first")
            if termination == "first_error":
                raise ValueError("before first chunk")
            yield first
            events.append("second")
            if termination == "timeout":
                raise TimeoutError("timed out")
            if termination == "error":
                raise ValueError("provider error")
            yield last
        finally:
            events.append("closed")

    def invoke() -> Generator[LLMResultChunk]:
        assert get_raw_llm_usage_tracker() is tracker
        return observe_raw_chunks(raw(), tracker)

    def finish(observed: RawLLMUsageTracker) -> None:
        assert events[-1] == "closed"
        assert get_raw_llm_usage_tracker() is None
        finalized.append(observed)

    stream = stream_with_usage_capture(invoke, tracker, finish)
    assert events == []
    if termination == "first_error":
        with pytest.raises(ValueError, match="before first chunk"):
            next(stream)
        assert not tracker.usage_present
    else:
        assert next(stream) is first
        assert events == ["first"]
        assert get_raw_llm_usage_tracker() is None
        assert tracker.latest_usage == first.delta.usage
        if termination == "close":
            stream.close()
        elif termination == "break":
            with closing(stream):
                # Stop consuming after a delivered chunk without exhausting it.
                assert next(stream) is last
        elif termination == "timeout":
            with pytest.raises(TimeoutError):
                next(stream)
        elif termination == "error":
            with pytest.raises(ValueError, match="provider error"):
                next(stream)
        else:
            assert list(stream) == [last]
        expected = last.delta.usage if termination in {"normal", "break"} else first.delta.usage
        assert tracker.latest_usage == expected
    assert events[-1] == "closed"
    assert finalized == [tracker]
    stream.close()
    assert finalized == [tracker]


def test_factory_failure_finalizes_without_usage() -> None:
    tracker = RawLLMUsageTracker()
    finalized: list[RawLLMUsageTracker] = []

    def invoke() -> Generator[LLMResultChunk]:
        raise TimeoutError("dispatch failed")

    stream = stream_with_usage_capture(invoke, tracker, finalized.append)
    with pytest.raises(TimeoutError):
        next(stream)
    assert finalized == [tracker]
    assert not tracker.usage_present


def test_close_failure_still_finalizes_once() -> None:
    tracker = RawLLMUsageTracker()
    finalized: list[RawLLMUsageTracker] = []

    def raw() -> Generator[LLMResultChunk]:
        try:
            yield _chunk(LLMUsage.empty_usage())
        finally:
            raise TimeoutError("close failed")

    stream = stream_with_usage_capture(lambda: observe_raw_chunks(raw(), tracker), tracker, finalized.append)
    next(stream)
    with pytest.raises(TimeoutError, match="close failed"):
        stream.close()
    assert tracker.usage_present
    assert finalized == [tracker]
    stream.close()
    assert finalized == [tracker]


@pytest.mark.parametrize("has_usage", [False, True])
def test_early_stop_preserves_usage_presence(has_usage: bool) -> None:
    tracker = RawLLMUsageTracker()
    closed: list[bool] = []
    finalized: list[RawLLMUsageTracker] = []
    usage = LLMUsage.empty_usage() if has_usage else None

    def raw() -> Generator[LLMResultChunk]:
        try:
            yield _chunk(usage)
            pytest.fail("the rest of the stream must not be consumed")
        finally:
            closed.append(True)

    with closing(
        stream_with_usage_capture(lambda: observe_raw_chunks(raw(), tracker), tracker, finalized.append)
    ) as stream:
        assert next(stream).delta.usage == usage
    assert closed == [True]
    assert finalized == [tracker]
    assert tracker.usage_present is has_usage
    assert tracker.latest_usage == usage


def test_intermittent_stream_scopes_do_not_leak_trackers() -> None:
    first = RawLLMUsageTracker()
    second = RawLLMUsageTracker()

    def invoke() -> Generator[LLMResultChunk]:
        tracker = get_raw_llm_usage_tracker()
        assert tracker is not None
        tracker.observe_chunk(_chunk(LLMUsage.empty_usage()))
        yield _chunk(None)
        assert get_raw_llm_usage_tracker() is tracker

    with capture_raw_llm_usage(first):
        with capture_raw_llm_usage(second):
            assert get_raw_llm_usage_tracker() is second
        assert get_raw_llm_usage_tracker() is first
    assert get_raw_llm_usage_tracker() is None
    with (
        closing(stream_with_usage_capture(invoke, first, lambda _: None)) as a,
        closing(stream_with_usage_capture(invoke, second, lambda _: None)) as b,
    ):
        next(a)
        assert first.usage_present
        assert not second.usage_present
        next(b)
        assert second.usage_present
        assert get_raw_llm_usage_tracker() is None
        assert list(a) == []
        assert list(b) == []
