"""Behavior shared by regular and sharded Pub/Sub subscriptions, checked for both."""

import itertools
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from libs.broadcast_channel.channel import BroadcastChannel as BroadcastChannelProtocol
from libs.broadcast_channel.channel import Subscription
from libs.broadcast_channel.exc import SubscriptionClosedError
from libs.broadcast_channel.redis import _subscription
from libs.broadcast_channel.redis.pubsub_channel import BroadcastChannel, _RedisSubscription
from libs.broadcast_channel.redis.sharded_channel import ShardedRedisBroadcastChannel, _RedisShardedSubscription
from libs.broadcast_channel.signals import SIG_CLOSE
from tests.helpers.unit.libs.broadcast_channel_redis_fakes import (
    GUARD_SECONDS,
    FakePubSub,
    FakePubSubRedis,
    PubSubServer,
    SignallingQueue,
    TimesOutOnceQueue,
    find_thread,
    run_in_thread,
)

TOPIC = "orders"
QUEUE_CAPACITY = 1024
# How long a forbidden extra command gets to show up. Correct code never sends it, whatever the timing.
SETTLE_SECONDS = 0.05


@dataclass(frozen=True)
class Variant:
    name: str
    channel_class: Callable[[FakePubSubRedis], BroadcastChannelProtocol]
    subscribe: str
    unsubscribe: str
    publish: str
    message: str

    @property
    def lifecycle(self) -> list[tuple[str, ...]]:
        """Commands of a subscription that was activated and closed exactly once."""
        return [(self.subscribe, TOPIC), (self.unsubscribe, TOPIC), ("close",)]

    @property
    def closed_message(self) -> str:
        return f"^The Redis {self.name} subscription is closed$"

    @property
    def listener_name(self) -> str:
        return f"redis-{self.name}-broadcast-{TOPIC}"


REGULAR = Variant("regular", BroadcastChannel, "subscribe", "unsubscribe", "publish", "message")
SHARDED = Variant("sharded", ShardedRedisBroadcastChannel, "ssubscribe", "sunsubscribe", "spublish", "smessage")


@dataclass(frozen=True)
class Connection:
    """A subscription to ``TOPIC`` that is not active yet, and the fake Redis behind it."""

    server: PubSubServer
    pubsub: FakePubSub
    subscription: _RedisSubscription | _RedisShardedSubscription
    publish: Callable[[bytes], None]


def _connect(variant: Variant, server: PubSubServer) -> Connection:
    topic = variant.channel_class(FakePubSubRedis(server)).topic(TOPIC)
    subscription = topic.subscribe()
    assert isinstance(subscription, _RedisSubscription | _RedisShardedSubscription)
    return Connection(server, server.connections[-1], subscription, topic.publish)


def _receive(subscription: Subscription) -> bytes | None:
    return subscription.receive(timeout=None)


def _iterate(subscription: Subscription) -> bytes | None:
    return next(iter(subscription))


@pytest.fixture(params=[REGULAR, SHARDED], ids=lambda variant: variant.name)
def variant(request: pytest.FixtureRequest) -> Variant:
    assert isinstance(request.param, Variant)
    return request.param


@pytest.fixture
def connection(variant: Variant) -> Connection:
    return _connect(variant, PubSubServer())


@pytest.fixture
def unacknowledged(variant: Variant) -> Connection:
    """A connection whose subscribe command is only acknowledged by the test."""
    return _connect(variant, PubSubServer(auto_acknowledge=False))


class TestActivation:
    def test_entering_waits_for_acknowledgement_before_starting_listener(
        self, unacknowledged: Connection, variant: Variant
    ) -> None:
        subscription, pubsub = unacknowledged.subscription, unacknowledged.pubsub
        entered = run_in_thread(subscription.__enter__)
        pubsub.wait_until_idle()

        assert not entered.done()
        assert variant.listener_name not in [thread.name for thread in threading.enumerate()]
        assert len(pubsub.reads) == 1
        assert pubsub.reads[0].ignore_subscribe_messages is False
        assert 1 < pubsub.reads[0].timeout <= 2

        pubsub.acknowledge()
        assert entered.result(GUARD_SECONDS) is subscription
        assert find_thread(variant.listener_name).daemon
        unacknowledged.publish(b"published right after entering")
        assert subscription.receive(timeout=GUARD_SECONDS) == b"published right after entering"
        subscription.close()

    def test_other_acknowledgements_are_ignored_and_early_data_is_kept(
        self, unacknowledged: Connection, variant: Variant
    ) -> None:
        subscription, pubsub = unacknowledged.subscription, unacknowledged.pubsub
        entered = run_in_thread(subscription.__enter__)
        pubsub.deliver(variant.subscribe, b"other-topic", 1)
        pubsub.time_out_read()
        pubsub.deliver(variant.message, TOPIC.encode(), b"early")
        pubsub.wait_until_idle()
        assert not entered.done()

        pubsub.acknowledge()
        entered.result(GUARD_SECONDS)
        assert subscription.receive(timeout=0) == b"early"
        assert [read.ignore_subscribe_messages for read in pubsub.reads[:4]] == [False] * 4
        subscription.close()

    @pytest.mark.parametrize("busy", [False, True], ids=["silent", "unrelated-traffic"])
    def test_missing_acknowledgement_times_out_and_releases_connection(
        self, unacknowledged: Connection, variant: Variant, busy: bool, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(_subscription, "_SUBSCRIPTION_ACK_TIMEOUT_SECONDS", 0.05)
        subscription, pubsub = unacknowledged.subscription, unacknowledged.pubsub
        stop = threading.Event()

        def send_unrelated_messages() -> None:
            while not stop.wait(0.005):
                pubsub.deliver(variant.subscribe, b"other-topic", 1)

        if busy:
            run_in_thread(send_unrelated_messages)
        started_at = time.monotonic()
        entered = run_in_thread(subscription.__enter__)
        try:
            with pytest.raises(
                TimeoutError,
                match=f"^Timed out waiting for Redis {variant.name} subscription acknowledgement for channel {TOPIC}$",
            ):
                entered.result(1)
            assert time.monotonic() - started_at < 0.5
        finally:
            stop.set()

        assert pubsub.commands == [(variant.subscribe, TOPIC), ("close",)]
        assert variant.listener_name not in [thread.name for thread in threading.enumerate()]
        assert subscription._pubsub is None
        assert subscription._listener_thread is None
        with pytest.raises(SubscriptionClosedError, match=variant.closed_message):
            subscription.receive()

    def test_failed_activation_reports_original_error_when_release_also_fails(
        self, connection: Connection, variant: Variant, caplog: pytest.LogCaptureFixture
    ) -> None:
        connection.pubsub.command_errors = {
            variant.subscribe: RedisConnectionError("subscribe failed"),
            "close": RedisConnectionError("close failed"),
        }

        with pytest.raises(RedisConnectionError, match="^subscribe failed$"):
            connection.subscription.receive()

        assert connection.pubsub.commands == [(variant.subscribe, TOPIC), ("close",)]
        assert caplog.messages == [
            f"Failed to close Redis {variant.name} PubSub after subscription activation failed, topic={TOPIC}"
        ]
        with pytest.raises(SubscriptionClosedError, match=variant.closed_message):
            connection.subscription.receive()

    def test_repeated_use_subscribes_once(self, connection: Connection, variant: Variant) -> None:
        with connection.subscription as subscription:
            iter(subscription)
            with subscription:
                assert subscription.receive(timeout=0) is None
                assert connection.pubsub.commands == [(variant.subscribe, TOPIC)]
                find_thread(variant.listener_name)

    @pytest.mark.parametrize("read", [_receive, _iterate], ids=["receive", "iterate"])
    def test_reading_activates_subscription_that_was_not_entered(
        self, connection: Connection, read: Callable[[Subscription], bytes | None]
    ) -> None:
        received = run_in_thread(lambda: read(connection.subscription))
        try:
            connection.pubsub.wait_until_idle()
            connection.publish(b"event")
            assert received.result(GUARD_SECONDS) == b"event"
        finally:
            connection.subscription.close()

    def test_concurrent_activation_subscribes_once(self, unacknowledged: Connection, variant: Variant) -> None:
        subscription, pubsub = unacknowledged.subscription, unacknowledged.pubsub
        first = run_in_thread(subscription.__enter__)
        pubsub.wait_until_idle()
        second = run_in_thread(subscription.__enter__)
        assert not pubsub.wait_for_command_count(2, SETTLE_SECONDS)

        pubsub.acknowledge()
        first.result(GUARD_SECONDS)
        second.result(GUARD_SECONDS)
        assert pubsub.commands == [(variant.subscribe, TOPIC)]
        find_thread(variant.listener_name)
        subscription.close()

    def test_released_connection_cannot_be_activated(
        self, connection: Connection, variant: Variant, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(connection.subscription, "_pubsub", None)

        with pytest.raises(
            SubscriptionClosedError, match=f"^The Redis {variant.name} subscription has been cleaned up$"
        ):
            connection.subscription.receive()
        connection.subscription.close()
        assert connection.pubsub.commands == []


class TestDelivery:
    @pytest.mark.parametrize("iterate", [False, True], ids=["receive", "iterate"])
    def test_messages_arrive_unchanged_and_in_order(self, connection: Connection, iterate: bool) -> None:
        payloads = [b"first", b"", "你好".encode(), b"\x00\xff" * 5000, b"last"]
        with connection.subscription as subscription:
            for payload in payloads:
                connection.publish(payload)

            if iterate:
                iterated = run_in_thread(lambda: list(itertools.islice(subscription, len(payloads))))
                assert iterated.result(GUARD_SECONDS) == payloads
            else:
                assert [subscription.receive(timeout=GUARD_SECONDS) for _ in payloads] == payloads
            assert subscription.receive(timeout=0.01) is None

    def test_receive_without_timeout_waits_for_message(
        self, connection: Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        messages = SignallingQueue[bytes](QUEUE_CAPACITY)
        monkeypatch.setattr(connection.subscription, "_queue", messages)
        with connection.subscription as subscription:
            received = run_in_thread(lambda: subscription.receive(timeout=None))
            assert messages.consumer_waiting.wait(GUARD_SECONDS)
            assert not received.done()

            connection.publish(b"event")
            assert received.result(GUARD_SECONDS) == b"event"

    def test_listener_survives_poll_timeouts(self, connection: Connection) -> None:
        with connection.subscription as subscription:
            connection.pubsub.time_out_read()
            connection.publish(b"event")
            assert subscription.receive(timeout=GUARD_SECONDS) == b"event"

    def test_iteration_continues_when_no_message_arrives_in_time(
        self, connection: Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        messages = TimesOutOnceQueue[bytes](QUEUE_CAPACITY)
        monkeypatch.setattr(connection.subscription, "_queue", messages)
        with connection.subscription as subscription:
            connection.publish(b"event")
            assert run_in_thread(lambda: next(iter(subscription))).result(GUARD_SECONDS) == b"event"
            assert messages.timed_out

    def test_unusable_messages_are_skipped(
        self, connection: Connection, variant: Variant, caplog: pytest.LogCaptureFixture
    ) -> None:
        other_message = SHARDED.message if variant is REGULAR else REGULAR.message
        channel = TOPIC.encode()
        with connection.subscription as subscription:
            connection.pubsub.deliver(variant.subscribe, channel, b"acknowledgement")
            connection.pubsub.deliver(other_message, channel, b"other kind of message")
            connection.pubsub.deliver(variant.message, b"other-topic", b"other topic")
            connection.pubsub.deliver(variant.message, None, b"no channel")
            connection.pubsub.deliver(variant.message, channel, "text")
            connection.pubsub.deliver(variant.message, TOPIC, b"text channel name")
            connection.publish(b"event")

            assert subscription.receive(timeout=GUARD_SECONDS) == b"text channel name"
            assert subscription.receive(timeout=GUARD_SECONDS) == b"event"

        assert [(record.levelno, record.getMessage()) for record in caplog.records] == [
            (logging.WARNING, f"Ignoring {variant.name} message from unexpected channel other-topic"),
            (logging.WARNING, f"Ignoring {variant.name} message from unexpected channel None"),
            (logging.ERROR, f"Received invalid data from {variant.name} channel {TOPIC}, type=<class 'str'>"),
        ]

    def test_slow_consumer_loses_oldest_messages(
        self, connection: Connection, variant: Variant, caplog: pytest.LogCaptureFixture
    ) -> None:
        payloads = [str(number).encode() for number in range(QUEUE_CAPACITY + 2)]
        with connection.subscription as subscription:
            connection.pubsub.wait_until_idle()
            caplog.set_level(logging.DEBUG, logger=_subscription.__name__)
            for payload in payloads:
                connection.publish(payload)
            connection.pubsub.wait_until_idle()

            assert caplog.messages == [
                f"Dropped message from Redis {variant.name} subscription, topic={TOPIC}, total_dropped={count}"
                for count in (1, 2)
            ]
            assert [subscription.receive(timeout=0) for _ in payloads[2:]] == payloads[2:]
            assert subscription.receive(timeout=0) is None

    def test_closing_one_subscription_does_not_affect_another(self, variant: Variant) -> None:
        server = PubSubServer()
        closing, staying = _connect(variant, server), _connect(variant, server)
        with staying.subscription as subscription:
            with closing.subscription:
                closing.publish(b"for both")
                assert closing.subscription.receive(timeout=GUARD_SECONDS) == b"for both"

            assert server.published[-1] == (variant.publish, TOPIC, SIG_CLOSE)
            staying.publish(b"after the other closed")
            received = run_in_thread(lambda: list(itertools.islice(subscription, 2)))
            assert received.result(GUARD_SECONDS) == [b"for both", b"after the other closed"]


class TestClose:
    def test_close_wakes_listener_and_releases_connection_once(self, connection: Connection, variant: Variant) -> None:
        with connection.subscription as subscription:
            connection.pubsub.wait_until_idle()
            listener = find_thread(variant.listener_name)

            subscription.close()

            assert not listener.is_alive()
            assert connection.pubsub.commands == variant.lifecycle
            assert subscription._pubsub is None
            assert subscription._listener_thread is None
            subscription.close()
        assert connection.pubsub.commands == variant.lifecycle
        assert connection.server.published == [(variant.publish, TOPIC, SIG_CLOSE)]

    def test_concurrent_close_releases_connection_once(self, connection: Connection, variant: Variant) -> None:
        subscription = connection.subscription
        subscription.__enter__()
        listener = find_thread(variant.listener_name)
        barrier = threading.Barrier(4)

        def close() -> None:
            barrier.wait(GUARD_SECONDS)
            subscription.close()

        for closed in [run_in_thread(close) for _ in range(barrier.parties)]:
            closed.result(GUARD_SECONDS)

        assert not listener.is_alive()
        assert connection.pubsub.commands == variant.lifecycle
        assert connection.server.published == [(variant.publish, TOPIC, SIG_CLOSE)]

    def test_close_waits_for_pending_activation(self, unacknowledged: Connection, variant: Variant) -> None:
        subscription, pubsub = unacknowledged.subscription, unacknowledged.pubsub
        entered = run_in_thread(subscription.__enter__)
        pubsub.wait_until_idle()
        closed = run_in_thread(subscription.close)
        assert not pubsub.wait_for_command_count(2, SETTLE_SECONDS)

        pubsub.acknowledge()
        entered.result(GUARD_SECONDS)
        closed.result(GUARD_SECONDS)
        assert pubsub.commands == variant.lifecycle

    def test_close_while_messages_keep_arriving(self, connection: Connection, variant: Variant) -> None:
        stop = threading.Event()

        def publish() -> None:
            while not stop.is_set():
                connection.publish(b"event")

        with connection.subscription as subscription:
            published = run_in_thread(publish)
            try:
                assert subscription.receive(timeout=GUARD_SECONDS) == b"event"
                listener = find_thread(variant.listener_name)
                subscription.close()
            finally:
                stop.set()
                published.result(GUARD_SECONDS)

        assert not listener.is_alive()
        assert connection.pubsub.commands == variant.lifecycle

    def test_close_wakes_blocked_receive(
        self, connection: Connection, variant: Variant, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        messages = SignallingQueue[bytes](QUEUE_CAPACITY)
        monkeypatch.setattr(connection.subscription, "_queue", messages)
        with connection.subscription as subscription:
            received = run_in_thread(lambda: subscription.receive(timeout=None))
            assert messages.consumer_waiting.wait(GUARD_SECONDS)
            subscription.close()

            with pytest.raises(SubscriptionClosedError, match=variant.closed_message):
                received.result(GUARD_SECONDS)

    def test_close_ends_blocked_iteration(self, connection: Connection, monkeypatch: pytest.MonkeyPatch) -> None:
        messages = SignallingQueue[bytes](QUEUE_CAPACITY)
        monkeypatch.setattr(connection.subscription, "_queue", messages)
        with connection.subscription as subscription:
            received = run_in_thread(lambda: list(subscription))
            assert messages.consumer_waiting.wait(GUARD_SECONDS)
            subscription.close()

            assert received.result(GUARD_SECONDS) == []

    def test_close_discards_unread_messages(self, connection: Connection) -> None:
        with connection.subscription as subscription:
            messages = iter(subscription)
            connection.publish(b"read")
            connection.publish(b"unread")
            assert run_in_thread(lambda: next(messages)).result(GUARD_SECONDS) == b"read"
            connection.pubsub.wait_until_idle()
            subscription.close()

            assert run_in_thread(lambda: list(messages)).result(GUARD_SECONDS) == []

    def test_message_arriving_after_close_is_not_queued(self, connection: Connection) -> None:
        connection.subscription.close()

        connection.subscription._enqueue_message(b"late")

        assert connection.subscription._queue.empty()

    def test_close_does_not_join_listener_that_never_started(
        self, connection: Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Joining a thread that was never started raises RuntimeError.
        monkeypatch.setattr(connection.subscription, "_listener_thread", threading.Thread())

        connection.subscription.close()

        assert connection.subscription._listener_thread is None
        assert connection.pubsub.commands == [("close",)]

    def test_closed_subscription_cannot_be_used(self, connection: Connection, variant: Variant) -> None:
        subscription = connection.subscription
        subscription.close()
        subscription.close()

        assert run_in_thread(lambda: list(subscription)).result(GUARD_SECONDS) == []
        with pytest.raises(SubscriptionClosedError, match=variant.closed_message):
            subscription.receive()
        with pytest.raises(SubscriptionClosedError, match=variant.closed_message):
            subscription.__enter__()
        # Never activated, so there is nothing to unsubscribe from and no listener to wake.
        assert connection.pubsub.commands == [("close",)]
        assert connection.server.published == []


class TestRedisFailures:
    def test_read_error_stops_listener_and_releases_connection(
        self, connection: Connection, variant: Variant, caplog: pytest.LogCaptureFixture
    ) -> None:
        with connection.subscription as subscription:
            listener = find_thread(variant.listener_name)
            connection.publish(b"before the error")
            connection.pubsub.fail_read(Exception("connection lost"))
            listener.join(GUARD_SECONDS)

            assert not listener.is_alive()
            assert connection.pubsub.commands == variant.lifecycle
            assert subscription.receive(timeout=0) == b"before the error"

        assert connection.pubsub.commands == variant.lifecycle
        assert caplog.messages == [
            f"Error getting message from Redis {variant.name} subscription, topic={TOPIC}: connection lost"
        ]

    def test_cleanup_error_is_logged(
        self, connection: Connection, variant: Variant, caplog: pytest.LogCaptureFixture
    ) -> None:
        connection.pubsub.command_errors = {"close": RedisConnectionError("close failed")}
        with connection.subscription:
            listener = find_thread(variant.listener_name)

        assert not listener.is_alive()
        assert caplog.messages == [
            f"Error during cleanup of Redis {variant.name} subscription, topic={TOPIC}: close failed"
        ]

    def test_close_event_error_does_not_prevent_release(
        self, connection: Connection, variant: Variant, caplog: pytest.LogCaptureFixture
    ) -> None:
        with connection.subscription:
            connection.pubsub.wait_until_idle()
            connection.server.publish_error = RedisConnectionError("publish failed")

        assert connection.pubsub.commands == variant.lifecycle
        assert caplog.messages == ["failed to publish close event"]

    def test_error_releasing_unused_connection_is_logged(
        self, connection: Connection, variant: Variant, caplog: pytest.LogCaptureFixture
    ) -> None:
        connection.pubsub.command_errors = {"close": RedisConnectionError("close failed")}

        connection.subscription.close()

        assert connection.pubsub.commands == [("close",)]
        assert caplog.messages == [f"Failed to close inactive Redis {variant.name} PubSub, topic={TOPIC}"]
