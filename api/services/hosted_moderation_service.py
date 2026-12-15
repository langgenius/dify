"""Strict platform checks over independently classified text segments."""

import logging
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, Executor, Future, wait
from contextvars import copy_context
from dataclasses import dataclass
from itertools import islice
from threading import Lock
from time import monotonic
from typing import Protocol, Self

from opentelemetry.trace import SpanKind, Status, StatusCode

from machinery.context import AppRequestContext
from services.moderation_service import (
    ModerationError,
    ModerationPhase,
    ModerationRejectedError,
    ModerationRule,
    moderation_phase_config,
)
from services.moderation_tracing import get_moderation_tracer, serialize_flagged_segments

logger = logging.getLogger(__name__)


class HostedModerationUnavailableError(ModerationError):
    """No trustworthy verdict is available from the platform backend; the message is safe to log."""


class HostedModerationCheckTimeoutError(HostedModerationUnavailableError):
    """No verdict was available within the shared live-check budget."""

    def __init__(self) -> None:
        super().__init__("Hosted moderation check timed out.")


class HostedModerationDeadline:
    """Share one monotonic cutoff and count outbound batch attempts within it, independently for each check."""

    def __init__(self, expires_at: float) -> None:
        """Bind the absolute cutoff before any batch has started its POST."""
        self._expires_at = expires_at
        self._batch_count = 0
        self._lock = Lock()

    @property
    def batch_count(self) -> int:
        """Return the number of POST attempts, including any still in flight."""
        with self._lock:
            return self._batch_count

    def record_batch_start(self) -> None:
        """Count an admitted batch just before transport dispatch, or refuse an expired attempt."""
        with self._lock:
            self.require_remaining()
            self._batch_count += 1

    @classmethod
    def after_ms(cls, timeout_ms: int) -> Self:
        """Start one positive budget before scheduling the first uncached batch."""
        if timeout_ms <= 0:
            raise ValueError("Moderation check timeout must be positive.")
        return cls(monotonic() + timeout_ms / 1000)

    def remaining(self) -> float:
        """Return nonnegative seconds suitable for a bounded wait, even after expiry."""
        return max(0.0, self._expires_at - monotonic())

    def require_remaining(self) -> float:
        """Return positive seconds left or fail before starting work or accepting a late result."""
        if not (remaining := self.remaining()):
            raise HostedModerationCheckTimeoutError()
        return remaining


class HostedModerationBatchClient(Protocol):
    """Return one verdict per exact string or raise HostedModerationUnavailableError for backend failures.

    Independent batches may be called concurrently. The fan-out pool bounds the result wait for
    a batch worker; for inline calls, the client itself must stop waiting at the deadline.
    """

    def moderate(
        self, texts: Sequence[str], *, deadline: HostedModerationDeadline, in_batch_worker: bool = False
    ) -> tuple[bool, ...]: ...


class HostedModerationVerdictCache(Protocol):
    """Reuse exact-text verdicts only within one tenant and the configured classifier scope.

    Adapters expire entries, never persist raw text, and treat cache errors as
    misses. Concurrent misses may repeat classification; a cache hit never
    extends the life of a verdict.
    """

    def lookup(self, tenant_id: str, texts: Sequence[str]) -> Mapping[str, bool]: ...

    def store(self, tenant_id: str, verdicts: Mapping[str, bool]) -> None: ...


def _batches(texts: Iterable[str], *, max_items: int, max_text_bytes: int) -> Iterator[list[str]]:
    """Pack segments with positive item and UTF-8 byte budgets without changing them.

    An individually oversized segment stays in its own batch to preserve the
    caller's moderation boundary.
    """
    batch: list[str] = []
    size = 0
    for text in texts:
        text_size = len(text.encode())
        if batch and (len(batch) == max_items or size + text_size > max_text_bytes):
            yield batch
            batch = []
            size = 0
        batch.append(text)
        size += text_size
    if batch:
        yield batch


def _classify_batch(
    client: HostedModerationBatchClient,
    batch: list[str],
    deadline: HostedModerationDeadline,
    *,
    in_batch_worker: bool = False,
) -> dict[str, bool]:
    """Classify a nonempty batch only while time remains; never expose late, partial or malformed verdicts."""
    deadline.require_remaining()
    verdicts = client.moderate(batch, deadline=deadline, in_batch_worker=in_batch_worker)
    deadline.require_remaining()
    if len(verdicts) != len(batch) or any(not isinstance(flagged, bool) for flagged in verdicts):
        raise HostedModerationUnavailableError("Hosted moderation returned invalid batch verdicts.")
    return dict(zip(batch, verdicts, strict=True))


@dataclass(frozen=True)
class HostedModerationBatchPool:
    """Borrow a worker process's shared executor for remote classification; verdict caching stays on the caller."""

    executor: Executor
    max_in_flight: int

    def __post_init__(self) -> None:
        """Require at least two slots; serial callers do not need a pool."""
        if self.max_in_flight < 2:
            raise ValueError("Parallel moderation requires at least two slots.")

    def check(
        self,
        client: HostedModerationBatchClient,
        batches: Iterator[list[str]],
        accept: Callable[[dict[str, bool]], None],
        deadline: HostedModerationDeadline,
    ) -> None:
        """Deliver timely validated batches on the caller, inline for zero or one batch.

        Stop refilling on failure and collect in-flight verdicts until the shared deadline so an
        unavailable batch cannot hide a timely rejection. No worker owns the verdict cache.
        """
        initial = list(islice(batches, self.max_in_flight))
        if len(initial) < 2:
            for batch in initial:
                accept(_classify_batch(client, batch, deadline))
            return

        pending: set[Future[dict[str, bool]]] = set()
        unavailable: HostedModerationUnavailableError | None = None

        def submit(batch: list[str]) -> Future[dict[str, bool]]:
            """Schedule one batch with its own copy of the caller's trace context."""
            return self.executor.submit(
                copy_context().run, _classify_batch, client, batch, deadline, in_batch_worker=True
            )

        try:
            deadline.require_remaining()
            pending.update(submit(batch) for batch in initial)
            while pending:
                done, pending = wait(pending, timeout=deadline.remaining(), return_when=FIRST_COMPLETED)
                if not done:
                    raise HostedModerationCheckTimeoutError()
                for future in done:
                    try:
                        verdicts = future.result()
                    except HostedModerationUnavailableError as error:
                        unavailable = error
                    else:
                        accept(verdicts)
                if unavailable is None:
                    refill = list(islice(batches, len(done)))
                    if refill and not deadline.remaining():
                        unavailable = HostedModerationCheckTimeoutError()
                    else:
                        pending.update(submit(batch) for batch in refill)
                if unavailable is not None:
                    pending = {future for future in pending if not future.cancel()}
            if unavailable is not None:
                raise unavailable
        finally:
            wait([future for future in pending if not future.cancel()], timeout=deadline.remaining())


class BatchedHostedModerationService:
    """Treat known rejections as final and keep unavailable verdicts distinct from approvals."""

    def __init__(
        self,
        *,
        client: HostedModerationBatchClient | None,
        cache: HostedModerationVerdictCache | None,
        check_timeout_ms: int,
        batch_max_items: int,
        batch_max_text_bytes: int,
        batch_pool: HostedModerationBatchPool | None = None,
    ) -> None:
        """Bind positive batch limits and one budget per live check without I/O; no pool keeps checks serial."""
        if check_timeout_ms <= 0:
            raise ValueError("Moderation check timeout must be positive.")
        self._check_timeout_ms = check_timeout_ms
        if batch_max_items <= 0 or batch_max_text_bytes <= 0:
            raise ValueError("Moderation batch limits must be positive.")
        self._client = client
        self._cache = cache
        self._batch_max_items = batch_max_items
        self._batch_max_text_bytes = batch_max_text_bytes
        self._batch_pool = batch_pool

    def check_segments(
        self,
        context: AppRequestContext,
        *,
        rule: ModerationRule,
        segments: Iterable[str],
        phase: ModerationPhase,
        cache_only: bool = False,
    ) -> None:
        """Classify each distinct segment, or enforce only existing verdicts in cache-only mode.

        Cached and timely live rejections are final. Cache misses share one deadline from batching through
        response validation. Cache-only mode makes no remote requests and leaves misses unclassified.
        """
        if not context.tenant_id or rule.type != "openai_moderation":
            raise ValueError("Batch moderation requires a tenant scope and an OpenAI rule.")
        phase_config = moderation_phase_config(rule, phase)
        if not phase_config["enabled"]:
            return

        started_at = monotonic()
        deadline: HostedModerationDeadline | None = None
        event = "check interrupted"
        level = logging.INFO
        with get_moderation_tracer().start_as_current_span(
            "moderation.hosted.check",
            kind=SpanKind.INTERNAL,
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            if span.is_recording():
                span.set_attribute("dify.tenant_id", context.tenant_id)
                if context.app_id:
                    span.set_attribute("dify.app_id", context.app_id)
                span.set_attribute("dify.moderation.phase", phase)
                span.set_attribute("dify.moderation.cache_only", cache_only)
            try:
                texts = tuple(dict.fromkeys(text for text in segments if text))
                if span.is_recording():
                    span.set_attribute("dify.moderation.segment_count", len(texts))
                if not texts:
                    event = "check empty"
                    span.set_status(Status(StatusCode.OK))
                    return
                cache = self._cache
                cached = cache.lookup(context.tenant_id, texts) if cache is not None else {}
                if span.is_recording():
                    span.set_attribute("dify.moderation.cache_hit_count", len(cached))
                preset = phase_config.get("preset_response")
                message = preset if isinstance(preset, str) else ""
                cached_flagged = [(idx, text) for idx, text in enumerate(texts) if cached.get(text) is True]
                if cached_flagged:
                    if span.is_recording():
                        span.set_attribute("dify.moderation.rejection_source", "cache")
                        flagged_json = serialize_flagged_segments(
                            [{"index": idx, "source": "cache", "text": text} for idx, text in cached_flagged]
                        )
                        if flagged_json:
                            span.set_attribute("dify.moderation.flagged_segments", flagged_json)
                    raise ModerationRejectedError(phase, message)
                if cache_only:
                    event = "cache-only check completed"
                    span.set_status(Status(StatusCode.OK))
                    return
                if self._client is None:
                    raise HostedModerationUnavailableError("Hosted moderation credentials are not configured.")

                deadline = HostedModerationDeadline.after_ms(self._check_timeout_ms)
                misses = (text for text in texts if cached.get(text) is not False)
                batches = _batches(misses, max_items=self._batch_max_items, max_text_bytes=self._batch_max_text_bytes)

                def accept(verdicts: dict[str, bool]) -> None:
                    """Cache only verified results in this tenant's scope and enforce any confirmed rejection."""
                    if cache is not None:
                        cache.store(context.tenant_id, verdicts)
                    live_flagged = [text for text, flagged in verdicts.items() if flagged]
                    if live_flagged:
                        if span.is_recording():
                            span.set_attribute("dify.moderation.rejection_source", "live")
                            index_by_text = {text: idx for idx, text in enumerate(texts)}
                            flagged_json = serialize_flagged_segments(
                                [
                                    {"index": index_by_text.get(text), "source": "live", "text": text}
                                    for text in live_flagged
                                ]
                            )
                            if flagged_json:
                                span.set_attribute("dify.moderation.flagged_segments", flagged_json)
                        raise ModerationRejectedError(phase, message)

                if self._batch_pool is None:
                    for batch in batches:
                        accept(_classify_batch(self._client, batch, deadline))
                else:
                    self._batch_pool.check(self._client, batches, accept, deadline)
                event = "check completed"
                span.set_status(Status(StatusCode.OK))
            except ModerationRejectedError as error:
                level, event = logging.WARNING, "rejected content"
                span.record_exception(error)
                span.set_status(Status(StatusCode.ERROR, str(error)))
                raise
            except HostedModerationUnavailableError as error:
                event = "check unavailable"
                span.record_exception(error)
                span.set_status(Status(StatusCode.ERROR, str(error)))
                raise
            except Exception as error:
                span.set_status(Status(StatusCode.ERROR, type(error).__name__))
                raise
            finally:
                batch_count = deadline.batch_count if deadline is not None else 0
                if span.is_recording():
                    span.set_attribute("dify.moderation.batch_count", batch_count)
                    span.set_attribute("dify.moderation.outcome", event)
                logger.log(
                    level,
                    "Platform moderation %s. tenant_id=%s app_id=%s phase=%s source=openai_batch "
                    "batch_count=%d elapsed_s=%.3f",
                    event,
                    context.tenant_id,
                    context.app_id,
                    phase,
                    batch_count,
                    monotonic() - started_at,
                )
