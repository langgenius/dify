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
from services.moderation_tracing import (
    MAX_FLAGGED_INDICES,
    MAX_FLAGGED_SEGMENTS,
    FlaggedSegmentDiagnostic,
    ModerationClassificationDetail,
    ModerationOutcome,
    ModerationRejectionSource,
    ModerationSpanAttributes,
    ModerationSpanName,
    get_moderation_tracer,
    serialize_flagged_segments,
    set_span_attributes,
)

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
        self._flagged_details: dict[str, ModerationClassificationDetail] = {}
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

    def record_flagged_detail(self, text: str, detail: ModerationClassificationDetail) -> None:
        """Attach bounded provider classification details for one flagged segment across batch workers.

        Postconditions:
        - Retains at most ``MAX_FLAGGED_SEGMENTS`` distinct flagged texts per check.
        """
        with self._lock:
            if text in self._flagged_details or len(self._flagged_details) < MAX_FLAGGED_SEGMENTS:
                self._flagged_details[text] = detail

    def flagged_detail(self, text: str) -> ModerationClassificationDetail | None:
        """Return recorded provider classification details for ``text``, or ``None`` when unavailable."""
        with self._lock:
            return self._flagged_details.get(text)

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
        cache = self._cache
        tracer = get_moderation_tracer()
        with tracer.start_as_current_span(
            ModerationSpanName.HOSTED_CHECK,
            kind=SpanKind.INTERNAL,
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            set_span_attributes(
                span,
                {
                    ModerationSpanAttributes.TENANT_ID: context.tenant_id,
                    ModerationSpanAttributes.APP_ID: context.app_id or None,
                    ModerationSpanAttributes.PHASE: phase,
                    ModerationSpanAttributes.SOURCE: "openai_batch",
                    ModerationSpanAttributes.CACHE_ONLY: cache_only,
                    ModerationSpanAttributes.CACHE_ENABLED: cache is not None,
                },
            )
            try:
                indices_by_text: dict[str, list[int]] = {}
                total_segments = 0
                for index, text in enumerate(segments):
                    total_segments += 1
                    if text:
                        indices_by_text.setdefault(text, []).append(index)
                texts = tuple(indices_by_text)
                set_span_attributes(
                    span,
                    {
                        ModerationSpanAttributes.SEGMENT_COUNT: total_segments,
                        ModerationSpanAttributes.UNIQUE_SEGMENT_COUNT: len(texts),
                    },
                )
                if not texts:
                    event = "check empty"
                    set_span_attributes(span, {ModerationSpanAttributes.OUTCOME: ModerationOutcome.EMPTY})
                    span.set_status(Status(StatusCode.OK))
                    return
                cached = cache.lookup(context.tenant_id, texts) if cache is not None else {}
                cache_hit_count = len(cached)
                set_span_attributes(
                    span,
                    {
                        ModerationSpanAttributes.CACHE_HIT_COUNT: cache_hit_count,
                        ModerationSpanAttributes.CACHE_MISS_COUNT: len(texts) - cache_hit_count,
                    },
                )
                preset = phase_config.get("preset_response")
                message = preset if isinstance(preset, str) else ""
                cached_flagged = tuple(text for text in texts if cached.get(text) is True)
                if cached_flagged:
                    flagged_indices = tuple(sorted({idx for text in cached_flagged for idx in indices_by_text[text]}))[
                        :MAX_FLAGGED_INDICES
                    ]
                    flagged_diagnostics = tuple(
                        FlaggedSegmentDiagnostic(
                            text=text,
                            source=ModerationRejectionSource.CACHE,
                            segment_index=indices_by_text[text][0],
                        )
                        for text in cached_flagged[:MAX_FLAGGED_SEGMENTS]
                    )
                    set_span_attributes(
                        span,
                        {
                            ModerationSpanAttributes.REJECTION_SOURCE: ModerationRejectionSource.CACHE,
                            ModerationSpanAttributes.FLAGGED_COUNT: len(cached_flagged),
                            ModerationSpanAttributes.FLAGGED_SEGMENT_INDICES: flagged_indices,
                            ModerationSpanAttributes.FLAGGED_SEGMENTS: (
                                serialize_flagged_segments(flagged_diagnostics) if span.is_recording() else None
                            ),
                        },
                    )
                    raise ModerationRejectedError(
                        phase,
                        message,
                        flagged_segment_indices=flagged_indices,
                        flagged_segments=flagged_diagnostics,
                    )
                if cache_only:
                    event = "cache-only check completed"
                    set_span_attributes(span, {ModerationSpanAttributes.OUTCOME: ModerationOutcome.CACHE_ONLY_APPROVED})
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
                    live_flagged = tuple(text for text, flagged in verdicts.items() if flagged)
                    if live_flagged:
                        flagged_indices = tuple(
                            sorted({idx for text in live_flagged for idx in indices_by_text[text]})
                        )[:MAX_FLAGGED_INDICES]
                        flagged_diagnostics_list: list[FlaggedSegmentDiagnostic] = []
                        all_categories: set[str] = set()
                        for text in live_flagged[:MAX_FLAGGED_SEGMENTS]:
                            detail = deadline.flagged_detail(text)
                            categories = detail.categories if detail is not None else ()
                            category_scores = detail.category_scores if detail is not None else ()
                            all_categories.update(categories)
                            flagged_diagnostics_list.append(
                                FlaggedSegmentDiagnostic(
                                    text=text,
                                    source=ModerationRejectionSource.LIVE,
                                    segment_index=indices_by_text[text][0],
                                    categories=categories,
                                    category_scores=category_scores,
                                )
                            )
                        flagged_diagnostics = tuple(flagged_diagnostics_list)
                        sorted_categories = tuple(sorted(all_categories))
                        set_span_attributes(
                            span,
                            {
                                ModerationSpanAttributes.REJECTION_SOURCE: ModerationRejectionSource.LIVE,
                                ModerationSpanAttributes.FLAGGED_COUNT: len(live_flagged),
                                ModerationSpanAttributes.FLAGGED_CATEGORIES: sorted_categories or None,
                                ModerationSpanAttributes.FLAGGED_SEGMENT_INDICES: flagged_indices,
                                ModerationSpanAttributes.FLAGGED_SEGMENTS: (
                                    serialize_flagged_segments(flagged_diagnostics) if span.is_recording() else None
                                ),
                            },
                        )
                        raise ModerationRejectedError(
                            phase,
                            message,
                            flagged_segment_indices=flagged_indices,
                            flagged_segments=flagged_diagnostics,
                        )

                if self._batch_pool is None:
                    for batch in batches:
                        accept(_classify_batch(self._client, batch, deadline))
                else:
                    self._batch_pool.check(self._client, batches, accept, deadline)
                event = "check completed"
                set_span_attributes(span, {ModerationSpanAttributes.OUTCOME: ModerationOutcome.APPROVED})
                span.set_status(Status(StatusCode.OK))
            except ModerationRejectedError as error:
                level, event = logging.WARNING, "rejected content"
                set_span_attributes(span, {ModerationSpanAttributes.OUTCOME: ModerationOutcome.REJECTED})
                span.record_exception(error)
                span.set_status(Status(StatusCode.ERROR, str(error)))
                raise
            except HostedModerationUnavailableError as error:
                event = "check unavailable"
                outcome = (
                    ModerationOutcome.TIMEOUT
                    if isinstance(error, HostedModerationCheckTimeoutError)
                    else ModerationOutcome.UNAVAILABLE
                )
                set_span_attributes(
                    span,
                    {
                        ModerationSpanAttributes.OUTCOME: outcome,
                        ModerationSpanAttributes.ERROR_TYPE: type(error).__name__,
                        ModerationSpanAttributes.UNAVAILABLE_REASON: str(error),
                    },
                )
                span.record_exception(error)
                span.set_status(Status(StatusCode.ERROR, str(error)))
                raise
            except Exception as error:
                error_type = type(error).__name__
                set_span_attributes(
                    span,
                    {
                        ModerationSpanAttributes.OUTCOME: ModerationOutcome.ERROR,
                        ModerationSpanAttributes.ERROR_TYPE: error_type,
                    },
                )
                span.set_status(Status(StatusCode.ERROR, error_type))
                raise
            finally:
                batch_count = deadline.batch_count if deadline is not None else 0
                set_span_attributes(span, {ModerationSpanAttributes.BATCH_COUNT: batch_count})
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
