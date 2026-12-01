"""Operator-owned OpenAI batch transport, RPM admission and Redis verdict storage for platform moderation."""

from __future__ import annotations

import hmac
import json
import logging
from collections.abc import Callable, Mapping, Sequence
from contextvars import copy_context
from functools import partial
from itertools import batched
from typing import TYPE_CHECKING, Protocol

import gevent
import httpx
from gevent.monkey import is_module_patched
from pydantic import BaseModel, StrictBool, ValidationError
from redis import RedisError

from core.helper.ssrf_proxy import MaxRetriesExceededError, ResponseLimitError, buffer_response
from core.tools.errors import ToolSSRFError
from extensions.ext_redis import RedisClientWrapper
from extensions.redis_names import serialize_redis_name
from services.hosted_moderation_service import HostedModerationCheckTimeoutError, HostedModerationUnavailableError

if TYPE_CHECKING:
    from libs.helper import RateLimiter
    from services.hosted_moderation_service import HostedModerationDeadline

logger = logging.getLogger(__name__)

_DEFAULT_OPENAI_BASE = "https://api.openai.com/v1"
_MODEL = "omni-moderation-latest"
_MAX_RESPONSE_BYTES = 256 * 1024
_CACHE_NAMESPACE = "hosted_moderation:v1"
_CACHE_READ_BATCH = 256


class ModerationHTTPClient(Protocol):
    """Send a protected request without redirects and with certificate verification."""

    def post(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        json: Mapping[str, object],
        timeout: httpx.Timeout,
        extensions: Mapping[str, object],
        follow_redirects: bool,
        ssl_verify: bool,
        max_retries: int,
        stream_response: bool,
    ) -> httpx.Response: ...


class _OpenAIFlag(BaseModel):
    flagged: StrictBool


class _OpenAIResponse(BaseModel):
    results: list[_OpenAIFlag]


def acquire_hosted_moderation_slot(limiter: RateLimiter, deadline: HostedModerationDeadline) -> None:
    """Consume one global RPM slot within the sending check's remaining time or raise without authorizing a POST.

    Only blocking Redis I/O leaves the caller; abandoned queued work and a late grant cannot start a request.
    """
    waiting = True

    def acquire_once() -> int | None:
        """Skip abandoned queries; otherwise return the Redis delay, or None if unavailable."""
        if not waiting or not deadline.remaining():
            return None
        try:
            return limiter.acquire_ms("global")
        except (RedisError, RuntimeError, ValueError):
            # The hub logs uncaught thread-pool exceptions, which may contain connection details.
            return None

    def acquire() -> bool:
        """Retry only if the advertised delay fits before the original cutoff."""
        cooperative = is_module_patched("socket")
        while deadline.remaining():
            if cooperative:
                delay_ms = acquire_once()
            else:
                try:
                    delay_ms = hub.threadpool.apply(acquire_once)
                except RuntimeError as error:
                    raise HostedModerationUnavailableError("Hosted moderation admission unavailable.") from error
            remaining = deadline.require_remaining()
            if delay_ms is None:
                raise HostedModerationUnavailableError("Hosted moderation RPM limiter unavailable.")
            if delay_ms == 0:
                return True
            delay = delay_ms / 1000
            if delay >= remaining:
                raise HostedModerationUnavailableError(
                    "Hosted moderation RPM slot unavailable before the check deadline."
                )
            gevent.sleep(delay)
        return False

    # Initialize the sending thread's hub before arming a relative timer from the shared deadline.
    hub = gevent.get_hub()
    try:
        if not gevent.with_timeout(deadline.require_remaining(), acquire, timeout_value=False):
            raise HostedModerationCheckTimeoutError()
    finally:
        waiting = False


def _wait_for_blocking_http(send: Callable[[], tuple[bool, ...]]) -> tuple[bool, ...]:
    """Borrow a hub thread under the inline caller's timer; send must check its budget before writing."""

    def capture_result() -> tuple[bool, ...] | Exception:
        try:
            return send()
        except Exception as error:
            # Return errors to the caller: the hub logs uncaught worker exceptions including their causes.
            return error

    try:
        result = gevent.get_hub().threadpool.apply(copy_context().run, (capture_result,))
    except RuntimeError as error:
        raise HostedModerationUnavailableError("Hosted moderation transport unavailable.") from error
    if isinstance(result, Exception):
        raise result
    return result


class OpenAIHostedModerationClient:
    """Classify a batch through an operator-selected OpenAI-compatible endpoint."""

    def __init__(
        self,
        *,
        http_client: ModerationHTTPClient,
        acquire_request: Callable[[HostedModerationDeadline], None],
        api_key: str,
        base_url: str | None,
        organization: str | None,
    ) -> None:
        """Bind a nonempty platform key and request admission without making Redis or HTTP requests."""
        if not api_key.strip():
            raise ValueError("A platform OpenAI key is required.")
        self._http_client = http_client
        self._acquire_request = acquire_request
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
        try:
            endpoint = httpx.URL(self._endpoint)
        except (httpx.InvalidURL, ValueError):
            raise HostedModerationUnavailableError("The hosted OpenAI moderation endpoint is invalid.") from None
        if endpoint.scheme != "https" or not endpoint.host or endpoint.userinfo or endpoint.query or endpoint.fragment:
            raise HostedModerationUnavailableError(
                "Hosted OpenAI moderation requires an HTTPS base URL without user info, query, or fragment."
            )

        deadline.require_remaining()
        self._acquire_request(deadline)
        waiting = True

        def time_left() -> float:
            """Refuse abandoned native work even if the enclosing caller cancelled before the check deadline."""
            if not waiting:
                raise HostedModerationCheckTimeoutError()
            return deadline.require_remaining()

        send = partial(self._send, str(endpoint), texts, time_left)
        cooperative = is_module_patched("socket")
        try:
            if in_batch_worker and not cooperative:
                return send()
            run = send if cooperative else partial(_wait_for_blocking_http, send)
            verdicts = gevent.with_timeout(time_left(), run, timeout_value=None)
            if verdicts is None:
                raise HostedModerationCheckTimeoutError()
            time_left()
            return verdicts
        finally:
            waiting = False

    def _send(self, endpoint: str, texts: Sequence[str], time_left: Callable[[], float]) -> tuple[bool, ...]:
        """Start one HTTPS POST only while time remains; bound I/O by the remaining time and close its body."""

        def check_write(event: str, _info: Mapping[str, object]) -> None:
            # A blocking pool checkout, DNS lookup or TLS handshake can finish after the caller has left.
            if event.endswith((".send_request_headers.started", ".send_request_body.started")):
                time_left()

        try:
            response = self._http_client.post(
                endpoint,
                headers=self._headers,
                json={"model": _MODEL, "input": list(texts)},
                timeout=httpx.Timeout(time_left()),
                extensions={"trace": check_write},
                follow_redirects=False,
                ssl_verify=True,
                max_retries=0,
                stream_response=True,
            )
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
        time_left()
        return tuple(result.flagged for result in parsed.results)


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
            logger.warning("Moderation cache read failed. tenant_id=%s error_type=%s", tenant_id, type(error).__name__)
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
            logger.warning("Moderation cache write failed. tenant_id=%s error_type=%s", tenant_id, type(error).__name__)
