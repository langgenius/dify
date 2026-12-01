from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from threading import Barrier, Event, Lock, get_ident
from typing import override

import pytest

from machinery.context import AppRequestContext
from services.hosted_moderation_service import (
    BatchedHostedModerationService,
    HostedModerationBatchPool,
    HostedModerationCheckTimeoutError,
    HostedModerationDeadline,
    HostedModerationUnavailableError,
)
from services.moderation_service import ModerationRejectedError, ModerationRule

_CONTEXT = AppRequestContext(tenant_id="tenant-1", app_id="app-1")
_RULE = ModerationRule(
    type="openai_moderation",
    config={
        "inputs_config": {"enabled": True, "preset_response": "Input rejected"},
        "outputs_config": {"enabled": True, "preset_response": "Output rejected"},
    },
)


class _BatchClient:
    """Record batches at the provider boundary and classify each text independently."""

    def __init__(self, classify: Callable[[Sequence[str]], tuple[bool, ...]] | None = None) -> None:
        self.classify = classify
        self.calls: list[tuple[str, ...]] = []
        self.worker_modes: list[bool] = []
        self.incomplete = False

    def moderate(
        self, texts: Sequence[str], *, deadline: HostedModerationDeadline, in_batch_worker: bool = False
    ) -> tuple[bool, ...]:
        deadline.require_remaining()
        self.worker_modes.append(in_batch_worker)
        self.calls.append(tuple(texts))
        if self.classify is not None:
            return self.classify(texts)
        return tuple(text == "blocked" for text in (texts[:-1] if self.incomplete else texts))


class _VerdictCache:
    """Implement the cache port in memory without simulating the service's hit/miss decisions."""

    def __init__(self) -> None:
        self.entries: dict[tuple[str, str], bool] = {}

    def lookup(self, tenant_id: str, texts: Sequence[str]) -> dict[str, bool]:
        return {text: self.entries[tenant_id, text] for text in texts if (tenant_id, text) in self.entries}

    def store(self, tenant_id: str, verdicts: Mapping[str, bool]) -> None:
        self.entries.update({(tenant_id, text): flagged for text, flagged in verdicts.items()})


def test_checks_only_distinct_misses_across_turns_and_phases() -> None:
    client = _BatchClient()
    service = BatchedHostedModerationService(
        client=client, cache=_VerdictCache(), check_timeout_ms=15_000, batch_max_items=32, batch_max_text_bytes=8192
    )
    service.check_segments(_CONTEXT, rule=_RULE, segments=["system", "first turn", "system", ""], phase="input")
    service.check_segments(_CONTEXT, rule=_RULE, segments=["answer"], phase="output")
    service.check_segments(
        _CONTEXT, rule=_RULE, segments=["system", "first turn", "answer", "next turn", "more"], phase="input"
    )
    assert client.calls == [("system", "first turn"), ("answer",), ("next turn", "more")]


def test_cached_rejection_uses_current_phase_and_does_not_reclassify() -> None:
    client = _BatchClient()
    service = BatchedHostedModerationService(
        client=client, cache=_VerdictCache(), check_timeout_ms=15_000, batch_max_items=32, batch_max_text_bytes=8192
    )
    with pytest.raises(ModerationRejectedError, match="Output rejected"):
        service.check_segments(_CONTEXT, rule=_RULE, segments=["safe", "blocked"], phase="output")
    with pytest.raises(ModerationRejectedError, match="Input rejected"):
        service.check_segments(_CONTEXT, rule=_RULE, segments=["uncached", "blocked"], phase="input")
    service.check_segments(_CONTEXT, rule=_RULE, segments=["safe"], phase="input")
    assert client.calls == [("safe", "blocked")]


@pytest.mark.parametrize(
    ("texts", "sizes"),
    [
        ([f"segment-{index}" for index in range(65)], [32, 32, 1]),
        ([f"{index}" + "\u754c" * 1300 for index in range(3)], [2, 1]),
        (["first", "x" * 9000, "last"], [1, 1, 1]),
    ],
    ids=["item-cap", "utf8-byte-cap", "oversized-singleton"],
)
def test_batches_preserve_order_and_segment_contents(texts: list[str], sizes: list[int]) -> None:
    client = _BatchClient()
    service = BatchedHostedModerationService(
        client=client, cache=None, check_timeout_ms=15_000, batch_max_items=32, batch_max_text_bytes=8192
    )
    service.check_segments(_CONTEXT, rule=_RULE, segments=texts, phase="input")
    assert [len(batch) for batch in client.calls] == sizes
    assert [text for batch in client.calls for text in batch] == texts


def test_incomplete_batch_does_not_approve_or_cache_any_returned_verdict() -> None:
    client = _BatchClient()
    cache = _VerdictCache()
    service = BatchedHostedModerationService(
        client=client, cache=cache, check_timeout_ms=15_000, batch_max_items=32, batch_max_text_bytes=8192
    )
    client.incomplete = True
    with pytest.raises(HostedModerationUnavailableError, match="invalid batch verdicts"):
        service.check_segments(_CONTEXT, rule=_RULE, segments=["one", "two"], phase="input")
    assert cache.entries == {}
    client.incomplete = False
    service.check_segments(_CONTEXT, rule=_RULE, segments=["one", "two"], phase="input")
    assert client.calls == [("one", "two"), ("one", "two")]


@pytest.mark.parametrize(("max_items", "max_text_bytes"), [(0, 8192), (32, 0)])
def test_batch_limits_must_be_positive(max_items: int, max_text_bytes: int) -> None:
    with pytest.raises(ValueError, match="batch limits must be positive"):
        BatchedHostedModerationService(
            client=_BatchClient(),
            cache=None,
            check_timeout_ms=15_000,
            batch_max_items=max_items,
            batch_max_text_bytes=max_text_bytes,
        )


def test_serial_batches_share_one_deadline_and_only_cache_timely_results(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 0.0
    monkeypatch.setattr("services.hosted_moderation_service.monotonic", lambda: now)

    def classify(_texts: Sequence[str]) -> tuple[bool, ...]:
        nonlocal now
        now += 0.06
        return (False,)

    client, cache = _BatchClient(classify), _VerdictCache()
    service = BatchedHostedModerationService(
        client=client, cache=cache, check_timeout_ms=100, batch_max_items=1, batch_max_text_bytes=8192
    )
    with pytest.raises(HostedModerationCheckTimeoutError):
        service.check_segments(_CONTEXT, rule=_RULE, segments=["first", "late", "unsent"], phase="input")
    assert client.calls == [("first",), ("late",)]
    assert cache.entries == {(_CONTEXT.tenant_id, "first"): False}
    service.check_segments(_CONTEXT, rule=_RULE, segments=["late"], phase="input")
    assert client.calls[-1] == ("late",)
    assert cache.lookup(_CONTEXT.tenant_id, ["late"]) == {"late": False}


@pytest.mark.parametrize("pool_busy", [False, True], ids=["in-flight", "queued"])
def test_parallel_deadline_bounds_queue_and_drain_without_late_work(pool_busy: bool) -> None:
    release = Event()

    def stalled(_texts: Sequence[str]) -> tuple[bool, ...]:
        assert release.wait(3)
        return (False,)

    client, cache = _BatchClient(stalled), _VerdictCache()
    with ThreadPoolExecutor(max_workers=2) as executor:
        if pool_busy:
            for _ in range(2):
                executor.submit(stalled, ())
        service = BatchedHostedModerationService(
            client=client,
            cache=cache,
            check_timeout_ms=100,
            batch_max_items=1,
            batch_max_text_bytes=8192,
            batch_pool=HostedModerationBatchPool(executor, 2),
        )
        try:
            with pytest.raises(HostedModerationCheckTimeoutError):
                service.check_segments(_CONTEXT, rule=_RULE, segments=["first", "second", "unsent"], phase="input")
        finally:
            release.set()
    assert sorted(client.calls) == ([] if pool_busy else [("first",), ("second",)])
    assert cache.entries == {}


def test_missing_platform_credentials_cannot_use_a_cached_approval() -> None:
    cache = _VerdictCache()
    cache.store(_CONTEXT.tenant_id, {"cached": False})
    service = BatchedHostedModerationService(
        client=None, cache=cache, check_timeout_ms=15_000, batch_max_items=32, batch_max_text_bytes=8192
    )
    with pytest.raises(HostedModerationUnavailableError, match="credentials are not configured"):
        service.check_segments(_CONTEXT, rule=_RULE, segments=["cached"], phase="input")


def test_parallel_window_refills_before_slow_batch_and_keeps_cache_on_caller() -> None:
    pair = Barrier(2, timeout=5)
    refilled = Event()
    lock = Lock()
    active = peak = 0
    trace = ContextVar[str]("test_moderation_trace")
    caller = get_ident()

    def classify(texts: Sequence[str]) -> tuple[bool, ...]:
        nonlocal active, peak
        assert trace.get() == "caller-trace"
        with lock:
            active += 1
            peak = max(peak, active)
        try:
            if texts[0] in {"slow", "fast"}:
                pair.wait()
            if texts[0] == "slow":
                assert refilled.wait(5)
            elif texts[0] == "next":
                refilled.set()
            return (False,)
        finally:
            with lock:
                active -= 1

    class CallerCache(_VerdictCache):
        @override
        def store(self, tenant_id: str, verdicts: Mapping[str, bool]) -> None:
            assert get_ident() == caller
            super().store(tenant_id, verdicts)

    cache = CallerCache()
    cache.store(_CONTEXT.tenant_id, {"cached": False})
    client = _BatchClient(classify)
    token = trace.set("caller-trace")
    try:
        with ThreadPoolExecutor(max_workers=4) as executor:
            service = BatchedHostedModerationService(
                client=client,
                cache=cache,
                check_timeout_ms=15_000,
                batch_max_items=1,
                batch_max_text_bytes=8192,
                batch_pool=HostedModerationBatchPool(executor=executor, max_in_flight=2),
            )
            service.check_segments(
                _CONTEXT, rule=_RULE, segments=["cached", "slow", "fast", "slow", "next", "last"], phase="input"
            )
    finally:
        trace.reset(token)
    assert all(client.worker_modes)
    assert peak == 2
    assert active == 0
    assert sorted(client.calls) == [("fast",), ("last",), ("next",), ("slow",)]
    assert cache.lookup(_CONTEXT.tenant_id, ["slow", "fast", "next", "last"]) == dict.fromkeys(
        ["slow", "fast", "next", "last"], False
    )


@pytest.mark.parametrize(
    ("peer", "expected"),
    [("flagged", ModerationRejectedError), ("incomplete", HostedModerationUnavailableError), ("bug", RuntimeError)],
)
def test_parallel_outage_does_not_hide_inflight_results_or_submit_more_batches(
    peer: str, expected: type[Exception]
) -> None:
    pair = Barrier(2, timeout=5)
    outage = Event()

    def classify(texts: Sequence[str]) -> tuple[bool, ...]:
        assert texts[0] != "unsent"
        pair.wait()
        if texts[0] == "unavailable":
            outage.set()
            raise HostedModerationUnavailableError("Unavailable")
        assert outage.wait(5)
        if peer == "bug":
            raise RuntimeError("Unexpected failure")
        return (True,) if peer == "flagged" else ()

    cache = _VerdictCache()
    client = _BatchClient(classify)
    with ThreadPoolExecutor(max_workers=2) as executor:
        service = BatchedHostedModerationService(
            client=client,
            cache=cache,
            check_timeout_ms=15_000,
            batch_max_items=1,
            batch_max_text_bytes=8192,
            batch_pool=HostedModerationBatchPool(executor=executor, max_in_flight=2),
        )
        with pytest.raises(expected):
            service.check_segments(_CONTEXT, rule=_RULE, segments=["unavailable", peer, "unsent"], phase="output")
    assert sorted(client.calls) == sorted([("unavailable",), (peer,)])
    assert cache.entries == ({(_CONTEXT.tenant_id, peer): True} if peer == "flagged" else {})


def test_parallel_mode_keeps_single_batch_inline_and_skips_cached_and_cache_only_misses() -> None:
    caller = get_ident()

    def classify(texts: Sequence[str]) -> tuple[bool, ...]:
        assert get_ident() == caller
        return tuple(False for _ in texts)

    client = _BatchClient(classify)
    with ThreadPoolExecutor(max_workers=2) as executor:
        service = BatchedHostedModerationService(
            client=client,
            cache=_VerdictCache(),
            check_timeout_ms=15_000,
            batch_max_items=1,
            batch_max_text_bytes=8192,
            batch_pool=HostedModerationBatchPool(executor=executor, max_in_flight=2),
        )
        service.check_segments(_CONTEXT, rule=_RULE, segments=["buffer"], phase="output")
        service.check_segments(_CONTEXT, rule=_RULE, segments=["buffer"], phase="output")
        service.check_segments(_CONTEXT, rule=_RULE, segments=["x", "y"], phase="output", cache_only=True)
    assert client.worker_modes == [False]
    assert client.calls == [("buffer",)]
