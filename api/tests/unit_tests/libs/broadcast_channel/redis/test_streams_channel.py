import abc
import itertools
import logging
import threading
import time
from collections.abc import Callable

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from libs.broadcast_channel.channel import Subscriber, Subscription, SupportsPreparedSubscription
from libs.broadcast_channel.exc import SubscriptionClosedError
from libs.broadcast_channel.redis.streams_channel import StreamsBroadcastChannel, StreamsTopic, _StreamsSubscription
from libs.broadcast_channel.signals import SIG_CLOSE
from tests.helpers.unit.libs.broadcast_channel_redis_fakes import (
    GUARD_SECONDS,
    FakeStreamsRedis,
    SignallingQueue,
    StreamRead,
    TimesOutOnceQueue,
    find_thread,
    run_in_thread,
)

KEY = "stream:orders"
LISTENER_NAME = f"redis-streams-sub-{KEY}"
CLOSED_MESSAGE = "^The Redis streams subscription is closed$"


def _topic(redis: FakeStreamsRedis) -> StreamsTopic:
    # The fake implements only the Redis commands the channel uses.
    return StreamsBroadcastChannel(redis).topic("orders")  # pyrefly: ignore[bad-argument-type]


def _prepare(topic: StreamsTopic) -> Subscription:
    subscriber = topic.as_subscriber()
    # Callers use this check to decide whether they can fix the boundary first.
    assert isinstance(subscriber, SupportsPreparedSubscription)
    return subscriber.prepare_subscription()


def _watch_queue(subscription: Subscription, monkeypatch: pytest.MonkeyPatch) -> SignallingQueue[object]:
    assert isinstance(subscription, _StreamsSubscription)
    messages = SignallingQueue[object]()
    monkeypatch.setattr(subscription, "_queue", messages)
    return messages


def _receive(subscription: Subscription) -> bytes | None:
    return subscription.receive(timeout=None)


def _iterate(subscription: Subscription) -> bytes | None:
    return next(iter(subscription))


@pytest.fixture
def redis() -> FakeStreamsRedis:
    return FakeStreamsRedis()


@pytest.fixture
def topic(redis: FakeStreamsRedis) -> StreamsTopic:
    return _topic(redis)


def test_prepared_subscription_capability_requires_implementation() -> None:
    assert issubclass(SupportsPreparedSubscription, abc.ABC)
    assert Subscriber in SupportsPreparedSubscription.__mro__
    assert SupportsPreparedSubscription.__abstractmethods__ == {"prepare_subscription", "subscribe"}


def test_only_the_subscriber_view_supports_preparation(topic: StreamsTopic) -> None:
    subscriber = topic.as_subscriber()

    assert subscriber is not topic
    assert isinstance(subscriber, SupportsPreparedSubscription)
    assert not isinstance(topic, SupportsPreparedSubscription)


class TestPublish:
    def test_appends_to_bounded_stream_and_renews_retention(self, redis: FakeStreamsRedis, topic: StreamsTopic) -> None:
        assert topic.as_producer() is topic
        topic.publish(b"first")
        topic.publish(b"second")

        assert redis.added == [(KEY, {b"data": b"first"}, 5000), (KEY, {b"data": b"second"}, 5000)]
        assert redis.expirations == [(KEY, 600), (KEY, 600)]

    @pytest.mark.parametrize(
        ("retention_seconds", "expirations"), [(1, [(KEY, 1)]), (0, []), (-5, [])], ids=["on", "off", "negative"]
    )
    def test_configured_retention(
        self, redis: FakeStreamsRedis, retention_seconds: int, expirations: list[tuple[str, int]]
    ) -> None:
        channel = StreamsBroadcastChannel(redis, retention_seconds=retention_seconds)  # pyrefly: ignore[bad-argument-type]
        channel.topic("orders").publish(b"event")

        assert redis.expirations == expirations

    def test_retention_error_does_not_fail_publish(
        self, redis: FakeStreamsRedis, topic: StreamsTopic, caplog: pytest.LogCaptureFixture
    ) -> None:
        redis.command_errors["expire"] = RuntimeError("expire failed")

        topic.publish(b"event")

        assert [fields for _, fields in redis.entries[KEY]] == [{b"data": b"event"}]
        assert caplog.messages == [f"Failed to set expire for stream key {KEY}: expire failed"]

    def test_key_prefix_applies_to_every_command(
        self, redis: FakeStreamsRedis, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(REDIS_KEY_PREFIX="enterprise-a")
        topic = _topic(redis)

        with _prepare(topic) as subscription:
            topic.publish(b"event")
            assert subscription.receive(timeout=GUARD_SECONDS) == b"event"

        key = f"enterprise-a:{KEY}"
        assert list(redis.entries) == [key]
        assert {expired for expired, _ in redis.expirations} == {key}
        assert redis.boundary_reads == [(key, 1)]
        assert {read.key for read in redis.reads} == {key}


class TestDeliveryBoundary:
    def test_subscription_only_receives_later_messages(self, redis: FakeStreamsRedis, topic: StreamsTopic) -> None:
        """Replaying old events made clients reconnect in a loop (#34030)."""
        topic.publish(b"before")
        with topic.subscribe() as subscription:
            redis.wait_until_idle()
            assert redis.reads == [StreamRead(KEY, "$", block=1000, count=100)]
            assert redis.boundary_reads == []

            topic.publish(b"first")
            topic.publish(b"second")
            assert [subscription.receive(timeout=GUARD_SECONDS) for _ in range(2)] == [b"first", b"second"]
            assert subscription.receive(timeout=0.01) is None

    @pytest.mark.parametrize("earlier", [[], [b"older", b"old"]], ids=["empty-stream", "existing-entries"])
    def test_prepared_subscription_receives_everything_after_preparation(
        self, redis: FakeStreamsRedis, topic: StreamsTopic, earlier: list[bytes]
    ) -> None:
        """Events published before the listener ran used to be lost (#40964)."""
        for payload in earlier:
            topic.publish(payload)

        subscription = _prepare(topic)
        assert redis.boundary_reads == [(KEY, 1)]
        assert redis.reads == []
        assert LISTENER_NAME not in [thread.name for thread in threading.enumerate()]
        topic.publish(b"before entering")
        with subscription:
            topic.publish(b"after entering")
            received = run_in_thread(lambda: list(itertools.islice(subscription, 2)))
            assert received.result(GUARD_SECONDS) == [b"before entering", b"after entering"]
            assert subscription.receive(timeout=0.01) is None
        assert redis.boundary_reads == [(KEY, 1)]

    def test_boundary_error_reaches_caller(self, redis: FakeStreamsRedis, topic: StreamsTopic) -> None:
        redis.command_errors["xrevrange"] = RedisConnectionError("xrevrange failed")

        with pytest.raises(RedisConnectionError, match="^xrevrange failed$"):
            _prepare(topic)


class TestDelivery:
    def test_repeated_use_starts_one_listener(self, redis: FakeStreamsRedis, topic: StreamsTopic) -> None:
        with topic.subscribe() as subscription:
            redis.wait_until_idle()
            with subscription:
                assert subscription.receive(timeout=0.01) is None
                assert find_thread(LISTENER_NAME).daemon
                assert len(redis.reads) == 1

    @pytest.mark.parametrize("read", [_receive, _iterate], ids=["receive", "iterate"])
    def test_reading_starts_subscription_that_was_not_entered(
        self, topic: StreamsTopic, read: Callable[[Subscription], bytes | None]
    ) -> None:
        """The Dify Builder progress stream reads a prepared subscription without entering it."""
        subscription = _prepare(topic)
        topic.publish(b"event")
        try:
            assert run_in_thread(lambda: read(subscription)).result(GUARD_SECONDS) == b"event"
        finally:
            subscription.close()

    def test_close_signal_does_not_hide_next_event_of_same_read(
        self, redis: FakeStreamsRedis, topic: StreamsTopic
    ) -> None:
        subscription = _prepare(topic)
        redis.xadd(KEY, {b"data": SIG_CLOSE})
        topic.publish(b"event")
        with subscription:
            assert subscription.receive(timeout=GUARD_SECONDS) == b"event"
            assert subscription.receive(timeout=0.01) is None

    def test_unusable_entries_are_skipped(self, redis: FakeStreamsRedis, topic: StreamsTopic) -> None:
        with _prepare(topic) as subscription:
            redis.xadd(KEY, {b"data": "text"})
            redis.xadd(KEY, {b"data": bytearray(b"bytearray")})
            redis.xadd(KEY, [(b"data", b"not a dict")])
            redis.xadd(KEY, {b"other": b"no payload"})
            redis.xadd(KEY, {b"data": 1})
            redis.xadd(KEY, {b"data": b""})
            assert [subscription.receive(timeout=GUARD_SECONDS) for _ in range(3)] == [b"text", b"bytearray", b""]

            last_id = redis.xadd(KEY, {b"other": b"no payload"})
            redis.wait_until_idle()
            assert subscription.receive(timeout=0) is None
            # The skipped entry was consumed; reading it again would spin forever.
            assert redis.reads[-1].last_id == last_id

    def test_listener_survives_poll_timeouts(self, redis: FakeStreamsRedis, topic: StreamsTopic) -> None:
        with _prepare(topic) as subscription:
            redis.wait_until_idle()
            redis.time_out_read()
            # A waiting entry would be returned before the empty read, so let that one finish first.
            redis.wait_until_idle()
            assert len(redis.reads) == 2
            topic.publish(b"event")
            assert subscription.receive(timeout=GUARD_SECONDS) == b"event"

    def test_iteration_continues_when_no_message_arrives_in_time(
        self, topic: StreamsTopic, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        subscription = _prepare(topic)
        messages = TimesOutOnceQueue[object]()
        monkeypatch.setattr(subscription, "_queue", messages)
        with subscription:
            topic.publish(b"event")
            assert run_in_thread(lambda: next(iter(subscription))).result(GUARD_SECONDS) == b"event"
            assert messages.timed_out

    def test_receive_without_timeout_waits_for_message(
        self, topic: StreamsTopic, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        subscription = _prepare(topic)
        messages = _watch_queue(subscription, monkeypatch)
        with subscription:
            received = run_in_thread(lambda: subscription.receive(timeout=None))
            assert messages.consumer_waiting.wait(GUARD_SECONDS)
            assert not received.done()

            topic.publish(b"event")
            assert received.result(GUARD_SECONDS) == b"event"

    def test_closing_one_subscription_does_not_affect_another(
        self, redis: FakeStreamsRedis, topic: StreamsTopic
    ) -> None:
        with _prepare(topic) as staying:
            with _prepare(topic) as closing:
                redis.wait_until_idle(readers=2)
                topic.publish(b"for both")
                assert closing.receive(timeout=GUARD_SECONDS) == b"for both"

            assert redis.entries[KEY][-1][1] == {b"data": SIG_CLOSE}
            topic.publish(b"after the other closed")
            received = run_in_thread(lambda: list(itertools.islice(staying, 2)))
            assert received.result(GUARD_SECONDS) == [b"for both", b"after the other closed"]


class TestClose:
    def test_close_wakes_listener_once(self, redis: FakeStreamsRedis, topic: StreamsTopic) -> None:
        with topic.subscribe() as subscription:
            redis.wait_until_idle()
            listener = find_thread(LISTENER_NAME)

            started = time.monotonic()
            subscription.close()
            elapsed = time.monotonic() - started

            # The close signal wakes the listener, so closing does not wait for its poll window.
            assert elapsed < 0.5
            assert not listener.is_alive()
            subscription.close()
        assert [fields for _, fields in redis.entries[KEY]] == [{b"data": SIG_CLOSE}]

    def test_concurrent_close_signals_once(self, redis: FakeStreamsRedis, topic: StreamsTopic) -> None:
        subscription = topic.subscribe()
        subscription.__enter__()
        redis.wait_until_idle()
        listener = find_thread(LISTENER_NAME)
        barrier = threading.Barrier(4)

        def close() -> None:
            barrier.wait(GUARD_SECONDS)
            subscription.close()

        for closed in [run_in_thread(close) for _ in range(barrier.parties)]:
            closed.result(GUARD_SECONDS)

        assert not listener.is_alive()
        assert [fields for _, fields in redis.entries[KEY]] == [{b"data": SIG_CLOSE}]

    def test_close_wakes_blocked_receive(self, topic: StreamsTopic, monkeypatch: pytest.MonkeyPatch) -> None:
        subscription = _prepare(topic)
        messages = _watch_queue(subscription, monkeypatch)
        with subscription:
            received = run_in_thread(lambda: subscription.receive(timeout=None))
            assert messages.consumer_waiting.wait(GUARD_SECONDS)
            subscription.close()

            with pytest.raises(SubscriptionClosedError, match=CLOSED_MESSAGE):
                received.result(GUARD_SECONDS)

    def test_close_ends_blocked_iteration(self, topic: StreamsTopic, monkeypatch: pytest.MonkeyPatch) -> None:
        subscription = _prepare(topic)
        messages = _watch_queue(subscription, monkeypatch)
        with subscription:
            received = run_in_thread(lambda: list(subscription))
            assert messages.consumer_waiting.wait(GUARD_SECONDS)
            subscription.close()

            assert received.result(GUARD_SECONDS) == []

    def test_close_discards_unread_messages(self, redis: FakeStreamsRedis, topic: StreamsTopic) -> None:
        with _prepare(topic) as subscription:
            messages = iter(subscription)
            topic.publish(b"read")
            topic.publish(b"unread")
            assert run_in_thread(lambda: next(messages)).result(GUARD_SECONDS) == b"read"
            redis.wait_until_idle()
            subscription.close()

            assert run_in_thread(lambda: list(messages)).result(GUARD_SECONDS) == []

    def test_unused_subscription_closes_without_signal(self, redis: FakeStreamsRedis, topic: StreamsTopic) -> None:
        subscription = topic.subscribe()
        assert isinstance(subscription, _StreamsSubscription)
        subscription.close()

        with pytest.raises(SubscriptionClosedError, match=CLOSED_MESSAGE):
            subscription.receive()
        assert run_in_thread(lambda: list(subscription)).result(GUARD_SECONDS) == []
        assert subscription._listener is None
        assert redis.added == []
        assert redis.reads == []

    def test_close_signal_error_is_logged(
        self, redis: FakeStreamsRedis, topic: StreamsTopic, caplog: pytest.LogCaptureFixture
    ) -> None:
        with topic.subscribe():
            redis.wait_until_idle()
            listener = find_thread(LISTENER_NAME)
            redis.command_errors["xadd"] = RedisConnectionError("xadd failed")

        assert not listener.is_alive()
        assert [(record.levelno, record.getMessage()) for record in caplog.records] == [
            (logging.ERROR, "failed to publish close event")
        ]

    def test_read_error_closes_subscription(
        self, redis: FakeStreamsRedis, topic: StreamsTopic, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        unhandled: list[tuple[threading.Thread | None, BaseException | None]] = []
        monkeypatch.setattr(threading, "excepthook", lambda args: unhandled.append((args.thread, args.exc_value)))
        error = RedisConnectionError("connection lost")
        subscription = _prepare(topic)
        messages = _watch_queue(subscription, monkeypatch)
        with subscription:
            listener = find_thread(LISTENER_NAME)
            received = run_in_thread(lambda: subscription.receive(timeout=None))
            assert messages.consumer_waiting.wait(GUARD_SECONDS)
            redis.fail_read(error)

            with pytest.raises(SubscriptionClosedError, match=CLOSED_MESSAGE):
                received.result(GUARD_SECONDS)
            listener.join(GUARD_SECONDS)
            with pytest.raises(SubscriptionClosedError, match=CLOSED_MESSAGE):
                subscription.receive()

        assert unhandled == [(listener, error)]
        # The listener is already gone, so closing must not add a signal to the stream.
        assert redis.added == []
