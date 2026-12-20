import threading
import time
from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from datetime import timedelta
from types import TracebackType
from typing import override
from unittest.mock import MagicMock

import pytest

from core.app.features.rate_limiting.rate_limit import RateLimit, RateLimitClock, RateLimitGenerator
from core.errors.error import AppInvokeQuotaExceededError, AppInvokeQuotaWaitTimeoutError


class FakeRateLimitClock(RateLimitClock):
    """Deterministic clock that advances monotonic time during sleeps."""

    def __init__(self, current_time: float, monotonic_time: float = 0.0) -> None:
        """Initialize wall and monotonic time values."""
        self.current_time = current_time
        self.current_monotonic_time = monotonic_time
        self.sleeps: list[float] = []

    def time(self) -> float:
        """Return the fixed Unix timestamp."""
        return self.current_time

    def monotonic(self) -> float:
        """Return the current simulated monotonic time."""
        return self.current_monotonic_time

    def sleep(self, seconds: float) -> None:
        """Record a sleep and advance simulated monotonic time."""
        self.sleeps.append(seconds)
        self.current_monotonic_time += seconds


class TestRateLimit:
    """Core rate limiting functionality tests."""

    def test_should_return_same_instance_for_same_client_id(self, redis_patch: MagicMock) -> None:
        """Test singleton behavior for same client ID."""
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
            }
        )

        rate_limit1 = RateLimit("client1", 5)
        rate_limit2 = RateLimit("client1", 10)  # Second instance with different limit

        assert rate_limit1 is rate_limit2
        # Current implementation: last constructor call overwrites max_active_requests
        # This reflects the actual behavior where __init__ always sets max_active_requests
        assert rate_limit1.max_active_requests == 10

    def test_should_create_different_instances_for_different_client_ids(self, redis_patch: MagicMock) -> None:
        """Test different instances for different client IDs."""
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
            }
        )

        rate_limit1 = RateLimit("client1", 5)
        rate_limit2 = RateLimit("client2", 10)

        assert rate_limit1 is not rate_limit2
        assert rate_limit1.client_id == "client1"
        assert rate_limit2.client_id == "client2"

    def test_should_initialize_with_valid_parameters(self, redis_patch: MagicMock) -> None:
        """Test normal initialization."""
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
            }
        )

        rate_limit = RateLimit("test_client", 5)

        assert rate_limit.client_id == "test_client"
        assert rate_limit.max_active_requests == 5
        assert hasattr(rate_limit, "initialized")
        redis_patch.setex.assert_called_once()

    def test_should_skip_initialization_if_disabled(self) -> None:
        """Test no initialization when rate limiting is disabled."""
        rate_limit = RateLimit("test_client", 0)

        assert rate_limit.disabled()
        assert not hasattr(rate_limit, "initialized")

    def test_should_flush_cache_when_reinitializing_existing_instance(self, redis_patch: MagicMock) -> None:
        """Test existing instance refreshes Redis cache on reinitialization."""
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
            }
        )

        RateLimit("client1", 5)
        redis_patch.reset_mock()

        RateLimit("client1", 10)

        redis_patch.setex.assert_called_once_with(
            "dify:rate_limit:client1:max_active_requests",
            timedelta(days=1),
            10,
        )

    def test_should_reinitialize_after_being_disabled(self, redis_patch: MagicMock) -> None:
        """Test disabled instance can be reinitialized and writes max_active_requests to Redis."""
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
            }
        )

        # First construct with max_active_requests = 0 (disabled), which should skip initialization.
        RateLimit("client1", 0)

        # Redis should not have been written to during disabled initialization.
        redis_patch.setex.assert_not_called()
        redis_patch.reset_mock()

        # Reinitialize with a positive max_active_requests value; this should not raise
        # and must write the max_active_requests key to Redis.
        RateLimit("client1", 10)

        redis_patch.setex.assert_called_once_with(
            "dify:rate_limit:client1:max_active_requests",
            timedelta(days=1),
            10,
        )

    def test_should_be_disabled_when_max_requests_is_zero_or_negative(self) -> None:
        """Test disabled state for zero or negative limits."""
        rate_limit_zero = RateLimit("client1", 0)
        rate_limit_negative = RateLimit("client2", -5)

        assert rate_limit_zero.disabled()
        assert rate_limit_negative.disabled()

    def test_should_set_redis_keys_on_first_flush(self, redis_patch: MagicMock) -> None:
        """Test Redis keys are set correctly on initial flush."""
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
            }
        )

        RateLimit("test_client", 5)

        expected_max_key = "dify:rate_limit:test_client:max_active_requests"
        redis_patch.setex.assert_called_with(expected_max_key, timedelta(days=1), 5)

    def test_should_sync_max_requests_from_redis_on_subsequent_flush(self, redis_patch: MagicMock) -> None:
        """Test max requests syncs from Redis when key exists."""
        redis_patch.configure_mock(
            **{
                "exists.return_value": True,
                "get.return_value": b"10",
                "expire.return_value": True,
            }
        )

        rate_limit = RateLimit("test_client", 5)
        rate_limit.flush_cache()

        assert rate_limit.max_active_requests == 10

    def test_should_clean_timeout_requests_from_active_list(self, redis_patch: MagicMock) -> None:
        """Test cleanup of timed-out requests."""
        clock = FakeRateLimitClock(1000.0)
        current_time = clock.time()

        # Setup mock Redis with timed-out requests
        timeout_requests = {
            b"req1": str(current_time - 700).encode(),  # 700 seconds ago (timeout)
            b"req2": str(current_time - 100).encode(),  # 100 seconds ago (active)
        }

        redis_patch.configure_mock(
            **{
                "exists.return_value": True,
                "get.return_value": b"5",
                "expire.return_value": True,
                "hgetall.return_value": timeout_requests,
                "hdel.return_value": 1,
            }
        )

        rate_limit = RateLimit("test_client", 5, clock=clock)
        redis_patch.reset_mock()  # Reset to avoid counting initialization calls
        rate_limit.flush_cache()

        # Verify timeout request was cleaned up
        redis_patch.hdel.assert_called_once()
        call_args = redis_patch.hdel.call_args[0]
        assert call_args[0] == "dify:rate_limit:test_client:active_requests"
        assert b"req1" in call_args  # Timeout request should be removed
        assert b"req2" not in call_args  # Active request should remain


class TestRateLimitEnterExit:
    """Rate limiting enter/exit logic tests."""

    def test_should_allow_request_within_limit(self, redis_patch: MagicMock) -> None:
        """Test allowing requests within the rate limit."""
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
                "hlen.return_value": 2,
                "hset.return_value": True,
            }
        )

        rate_limit = RateLimit("test_client", 5)
        request_id = rate_limit.enter()

        assert request_id != RateLimit._UNLIMITED_REQUEST_ID
        redis_patch.hset.assert_called_once()

    def test_should_generate_request_id_if_not_provided(self, redis_patch: MagicMock) -> None:
        """Test auto-generation of request ID."""
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
                "hlen.return_value": 0,
                "hset.return_value": True,
            }
        )

        rate_limit = RateLimit("test_client", 5)
        request_id = rate_limit.enter()

        assert len(request_id) == 36  # UUID format

    def test_should_use_provided_request_id(self, redis_patch: MagicMock) -> None:
        """Test using provided request ID."""
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
                "hlen.return_value": 0,
                "hset.return_value": True,
            }
        )

        rate_limit = RateLimit("test_client", 5)
        custom_id = "custom_request_123"
        request_id = rate_limit.enter(custom_id)

        assert request_id == custom_id

    def test_should_remove_request_on_exit(self, redis_patch: MagicMock) -> None:
        """Test request removal on exit."""
        redis_patch.configure_mock(
            **{
                "hdel.return_value": 1,
            }
        )

        rate_limit = RateLimit("test_client", 5)
        rate_limit.exit("test_request_id")

        redis_patch.hdel.assert_called_once_with("dify:rate_limit:test_client:active_requests", "test_request_id")

    def test_should_raise_quota_exceeded_when_at_limit(self, redis_patch: MagicMock) -> None:
        """Test quota exceeded error when at limit."""
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
                "hlen.return_value": 5,  # At limit
            }
        )

        rate_limit = RateLimit("test_client", 5)

        with pytest.raises(AppInvokeQuotaExceededError) as exc_info:
            rate_limit.enter()

        assert "Too many requests" in str(exc_info.value)
        assert "test_client" in str(exc_info.value)

    def test_should_allow_request_after_previous_exit(self, redis_patch: MagicMock) -> None:
        """Test allowing new request after previous exit."""
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
                "hlen.return_value": 4,  # Under limit after exit
                "hset.return_value": True,
                "hdel.return_value": 1,
            }
        )

        rate_limit = RateLimit("test_client", 5)

        request_id = rate_limit.enter()
        rate_limit.exit(request_id)

        new_request_id = rate_limit.enter()
        assert new_request_id is not None

    def test_should_flush_cache_when_interval_exceeded(self, redis_patch: MagicMock) -> None:
        """Test cache flush when time interval exceeded."""
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
                "hlen.return_value": 0,
            }
        )

        clock = FakeRateLimitClock(1000.0)
        rate_limit = RateLimit("test_client", 5, clock=clock)

        # Advance time beyond flush interval
        clock.current_time = 1400.0  # 400 seconds later
        redis_patch.reset_mock()

        rate_limit.enter()

        # Should have called setex again due to cache flush
        redis_patch.setex.assert_called()

    def test_should_return_unlimited_id_when_disabled(self) -> None:
        """Test unlimited ID return when rate limiting disabled."""
        rate_limit = RateLimit("test_client", 0)
        request_id = rate_limit.enter()

        assert request_id == RateLimit._UNLIMITED_REQUEST_ID

    def test_should_ignore_exit_for_unlimited_requests(self, redis_patch: MagicMock) -> None:
        """Test ignoring exit for unlimited requests."""
        rate_limit = RateLimit("test_client", 0)
        rate_limit.exit(RateLimit._UNLIMITED_REQUEST_ID)

        redis_patch.hdel.assert_not_called()

    def test_enter_with_wait_retries_until_a_slot_is_available(self, redis_patch: MagicMock) -> None:
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
                "hlen.side_effect": [1, 1, 0],
                "hset.return_value": True,
            }
        )
        clock = FakeRateLimitClock(current_time=1000.0)
        rate_limit = RateLimit("waiting-client", 1, clock=clock)

        request_id = rate_limit.enter_with_wait(
            request_id="evaluation-request",
            timeout_seconds=5,
            poll_interval_seconds=0.25,
        )

        assert request_id == "evaluation-request"
        assert clock.sleeps == [0.25, 0.25]
        redis_patch.hset.assert_called_once()

    def test_enter_with_wait_raises_after_the_deadline(self, redis_patch: MagicMock) -> None:
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
                "hlen.return_value": 1,
            }
        )
        clock = FakeRateLimitClock(current_time=1000.0, monotonic_time=10.0)
        rate_limit = RateLimit("timed-out-client", 1, clock=clock)

        with pytest.raises(AppInvokeQuotaWaitTimeoutError, match="timed-out-client"):
            rate_limit.enter_with_wait(timeout_seconds=0.5)

        assert clock.sleeps == [0.5]
        redis_patch.hset.assert_not_called()

    def test_enter_with_wait_observes_cancellation_before_acquiring(self, redis_patch: MagicMock) -> None:
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
            }
        )
        rate_limit = RateLimit("cancelled-client", 1)

        def cancel() -> None:
            raise RuntimeError("evaluation cancelled")

        with pytest.raises(RuntimeError, match="evaluation cancelled"):
            rate_limit.enter_with_wait(timeout_seconds=5, cancellation_check=cancel)

        redis_patch.hlen.assert_not_called()
        redis_patch.hset.assert_not_called()

    @pytest.mark.parametrize(
        ("timeout_seconds", "poll_interval_seconds", "expected_message"),
        [
            (0, 0.5, "timeout_seconds must be greater than 0"),
            (1, 0, "poll_interval_seconds must be greater than 0"),
        ],
    )
    def test_enter_with_wait_rejects_nonpositive_intervals(
        self,
        timeout_seconds: float,
        poll_interval_seconds: float,
        expected_message: str,
    ) -> None:
        rate_limit = RateLimit(f"invalid-wait-{expected_message}", 0)

        with pytest.raises(ValueError, match=expected_message):
            rate_limit.enter_with_wait(
                timeout_seconds=timeout_seconds,
                poll_interval_seconds=poll_interval_seconds,
            )


@dataclass
class _FakeStream(Generator[str]):
    iteration_error: BaseException = field(default_factory=StopIteration)
    close_error: BaseException | None = None
    calls: list[str] = field(default_factory=list)

    @override
    def send(self, value: None) -> str:
        raise self.iteration_error

    @override
    def throw(
        self,
        typ: type[BaseException] | BaseException,
        val: object = None,
        tb: TracebackType | None = None,
    ) -> str:
        if isinstance(typ, BaseException):
            raise typ
        raise typ(val)

    @override
    def close(self) -> None:
        self.calls.append("close")
        if self.close_error is not None:
            raise self.close_error


def _wrap_stream(
    monkeypatch: pytest.MonkeyPatch, source: _FakeStream, exit_error: BaseException | None
) -> RateLimitGenerator:
    limit = RateLimit("stream-cleanup", max_active_requests=0)

    def exit_request(request_id: str) -> None:
        source.calls.append(f"exit:{request_id}")
        if exit_error is not None:
            raise exit_error

    monkeypatch.setattr(limit, "exit", exit_request)
    return RateLimitGenerator(limit, source, "request")


class TestRateLimitGenerator:
    """Rate limit generator wrapper tests."""

    @pytest.mark.parametrize("failed_step", ["close", "exit"])
    def test_cleanup_attempts_both_steps_once(
        self, monkeypatch: pytest.MonkeyPatch, failed_step: str, caplog: pytest.LogCaptureFixture
    ) -> None:
        source = _FakeStream(close_error=RuntimeError("close failed") if failed_step == "close" else None)
        exit_error = ConnectionError("exit failed") if failed_step == "exit" else None
        stream = _wrap_stream(monkeypatch, source, exit_error)

        stream.close()
        stream.close()

        assert stream.closed
        assert source.calls == ["exit:request", "close"]
        if failed_step == "close":
            assert "close failed" in caplog.text
        else:
            assert "ConnectionError" in caplog.text
            assert "exit failed" not in caplog.text

    @pytest.mark.parametrize("cancelled_step", ["close", "exit"])
    def test_cancellation_during_cleanup_propagates(self, monkeypatch: pytest.MonkeyPatch, cancelled_step: str) -> None:
        cancellation = GeneratorExit()
        source = _FakeStream(close_error=cancellation if cancelled_step == "close" else None)
        stream = _wrap_stream(monkeypatch, source, cancellation if cancelled_step == "exit" else None)

        with pytest.raises(GeneratorExit) as raised:
            stream.close()

        assert raised.value is cancellation
        assert source.calls == ["exit:request", "close"]

    @pytest.mark.parametrize("error_type", [StopIteration, ValueError, GeneratorExit])
    def test_exit_failure_preserves_iteration_outcome(
        self, monkeypatch: pytest.MonkeyPatch, error_type: type[BaseException]
    ) -> None:
        original = error_type("stream ended")
        source = _FakeStream(iteration_error=original)
        stream = _wrap_stream(monkeypatch, source, ConnectionError("exit failed"))

        with pytest.raises(error_type) as raised:
            next(stream)

        assert raised.value is original
        assert stream.closed
        assert source.calls == ["exit:request", "close"]

    def test_should_wrap_generator_and_iterate_normally(
        self, redis_patch: MagicMock, sample_generator: Callable[[bool], Generator[str]]
    ) -> None:
        """Test normal generator iteration with rate limit wrapper."""
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
                "hdel.return_value": 1,
            }
        )

        rate_limit = RateLimit("test_client", 5)
        generator = sample_generator(False)
        request_id = "test_request"

        wrapped_gen = rate_limit.generate(generator, request_id)
        assert isinstance(wrapped_gen, RateLimitGenerator)
        result = list(wrapped_gen)

        assert result == ["item1", "item2", "item3"]
        redis_patch.hdel.assert_called_once_with("dify:rate_limit:test_client:active_requests", request_id)

    def test_should_handle_mapping_input_directly(self, sample_mapping: dict[str, str]) -> None:
        """Test direct return of mapping input."""
        rate_limit = RateLimit("test_client", 0)  # Disabled
        result = rate_limit.generate(sample_mapping, "test_request")

        assert result is sample_mapping

    def test_should_cleanup_on_exception_during_iteration(
        self, redis_patch: MagicMock, sample_generator: Callable[[bool], Generator[str]]
    ) -> None:
        """Test cleanup when exception occurs during iteration."""
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
                "hdel.return_value": 1,
            }
        )

        rate_limit = RateLimit("test_client", 5)
        generator = sample_generator(True)
        request_id = "test_request"

        wrapped_gen = rate_limit.generate(generator, request_id)
        assert isinstance(wrapped_gen, RateLimitGenerator)

        with pytest.raises(ValueError, match="Test error"):
            list(wrapped_gen)

        redis_patch.hdel.assert_called_once_with("dify:rate_limit:test_client:active_requests", request_id)

    def test_should_cleanup_on_explicit_close(
        self, redis_patch: MagicMock, sample_generator: Callable[[bool], Generator[str]]
    ) -> None:
        """Test cleanup on explicit generator close."""
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
                "hdel.return_value": 1,
            }
        )

        rate_limit = RateLimit("test_client", 5)
        generator = sample_generator(False)
        request_id = "test_request"

        wrapped_gen = rate_limit.generate(generator, request_id)
        assert isinstance(wrapped_gen, RateLimitGenerator)
        wrapped_gen.close()

        redis_patch.hdel.assert_called_once()

    def test_should_handle_generator_without_close_method(self, redis_patch: MagicMock) -> None:
        """Test handling generator without close method."""
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
                "hdel.return_value": 1,
            }
        )

        # Create a generator-like object without close method
        class SimpleGenerator:
            def __init__(self) -> None:
                self.items = ["test"]
                self.index = 0

            def __iter__(self) -> "SimpleGenerator":
                return self

            def __next__(self) -> str:
                if self.index >= len(self.items):
                    raise StopIteration
                item = self.items[self.index]
                self.index += 1
                return item

        rate_limit = RateLimit("test_client", 5)
        generator = SimpleGenerator()

        wrapped_gen = rate_limit.generate(generator, "test_request")  # pyrefly: ignore[bad-argument-type] - duck-typed iterator.
        wrapped_gen.close()  # pyrefly: ignore[missing-attribute] - generator without close.

        redis_patch.hdel.assert_called_once()

    def test_should_prevent_iteration_after_close(
        self, redis_patch: MagicMock, sample_generator: Callable[[bool], Generator[str]]
    ) -> None:
        """Test StopIteration after generator is closed."""
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
                "hdel.return_value": 1,
            }
        )

        rate_limit = RateLimit("test_client", 5)
        generator = sample_generator(False)

        wrapped_gen = rate_limit.generate(generator, "test_request")
        assert isinstance(wrapped_gen, RateLimitGenerator)
        wrapped_gen.close()

        with pytest.raises(StopIteration):
            next(wrapped_gen)


class TestRateLimitConcurrency:
    """Concurrent access safety tests."""

    def test_should_handle_concurrent_instance_creation(self, redis_patch: MagicMock) -> None:
        """Test thread-safe singleton instance creation."""
        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
            }
        )

        instances = []
        errors = []

        def create_instance() -> None:
            try:
                instance = RateLimit("concurrent_client", 5)
                instances.append(instance)
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=create_instance) for _ in range(10)]

        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0
        assert len({id(inst) for inst in instances}) == 1  # All same instance

    def test_should_handle_concurrent_enter_requests(self, redis_patch: MagicMock) -> None:
        """Test concurrent enter requests handling."""
        # Setup mock to simulate realistic Redis behavior
        request_count = 0

        def mock_hlen(key: str) -> int:
            nonlocal request_count
            return request_count

        def mock_hset(key: str, field: str, value: str) -> bool:
            nonlocal request_count
            request_count += 1
            return True

        redis_patch.configure_mock(
            **{
                "exists.return_value": False,
                "setex.return_value": True,
                "hlen.side_effect": mock_hlen,
                "hset.side_effect": mock_hset,
            }
        )

        rate_limit = RateLimit("concurrent_client", 3)
        results = []
        errors = []

        def try_enter() -> None:
            try:
                request_id = rate_limit.enter()
                results.append(request_id)
            except AppInvokeQuotaExceededError as e:
                errors.append(e)

        threads = [threading.Thread(target=try_enter) for _ in range(5)]

        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # Should have some successful requests and some quota exceeded
        assert len(results) + len(errors) == 5
        assert len(errors) > 0  # Some should be rejected

    def test_should_maintain_accurate_count_under_load(self, redis_patch: MagicMock) -> None:
        """Test accurate count maintenance under concurrent load."""
        clock = FakeRateLimitClock(1000.0)

        # Use real mock_redis fixture for better simulation
        self._configure_mock_redis(redis_patch)

        rate_limit = RateLimit("load_test_client", 10, clock=clock)
        active_requests = []

        def enter_and_exit() -> None:
            try:
                request_id = rate_limit.enter()
                active_requests.append(request_id)
                time.sleep(0.01)  # Simulate some work
                rate_limit.exit(request_id)
                active_requests.remove(request_id)
            except AppInvokeQuotaExceededError:
                pass  # Expected under load

        threads = [threading.Thread(target=enter_and_exit) for _ in range(20)]

        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # All requests should have been cleaned up
        assert len(active_requests) == 0

    def _configure_mock_redis(self, redis_patch: MagicMock) -> None:
        """Configure a thread-safe mock Redis for concurrency tests."""
        import threading

        lock = threading.Lock()
        hashes: dict[str, dict[str, bytes]] = {}

        def mock_hlen(key: str) -> int:
            with lock:
                return len(hashes.get(key, {}))

        def mock_hset(key: str, field: str, value: str) -> bool:
            with lock:
                if key not in hashes:
                    hashes[key] = {}
                hashes[key][field] = value.encode("utf-8")
                return True

        def mock_hdel(key: str, *fields: str) -> int:
            with lock:
                if key in hashes:
                    count = 0
                    for field in fields:
                        if field in hashes[key]:
                            del hashes[key][field]
                            count += 1
                    return count
                return 0

        redis_patch.exists.return_value = False
        redis_patch.setex.return_value = True
        redis_patch.hlen.side_effect = mock_hlen
        redis_patch.hset.side_effect = mock_hset
        redis_patch.hdel.side_effect = mock_hdel
