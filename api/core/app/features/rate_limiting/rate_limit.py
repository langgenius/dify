import logging
import time
import uuid
from collections.abc import Callable, Generator, Mapping
from datetime import timedelta
from typing import Any, Protocol

from core.errors.error import AppInvokeQuotaExceededError, AppInvokeQuotaWaitTimeoutError
from extensions.ext_redis import redis_client

logger = logging.getLogger(__name__)


class RateLimitClock(Protocol):
    """Provide wall time and monotonic waiting primitives to rate limiting."""

    def time(self) -> float:
        """Return the current Unix timestamp."""
        ...

    def monotonic(self) -> float:
        """Return a monotonic clock value in seconds."""
        ...

    def sleep(self, seconds: float) -> None:
        """Wait for the requested duration."""
        ...


class _SystemRateLimitClock:
    """Delegate rate-limit timing to the system clock."""

    def time(self) -> float:
        """Return the current Unix timestamp."""
        return time.time()

    def monotonic(self) -> float:
        """Return a monotonic clock value in seconds."""
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        """Wait for the requested duration."""
        time.sleep(seconds)


class RateLimit:
    _MAX_ACTIVE_REQUESTS_KEY = "dify:rate_limit:{}:max_active_requests"
    _ACTIVE_REQUESTS_KEY = "dify:rate_limit:{}:active_requests"
    _UNLIMITED_REQUEST_ID = "unlimited_request_id"
    _REQUEST_MAX_ALIVE_TIME = 10 * 60  # 10 minutes
    _ACTIVE_REQUESTS_COUNT_FLUSH_INTERVAL = 5 * 60  # recalculate request_count from request_detail every 5 minutes
    _instance_dict: dict[str, "RateLimit"] = {}
    max_active_requests: int

    def __new__(cls, client_id: str, max_active_requests: int, clock: RateLimitClock | None = None):
        if client_id not in cls._instance_dict:
            instance = super().__new__(cls)
            cls._instance_dict[client_id] = instance
        return cls._instance_dict[client_id]

    def __init__(self, client_id: str, max_active_requests: int, clock: RateLimitClock | None = None):
        """Initialize this client's rate limit and optional clock.

        A supplied clock replaces the instance clock. If omitted, the first
        initialization uses the system clock and later singleton calls preserve
        the current clock.
        """
        if clock is not None:
            self._clock = clock
        elif not hasattr(self, "_clock"):
            self._clock = _SystemRateLimitClock()

        flush_cache = hasattr(self, "max_active_requests") and self.max_active_requests != max_active_requests
        self.max_active_requests = max_active_requests
        # Only flush here if this instance has already been fully initialized,
        # i.e. the Redis key attributes exist. Otherwise, rely on the flush at
        # the end of initialization below.
        if flush_cache and hasattr(self, "active_requests_key") and hasattr(self, "max_active_requests_key"):
            self.flush_cache(use_local_value=True)
        # must be called after max_active_requests is set
        if self.disabled():
            return
        if hasattr(self, "initialized"):
            return
        self.initialized = True
        self.client_id = client_id
        self.active_requests_key = self._ACTIVE_REQUESTS_KEY.format(client_id)
        self.max_active_requests_key = self._MAX_ACTIVE_REQUESTS_KEY.format(client_id)
        self.last_recalculate_time = float("-inf")
        self.flush_cache(use_local_value=True)

    def flush_cache(self, use_local_value=False):
        self.last_recalculate_time = self._clock.time()
        # flush max active requests
        if use_local_value or not redis_client.exists(self.max_active_requests_key):
            redis_client.setex(self.max_active_requests_key, timedelta(days=1), self.max_active_requests)
        else:
            self.max_active_requests = int(redis_client.get(self.max_active_requests_key).decode("utf-8"))
            redis_client.expire(self.max_active_requests_key, timedelta(days=1))
        if self.disabled():
            return
        # flush max active requests (in-transit request list)
        if not redis_client.exists(self.active_requests_key):
            return
        request_details = redis_client.hgetall(self.active_requests_key)
        redis_client.expire(self.active_requests_key, timedelta(days=1))
        timeout_requests = [
            k
            for k, v in request_details.items()
            if self._clock.time() - float(v.decode("utf-8")) > RateLimit._REQUEST_MAX_ALIVE_TIME
        ]
        if timeout_requests:
            redis_client.hdel(self.active_requests_key, *timeout_requests)

    def enter(self, request_id: str | None = None) -> str:
        if self.disabled():
            return RateLimit._UNLIMITED_REQUEST_ID
        if self._clock.time() - self.last_recalculate_time > RateLimit._ACTIVE_REQUESTS_COUNT_FLUSH_INTERVAL:
            self.flush_cache()
        if not request_id:
            request_id = RateLimit.gen_request_key()

        active_requests_count = redis_client.hlen(self.active_requests_key)
        if active_requests_count >= self.max_active_requests:
            raise AppInvokeQuotaExceededError(
                f"Too many requests. Please try again later. The current maximum concurrent requests allowed "
                f"for {self.client_id} is {self.max_active_requests}."
            )
        redis_client.hset(self.active_requests_key, request_id, str(self._clock.time()))
        return request_id

    def enter_with_wait(
        self,
        *,
        request_id: str | None = None,
        timeout_seconds: float,
        cancellation_check: Callable[[], None] | None = None,
        poll_interval_seconds: float = 0.5,
    ) -> str:
        """Wait for and acquire one app concurrency slot.

        Precondition: ``timeout_seconds`` is positive and ``poll_interval_seconds``
        is positive. ``cancellation_check`` may raise to interrupt the wait.
        Postcondition: success returns an entered request ID that the caller must
        release with :meth:`exit`; cancellation and timeout acquire no slot.
        """
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be greater than 0")
        if poll_interval_seconds <= 0:
            raise ValueError("poll_interval_seconds must be greater than 0")

        deadline = self._clock.monotonic() + timeout_seconds
        while True:
            if cancellation_check is not None:
                cancellation_check()
            try:
                return self.enter(request_id)
            except AppInvokeQuotaExceededError as error:
                remaining = deadline - self._clock.monotonic()
                if remaining <= 0:
                    raise AppInvokeQuotaWaitTimeoutError(
                        f"Timed out waiting for an app concurrency slot for {self.client_id}."
                    ) from error
                self._clock.sleep(min(poll_interval_seconds, remaining))

    def exit(self, request_id: str):
        if request_id == RateLimit._UNLIMITED_REQUEST_ID:
            return
        redis_client.hdel(self.active_requests_key, request_id)

    def disabled(self):
        return self.max_active_requests <= 0

    @staticmethod
    def gen_request_key() -> str:
        return str(uuid.uuid4())

    def generate(self, generator: Generator[str] | Mapping[str, Any], request_id: str):
        if isinstance(generator, Mapping):
            return generator
        else:
            return RateLimitGenerator(
                rate_limit=self,
                generator=generator,
                request_id=request_id,
            )


class RateLimitGenerator:
    def __init__(self, rate_limit: RateLimit, generator: Generator[str], request_id: str):
        self.rate_limit = rate_limit
        self.generator = generator
        self.request_id = request_id
        self.closed = False

    def __iter__(self):
        return self

    def __next__(self):
        if self.closed:
            raise StopIteration
        try:
            return next(self.generator)
        except Exception:
            self.close()
            raise

    def close(self):
        if not self.closed:
            self.closed = True
            self.rate_limit.exit(self.request_id)
            if self.generator is not None and hasattr(self.generator, "close"):
                self.generator.close()


class RateLimitLease:
    def __init__(self):
        self.items: list[tuple[RateLimit, str]] = []
        self.closed = False

    def add(self, rate_limit: RateLimit, request_id: str):
        if self.closed:
            rate_limit.exit(request_id)
            return
        self.items.append((rate_limit, request_id))

    def close(self):
        if self.closed:
            return
        self.closed = True
        for rate_limit, request_id in reversed(self.items):
            rate_limit.exit(request_id)

    def generate(self, generator: Generator[str] | Mapping[str, Any]):
        if isinstance(generator, Mapping):
            self.close()
            return generator
        return RateLimitLeaseGenerator(self, generator)


class RateLimitLeaseGenerator:
    def __init__(self, lease: RateLimitLease, generator: Generator[str]):
        self.lease = lease
        self.generator = generator
        self.closed = False

    def __iter__(self):
        return self

    def __next__(self):
        if self.closed:
            raise StopIteration
        try:
            return next(self.generator)
        except Exception:
            self.close()
            raise

    def close(self):
        if not self.closed:
            self.closed = True
            self.lease.close()
            if self.generator is not None and hasattr(self.generator, "close"):
                self.generator.close()
