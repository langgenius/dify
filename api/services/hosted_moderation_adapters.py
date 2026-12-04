"""Operator-owned OpenAI batch transport, RPM admission and Redis verdict storage for platform moderation."""

from __future__ import annotations

import hmac
import json
import logging
from collections.abc import Callable, Mapping, Sequence
from contextvars import copy_context
from functools import partial
from itertools import batched
from time import monotonic
from typing import TYPE_CHECKING

import gevent
import httpx
from gevent.monkey import is_module_patched
from gevent.util import wrap_errors
from opentelemetry import trace
from opentelemetry.trace import Span, SpanKind, Status, StatusCode
from pydantic import BaseModel, StrictBool, ValidationError
from redis import RedisError

from core.helper.ssrf_proxy import MaxRetriesExceededError, ResponseLimitError, buffer_response
from core.tools.errors import ToolSSRFError
from extensions.ext_redis import RedisClientWrapper
from extensions.redis_names import serialize_redis_name
from services.hosted_moderation_service import HostedModerationCheckTimeoutError, HostedModerationUnavailableError
from services.moderation_tracing import (
    MAX_FLAGGED_SEGMENTS,
    FlaggedSegmentDiagnostic,
    ModerationClassificationDetail,
    ModerationOutcome,
    ModerationRejectionSource,
    ModerationSpanAttributes,
    ModerationSpanName,
    extract_classification_detail,
    get_moderation_tracer,
    serialize_flagged_segments,
    set_span_attributes,
)

if TYPE_CHECKING:
    from gevent.hub import Hub

    from core.helper.ssrf_proxy import SSRFProxy
    from services.hosted_moderation_service import HostedModerationDeadline

logger = logging.getLogger(__name__)

_DEFAULT_OPENAI_BASE = "https://api.openai.com/v1"
_MODEL = "omni-moderation-latest"
_MAX_RESPONSE_BYTES = 256 * 1024
_CACHE_NAMESPACE = "hosted_moderation:v1"
_CACHE_READ_BATCH = 256


class _OpenAIFlag(BaseModel):
    flagged: StrictBool
    categories: dict[str, object] | None = None
    category_scores: dict[str, object] | None = None


class _OpenAIResponse(BaseModel):
    results: list[_OpenAIFlag]


def _in_hub_thread[T](hub: Hub, operation: Callable[[], T], unavailable: str) -> T:
    """Run blocking I/O in the caller's context; report dispatch failure separately from an I/O error."""
    # The hub logs uncaught worker exceptions, including potentially private connection details.
    try:
        result: T | Exception = hub.threadpool.apply(copy_context().run, (wrap_errors((Exception,), operation),))
    except RuntimeError as error:
        raise HostedModerationUnavailableError(unavailable) from error
    if isinstance(result, Exception):
        raise result
    return result


class OpenAIHostedModerationClient:
    """Classify a batch through an operator-selected OpenAI-compatible endpoint."""

    def __init__(
        self,
        *,
        http_client: SSRFProxy,
        request_timeout_ms: int,
        acquire_slot_ms: Callable[[], int],
        api_key: str,
        base_url: str | None,
        organization: str | None,
    ) -> None:
        """Bind a platform key and a quota query (0 grants a slot, positive ms means retry) without I/O."""
        if not api_key.strip():
            raise ValueError("A platform OpenAI key is required.")
        self._http_client = http_client
        self._request_timeout = request_timeout_ms / 1000
        self._acquire_slot_ms = acquire_slot_ms
        base = (base_url or _DEFAULT_OPENAI_BASE).rstrip("/")
        api_base = base if base.endswith("/v1") else f"{base}/v1"
        self._endpoint = f"{api_base}/moderations"
        self._headers = {"Authorization": f"Bearer {api_key}", "Accept-Encoding": "identity"}
        if organization:
            self._headers["OpenAI-Organization"] = organization
        binding = json.dumps((self._endpoint, _MODEL, organization), separators=(",", ":")).encode()
        self._cache_key = hmac.digest(api_key.encode(), _CACHE_NAMESPACE.encode() + b"\x00" + binding, "sha256")

    @property
    def cache_key(self) -> bytes:
        """Return a dedicated HMAC key invalidated by changing credentials, endpoint, model, or schema version."""
        return self._cache_key

    def moderate(
        self, texts: Sequence[str], *, deadline: HostedModerationDeadline, in_batch_worker: bool = False
    ) -> tuple[bool, ...]:
        """Send one admitted nonempty batch within the shared deadline. Never accept a partial or late response.

        A supervised native fan-out worker retains its slot until blocking I/O ends. For an inline call,
        only the network wait needs a hub thread on unpatched sockets; cooperative I/O is interruptible in place.
        """
        if not texts:
            raise ValueError("A moderation batch must not be empty.")
        tracer = get_moderation_tracer()
        with tracer.start_as_current_span(
            ModerationSpanName.HOSTED_BATCH,
            kind=SpanKind.INTERNAL,
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            set_span_attributes(
                span,
                {
                    ModerationSpanAttributes.MODEL: _MODEL,
                    ModerationSpanAttributes.BATCH_ITEM_COUNT: len(texts),
                    ModerationSpanAttributes.BATCH_TEXT_BYTES: (
                        sum(len(text.encode()) for text in texts) if span.is_recording() else None
                    ),
                    ModerationSpanAttributes.IN_BATCH_WORKER: in_batch_worker,
                },
            )
            rpm_wait_count = 0
            rpm_wait_ms = 0
            try:
                try:
                    endpoint = httpx.URL(self._endpoint)
                except (httpx.InvalidURL, ValueError):
                    raise HostedModerationUnavailableError(
                        "The hosted OpenAI moderation endpoint is invalid."
                    ) from None
                if (
                    endpoint.scheme != "https"
                    or not endpoint.host
                    or endpoint.userinfo
                    or endpoint.query
                    or endpoint.fragment
                ):
                    raise HostedModerationUnavailableError(
                        "Hosted OpenAI moderation requires an HTTPS base URL without user info, query, or fragment."
                    )

                hub = gevent.get_hub()
                cooperative = is_module_patched("socket")
                waiting = True

                def time_left() -> float:
                    """Refuse abandoned native work even if the enclosing caller cancelled before the check deadline."""
                    if not waiting:
                        raise HostedModerationCheckTimeoutError()
                    return deadline.require_remaining()

                def acquire_once() -> int:
                    """Consume one slot or return the Redis retry delay; skip abandoned native queries."""
                    time_left()
                    try:
                        return self._acquire_slot_ms()
                    except (RedisError, RuntimeError, ValueError) as error:
                        time_left()
                        raise HostedModerationUnavailableError("Hosted moderation RPM limiter unavailable.") from error

                acquire = (
                    acquire_once
                    if cooperative
                    else partial(_in_hub_thread, hub, acquire_once, "Hosted moderation admission unavailable.")
                )
                # Keep gevent cancellation out of third-party `except Exception` handlers during I/O.
                timer = gevent.Timeout(time_left())
                try:
                    with timer:
                        while delay_ms := acquire():
                            delay = delay_ms / 1000
                            if delay >= time_left():
                                raise HostedModerationUnavailableError(
                                    "Hosted moderation RPM slot unavailable before the check deadline."
                                )
                            rpm_wait_count += 1
                            rpm_wait_ms += delay_ms
                            gevent.sleep(delay)

                        request_end = monotonic() + self._request_timeout

                        def request_time_left() -> float:
                            check_remaining = time_left()
                            remaining = request_end - monotonic()
                            if remaining <= 0:
                                raise HostedModerationUnavailableError("Hosted moderation request timed out.")
                            return min(check_remaining, remaining)

                        send = partial(
                            self._send,
                            str(endpoint),
                            texts,
                            request_time_left,
                            deadline.record_batch_start,
                            deadline.record_flagged_detail,
                            span,
                        )
                        request_timer = gevent.Timeout(
                            self._request_timeout if self._request_timeout < time_left() else None
                        )
                        try:
                            with request_timer:
                                verdicts = (
                                    send()
                                    if cooperative or in_batch_worker
                                    else _in_hub_thread(hub, send, "Hosted moderation transport unavailable.")
                                )
                                request_time_left()
                                set_span_attributes(
                                    span,
                                    {
                                        ModerationSpanAttributes.OUTCOME: (
                                            ModerationOutcome.FLAGGED if any(verdicts) else ModerationOutcome.APPROVED
                                        ),
                                    },
                                )
                                span.set_status(Status(StatusCode.OK))
                                return verdicts
                        except gevent.Timeout as error:
                            if error is request_timer:
                                raise HostedModerationUnavailableError("Hosted moderation request timed out.") from None
                            raise
                except gevent.Timeout as error:
                    if error is timer:
                        raise HostedModerationCheckTimeoutError() from None
                    raise
                finally:
                    waiting = False
            except HostedModerationUnavailableError as error:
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
            finally:
                set_span_attributes(
                    span,
                    {
                        ModerationSpanAttributes.RPM_WAIT_COUNT: rpm_wait_count,
                        ModerationSpanAttributes.RPM_WAIT_MS: rpm_wait_ms,
                    },
                )

    def _send(
        self,
        endpoint: str,
        texts: Sequence[str],
        time_left: Callable[[], float],
        record_batch_start: Callable[[], None],
        record_flagged_detail: Callable[[str, ModerationClassificationDetail], None],
        span: Span,
    ) -> tuple[bool, ...]:
        """Count and attempt one HTTPS POST while time remains; close its body even on failure."""

        def check_write(event: str, _info: Mapping[str, object]) -> None:
            # A blocking pool checkout, DNS lookup or TLS handshake can finish after the caller has left.
            if event.endswith((".send_request_headers.started", ".send_request_body.started")):
                time_left()

        try:
            timeout = httpx.Timeout(time_left())
            record_batch_start()
            response = self._http_client.post(
                endpoint,
                headers=self._headers,
                json={"model": _MODEL, "input": list(texts)},
                timeout=timeout,
                extensions={"trace": check_write},
                follow_redirects=False,
                ssl_verify=True,
                max_retries=0,
                stream_response=True,
            )
            set_span_attributes(span, {ModerationSpanAttributes.HTTP_STATUS_CODE: response.status_code})
            if not response.is_success:
                response.close()
                raise HostedModerationUnavailableError(f"OpenAI moderation returned HTTP {response.status_code}.")
            buffered = buffer_response(response, max_response_bytes=_MAX_RESPONSE_BYTES, check_deadline=time_left)
        except (httpx.RequestError, MaxRetriesExceededError, ResponseLimitError, ToolSSRFError) as error:
            time_left()
            raise HostedModerationUnavailableError(
                f"OpenAI moderation request failed ({type(error).__name__})."
            ) from error

        try:
            parsed = _OpenAIResponse.model_validate_json(buffered.content)
        except ValidationError:
            raise HostedModerationUnavailableError("OpenAI moderation returned a malformed response.") from None
        if len(parsed.results) != len(texts):
            raise HostedModerationUnavailableError("OpenAI moderation returned the wrong number of verdicts.")
        verdicts = tuple(result.flagged for result in parsed.results)
        flagged_count = sum(1 for flagged in verdicts if flagged)
        flagged_diagnostics: list[FlaggedSegmentDiagnostic] = []
        all_categories: set[str] = set()
        if flagged_count:
            for batch_index, (text, result) in enumerate(zip(texts, parsed.results, strict=True)):
                if result.flagged:
                    detail = extract_classification_detail(result.categories, result.category_scores)
                    record_flagged_detail(text, detail)
                    all_categories.update(detail.categories)
                    if len(flagged_diagnostics) < MAX_FLAGGED_SEGMENTS:
                        flagged_diagnostics.append(
                            FlaggedSegmentDiagnostic(
                                text=text,
                                source=ModerationRejectionSource.LIVE,
                                batch_index=batch_index,
                                categories=detail.categories,
                                category_scores=detail.category_scores,
                            )
                        )
        flagged_categories = tuple(sorted(all_categories))
        set_span_attributes(
            span,
            {
                ModerationSpanAttributes.FLAGGED_COUNT: flagged_count,
                ModerationSpanAttributes.FLAGGED_CATEGORIES: flagged_categories or None,
                ModerationSpanAttributes.FLAGGED_SEGMENTS: (
                    serialize_flagged_segments(flagged_diagnostics) if span.is_recording() else None
                ),
            },
        )
        return verdicts


class RedisHostedModerationVerdictCache:
    """Store only authenticated content digests and booleans with a fixed expiry."""

    def __init__(self, client: RedisClientWrapper, *, ttl: int, hash_key: bytes) -> None:
        """Bind the platform classifier's HMAC key and positive TTL without Redis I/O."""
        if ttl <= 0 or not hash_key:
            raise ValueError("A positive verdict TTL and a classifier HMAC key are required.")
        self._client = client
        self._ttl = ttl
        self._hash_key = hash_key

    def _keys(self, tenant_id: str, texts: Sequence[str]) -> list[str]:
        """Derive physical keys from exact UTF-8 text within the admitted tenant and classifier scope."""
        tenant_key = hmac.digest(self._hash_key, tenant_id.encode(), "sha256")
        return [
            serialize_redis_name(f"{_CACHE_NAMESPACE}:{hmac.digest(tenant_key, text.encode(), 'sha256').hex()}")
            for text in texts
        ]

    def lookup(self, tenant_id: str, texts: Sequence[str]) -> dict[str, bool]:
        """Read known verdict values in bounded pipelines. Unrecognized values and read failures are misses."""
        verdicts: dict[str, bool] = {}
        try:
            for batch in batched(texts, _CACHE_READ_BATCH, strict=False):
                with self._client.pipeline(transaction=False) as pipe:
                    for key in self._keys(tenant_id, batch):
                        pipe.get(key)
                    values: list[object] = pipe.execute()
                if len(values) == len(batch):
                    verdicts.update(
                        (text, value in (b"1", "1"))
                        for text, value in zip(batch, values, strict=True)
                        if value in (b"1", "1", b"0", "0")
                    )
        except (RedisError, RuntimeError) as error:
            error_type = type(error).__name__
            logger.warning("Moderation cache read failed. tenant_id=%s error_type=%s", tenant_id, error_type)
            span = trace.get_current_span()
            if span.is_recording():
                span.add_event("moderation.cache.error", attributes={"operation": "lookup", "error.type": error_type})
        return verdicts

    def store(self, tenant_id: str, verdicts: Mapping[str, bool]) -> None:
        """Cache validated verdicts independently; a write failure cannot change the current decision."""
        if not verdicts:
            return
        try:
            with self._client.pipeline(transaction=False) as pipe:
                for key, flagged in zip(self._keys(tenant_id, tuple(verdicts)), verdicts.values(), strict=True):
                    pipe.set(key, b"1" if flagged else b"0", ex=self._ttl)
                pipe.execute()
        except (RedisError, RuntimeError) as error:
            error_type = type(error).__name__
            logger.warning("Moderation cache write failed. tenant_id=%s error_type=%s", tenant_id, error_type)
            span = trace.get_current_span()
            if span.is_recording():
                span.add_event("moderation.cache.error", attributes={"operation": "store", "error.type": error_type})
