"""
Comprehensive unit tests for Redis broadcast channel implementation.

This test suite covers all aspects of the Redis broadcast channel including:
- Basic functionality and contract compliance
- Error handling and edge cases
- Thread safety and concurrency
- Resource management and cleanup
- Performance and reliability scenarios
"""

from __future__ import annotations

import dataclasses
import itertools
import queue
import threading
import time
from collections import deque
from collections.abc import Callable, Generator, Sequence
from enum import StrEnum
from typing import TYPE_CHECKING, override

import pytest
from redis import Redis, RedisCluster
from redis.client import PubSub
from redis.cluster import ClusterNode
from redis.typing import ChannelT, EncodableT

from libs.broadcast_channel.exc import SubscriptionClosedError
from libs.broadcast_channel.redis.pubsub_channel import (
    BroadcastChannel as RedisBroadcastChannel,
)
from libs.broadcast_channel.redis.pubsub_channel import Topic, _RedisSubscription
from libs.broadcast_channel.redis.sharded_channel import (
    ShardedRedisBroadcastChannel,
    ShardedTopic,
    _RedisShardedSubscription,
)
from libs.broadcast_channel.signals import SIG_CLOSE

type _PubSubMessage = dict[str, str | bytes | int]
type _SubscriptionClass = type[_RedisSubscription | _RedisShardedSubscription]
type _RedisSubscriptionInstance = _RedisSubscription | _RedisShardedSubscription


if TYPE_CHECKING:
    _RedisBase = Redis[bytes]
    _RedisClusterBase = RedisCluster[bytes]
else:
    _RedisBase = Redis
    _RedisClusterBase = RedisCluster


class _SubscriptionKind(StrEnum):
    """Supported Redis Pub/Sub subscription variants."""

    REGULAR = "regular"
    SHARDED = "sharded"


@dataclasses.dataclass(frozen=True)
class _SubscriptionParams:
    """Parameterized fixture payload for common Redis subscription tests."""

    subscription_type: _SubscriptionKind
    subscription_class: _SubscriptionClass


@dataclasses.dataclass(frozen=True)
class _GetMessageCall:
    """Recorded invocation of ``PubSub.get_message`` or ``get_sharded_message``."""

    ignore_subscribe_messages: bool
    timeout: float
    target_node: ClusterNode | None = None


class _RecordingPubSub(PubSub):
    """Typed recording PubSub double with configurable ack, scripted, or fixed replies.

    Invariant: never touches a real Redis connection pool; ``reset()`` is a no-op so
    garbage collection never dereferences uninitialized parent state.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.subscribe_calls: list[tuple[ChannelT, ...]] = []
        self.unsubscribe_calls: list[tuple[ChannelT, ...]] = []
        self.ssubscribe_calls: list[tuple[ChannelT, ...]] = []
        self.sunsubscribe_calls: list[tuple[ChannelT, ...]] = []
        self.close_calls = 0
        self.get_message_calls: list[_GetMessageCall] = []
        self.get_sharded_message_calls: list[_GetMessageCall] = []
        self._ack_pending = False
        self._ack_topic = ""
        self._ack_sharded = False
        self._steady_message: _PubSubMessage | None = None
        self._scripted_active = False
        self._scripted_responses: deque[_PubSubMessage | BaseException | None] = deque()
        self._on_scripted_exhausted: Callable[[], None] | None = None

    def configure_ack(self, topic: str, *, sharded: bool = False) -> None:
        """Emit one subscription acknowledgement for ``topic`` before steady-state replies."""
        with self._lock:
            self._ack_pending = True
            self._ack_topic = topic
            self._ack_sharded = sharded
            self._steady_message = None
            self._scripted_active = False
            self._scripted_responses.clear()
            self._on_scripted_exhausted = None

    def set_steady_message(self, message: _PubSubMessage | None) -> None:
        """Configure the message returned after any pending subscription acknowledgement."""
        with self._lock:
            self._steady_message = message

    def set_fixed_response(self, message: _PubSubMessage | None) -> None:
        """Disable acknowledgement/scripted queues and always return ``message``."""
        with self._lock:
            self._ack_pending = False
            self._scripted_active = False
            self._scripted_responses.clear()
            self._on_scripted_exhausted = None
            self._steady_message = message

    def set_scripted_responses(
        self,
        responses: Sequence[_PubSubMessage | BaseException | None],
        *,
        on_exhausted: Callable[[], None] | None = None,
    ) -> None:
        """Return or raise each item in ``responses`` in order, then invoke ``on_exhausted`` and return ``None``."""
        with self._lock:
            self._ack_pending = False
            self._scripted_active = True
            self._scripted_responses = deque(responses)
            self._on_scripted_exhausted = on_exhausted

    def _next_reply(self) -> _PubSubMessage | None:
        on_exhausted: Callable[[], None] | None = None
        with self._lock:
            if self._scripted_active:
                if not self._scripted_responses:
                    on_exhausted = self._on_scripted_exhausted
                else:
                    item = self._scripted_responses.popleft()
                    if isinstance(item, BaseException):
                        raise item
                    return item
            elif self._ack_pending:
                self._ack_pending = False
                return {
                    "type": "ssubscribe" if self._ack_sharded else "subscribe",
                    "channel": self._ack_topic.encode(),
                    "data": 1,
                }
            else:
                return self._steady_message
        if on_exhausted is not None:
            on_exhausted()
        return None

    @override
    def subscribe(self, *args: ChannelT, **kwargs: Callable[[_PubSubMessage], None]) -> None:
        del kwargs
        with self._lock:
            self.subscribe_calls.append(args)

    @override
    def unsubscribe(self, *args: ChannelT) -> None:
        with self._lock:
            self.unsubscribe_calls.append(args)

    def ssubscribe(self, *args: ChannelT, **kwargs: Callable[[_PubSubMessage], None]) -> None:
        del kwargs
        with self._lock:
            self.ssubscribe_calls.append(args)

    def sunsubscribe(self, *args: ChannelT) -> None:
        with self._lock:
            self.sunsubscribe_calls.append(args)

    @override
    def get_message(
        self,
        ignore_subscribe_messages: bool = False,
        timeout: float = 0.0,
    ) -> _PubSubMessage | None:
        with self._lock:
            self.get_message_calls.append(
                _GetMessageCall(ignore_subscribe_messages=ignore_subscribe_messages, timeout=timeout)
            )
        return self._next_reply()

    def get_sharded_message(
        self,
        ignore_subscribe_messages: bool = False,
        timeout: float = 0.0,
        target_node: ClusterNode | None = None,
    ) -> _PubSubMessage | None:
        with self._lock:
            self.get_sharded_message_calls.append(
                _GetMessageCall(
                    ignore_subscribe_messages=ignore_subscribe_messages,
                    timeout=timeout,
                    target_node=target_node,
                )
            )
        return self._next_reply()

    @override
    def close(self) -> None:
        with self._lock:
            self.close_calls += 1

    @override
    def reset(self) -> None:
        return None


class _RecordingRedisClient(_RedisBase):
    """Typed recording Redis client double matching ``isinstance(..., Redis)``."""

    def __init__(self, pubsub_instance: _RecordingPubSub | None = None) -> None:
        self._lock = threading.Lock()
        self.pubsub_instance = pubsub_instance if pubsub_instance is not None else _RecordingPubSub()
        self.publish_calls: list[tuple[ChannelT, EncodableT]] = []
        self.spublish_calls: list[tuple[ChannelT, EncodableT]] = []
        self.pubsub_calls = 0

    @override
    def publish(self, channel: ChannelT, message: EncodableT, **kwargs: object) -> int:
        del kwargs
        with self._lock:
            self.publish_calls.append((channel, message))
        return 1

    def spublish(self, shard_channel: ChannelT, message: EncodableT) -> int:
        with self._lock:
            self.spublish_calls.append((shard_channel, message))
        return 1

    @override
    def pubsub(self, *, shard_hint: str | None = None, ignore_subscribe_messages: bool = False) -> _RecordingPubSub:
        del shard_hint, ignore_subscribe_messages
        with self._lock:
            self.pubsub_calls += 1
        return self.pubsub_instance

    @override
    def close(self) -> None:
        return None


class _RecordingRedisClusterClient(_RedisClusterBase):
    """Typed recording RedisCluster client double matching ``isinstance(..., RedisCluster)``."""

    def __init__(self, target_node: ClusterNode, pubsub_instance: _RecordingPubSub | None = None) -> None:
        self._lock = threading.Lock()
        self._target_node = target_node
        self.pubsub_instance = pubsub_instance if pubsub_instance is not None else _RecordingPubSub()
        self.node_lookup_calls: list[tuple[EncodableT, bool]] = []
        self.publish_calls: list[tuple[ChannelT, EncodableT]] = []
        self.spublish_calls: list[tuple[ChannelT, EncodableT]] = []

    @override
    def get_node_from_key(self, key: EncodableT, replica: bool = False) -> ClusterNode | None:
        with self._lock:
            self.node_lookup_calls.append((key, replica))
        return self._target_node

    @override
    def publish(self, channel: ChannelT, message: EncodableT, **kwargs: object) -> int:
        del kwargs
        with self._lock:
            self.publish_calls.append((channel, message))
        return 1

    def spublish(self, shard_channel: ChannelT, message: EncodableT) -> int:
        with self._lock:
            self.spublish_calls.append((shard_channel, message))
        return 1

    @override
    def pubsub(
        self,
        node: ClusterNode | None = None,
        host: str | None = None,
        port: int | None = None,
        **kwargs: object,
    ) -> _RecordingPubSub:
        del node, host, port, kwargs
        return self.pubsub_instance

    @override
    def close(self) -> None:
        return None


class TestBroadcastChannel:
    """Test cases for the main BroadcastChannel class."""

    @pytest.fixture
    def redis_client(self) -> _RecordingRedisClient:
        """Create a recording Redis client for testing."""
        return _RecordingRedisClient()

    @pytest.fixture
    def broadcast_channel(self, redis_client: _RecordingRedisClient) -> RedisBroadcastChannel:
        """Create a BroadcastChannel instance with recording Redis client (regular)."""
        return RedisBroadcastChannel(redis_client)

    @pytest.fixture
    def sharded_broadcast_channel(self, redis_client: _RecordingRedisClient) -> ShardedRedisBroadcastChannel:
        """Create a ShardedRedisBroadcastChannel instance with recording Redis client."""
        return ShardedRedisBroadcastChannel(redis_client)

    def test_topic_creation(
        self, broadcast_channel: RedisBroadcastChannel, redis_client: _RecordingRedisClient
    ) -> None:
        """Test that topic() method returns a Topic instance with correct parameters."""
        topic_name = "test-topic"
        topic = broadcast_channel.topic(topic_name)

        assert isinstance(topic, Topic)
        assert topic._client is redis_client
        assert topic._topic == topic_name

    def test_topic_isolation(self, broadcast_channel: RedisBroadcastChannel) -> None:
        """Test that different topic names create isolated Topic instances."""
        topic1 = broadcast_channel.topic("topic1")
        topic2 = broadcast_channel.topic("topic2")

        assert topic1 is not topic2
        assert topic1._topic == "topic1"
        assert topic2._topic == "topic2"

    def test_sharded_topic_creation(
        self, sharded_broadcast_channel: ShardedRedisBroadcastChannel, redis_client: _RecordingRedisClient
    ) -> None:
        """Test that topic() on ShardedRedisBroadcastChannel returns a ShardedTopic instance with correct parameters."""
        topic_name = "test-sharded-topic"
        sharded_topic = sharded_broadcast_channel.topic(topic_name)

        assert isinstance(sharded_topic, ShardedTopic)
        assert sharded_topic._client is redis_client
        assert sharded_topic._topic == topic_name

    def test_sharded_topic_isolation(self, sharded_broadcast_channel: ShardedRedisBroadcastChannel) -> None:
        """Test that different sharded topic names create isolated ShardedTopic instances."""
        topic1 = sharded_broadcast_channel.topic("sharded-topic1")
        topic2 = sharded_broadcast_channel.topic("sharded-topic2")

        assert topic1 is not topic2
        assert topic1._topic == "sharded-topic1"
        assert topic2._topic == "sharded-topic2"

    def test_regular_and_sharded_topic_isolation(
        self, broadcast_channel: RedisBroadcastChannel, sharded_broadcast_channel: ShardedRedisBroadcastChannel
    ) -> None:
        """Test that regular topics and sharded topics from different channels are separate instances."""
        regular_topic = broadcast_channel.topic("test-topic")
        sharded_topic = sharded_broadcast_channel.topic("test-topic")

        assert isinstance(regular_topic, Topic)
        assert isinstance(sharded_topic, ShardedTopic)
        assert regular_topic is not sharded_topic
        assert regular_topic._topic == sharded_topic._topic


class TestTopic:
    """Test cases for the Topic class."""

    @pytest.fixture
    def redis_client(self) -> _RecordingRedisClient:
        """Create a recording Redis client for testing."""
        return _RecordingRedisClient()

    @pytest.fixture
    def topic(self, redis_client: _RecordingRedisClient) -> Topic:
        """Create a Topic instance for testing."""
        return Topic(redis_client, "test-topic")

    def test_as_producer_returns_self(self, topic: Topic) -> None:
        """Test that as_producer() returns self as Producer interface."""
        producer = topic.as_producer()
        assert producer is topic
        # Producer is a Protocol, check duck typing instead
        assert hasattr(producer, "publish")

    def test_as_subscriber_returns_self(self, topic: Topic) -> None:
        """Test that as_subscriber() returns self as Subscriber interface."""
        subscriber = topic.as_subscriber()
        assert subscriber is topic
        # Subscriber is a Protocol, check duck typing instead
        assert hasattr(subscriber, "subscribe")

    def test_publish_calls_redis_publish(self, topic: Topic, redis_client: _RecordingRedisClient) -> None:
        """Test that publish() calls Redis PUBLISH with correct parameters."""
        payload = b"test message"
        topic.publish(payload)

        assert redis_client.publish_calls == [("test-topic", payload)]

    def test_publish_prefixes_regular_topic(
        self, redis_client: _RecordingRedisClient, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(REDIS_KEY_PREFIX="enterprise-a")
        topic = Topic(redis_client, "test-topic")
        topic.publish(b"test message")

        assert redis_client.publish_calls == [("enterprise-a:test-topic", b"test message")]

    def test_subscribe_prefixes_regular_topic(
        self, redis_client: _RecordingRedisClient, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(REDIS_KEY_PREFIX="enterprise-a")
        topic = Topic(redis_client, "test-topic")
        subscription = topic.subscribe()
        assert isinstance(subscription, _RedisSubscription)
        redis_client.pubsub_instance.configure_ack("enterprise-a:test-topic")
        try:
            subscription._start_if_needed()
        finally:
            subscription.close()

        assert redis_client.pubsub_instance.subscribe_calls == [("enterprise-a:test-topic",)]


class TestShardedTopic:
    """Test cases for the ShardedTopic class."""

    @pytest.fixture
    def redis_client(self) -> _RecordingRedisClient:
        """Create a recording Redis client for testing."""
        return _RecordingRedisClient()

    @pytest.fixture
    def sharded_topic(self, redis_client: _RecordingRedisClient) -> ShardedTopic:
        """Create a ShardedTopic instance for testing."""
        return ShardedTopic(redis_client, "test-sharded-topic")

    def test_as_producer_returns_self(self, sharded_topic: ShardedTopic) -> None:
        """Test that as_producer() returns self as Producer interface."""
        producer = sharded_topic.as_producer()
        assert producer is sharded_topic
        # Producer is a Protocol, check duck typing instead
        assert hasattr(producer, "publish")

    def test_as_subscriber_returns_self(self, sharded_topic: ShardedTopic) -> None:
        """Test that as_subscriber() returns self as Subscriber interface."""
        subscriber = sharded_topic.as_subscriber()
        assert subscriber is sharded_topic
        # Subscriber is a Protocol, check duck typing instead
        assert hasattr(subscriber, "subscribe")

    def test_publish_calls_redis_spublish(
        self, sharded_topic: ShardedTopic, redis_client: _RecordingRedisClient
    ) -> None:
        """Test that publish() calls Redis SPUBLISH with correct parameters."""
        payload = b"test sharded message"
        sharded_topic.publish(payload)

        assert redis_client.spublish_calls == [("test-sharded-topic", payload)]

    def test_publish_prefixes_sharded_topic(
        self, redis_client: _RecordingRedisClient, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(REDIS_KEY_PREFIX="enterprise-a")
        sharded_topic = ShardedTopic(redis_client, "test-sharded-topic")
        sharded_topic.publish(b"test sharded message")

        assert redis_client.spublish_calls == [("enterprise-a:test-sharded-topic", b"test sharded message")]

    def test_subscribe_returns_sharded_subscription(
        self, sharded_topic: ShardedTopic, redis_client: _RecordingRedisClient
    ) -> None:
        """Test that subscribe() returns a _RedisShardedSubscription instance."""
        subscription = sharded_topic.subscribe()

        assert isinstance(subscription, _RedisShardedSubscription)
        assert subscription._client is redis_client
        assert subscription._pubsub is redis_client.pubsub_instance
        assert subscription._topic == "test-sharded-topic"

    def test_subscribe_prefixes_sharded_topic(
        self,
        redis_client: _RecordingRedisClient,
        config_overrides: Callable[..., None],
    ) -> None:
        config_overrides(REDIS_KEY_PREFIX="enterprise-a")
        sharded_topic = ShardedTopic(redis_client, "test-sharded-topic")
        subscription = sharded_topic.subscribe()
        assert isinstance(subscription, _RedisShardedSubscription)
        redis_client.pubsub_instance.configure_ack("enterprise-a:test-sharded-topic", sharded=True)
        try:
            subscription._start_if_needed()
        finally:
            subscription.close()

        assert redis_client.pubsub_instance.ssubscribe_calls == [("enterprise-a:test-sharded-topic",)]


@dataclasses.dataclass(frozen=True)
class SubscriptionTestCase:
    """Test case data for subscription tests."""

    name: str
    buffer_size: int
    payload: bytes
    expected_messages: list[bytes]
    should_drop: bool = False
    description: str = ""


class AckControlledPubSub(PubSub):
    """PubSub fake whose subscription acknowledgement is released by the test."""

    def __init__(self, topic: str, *, sharded: bool) -> None:
        self.topic = topic
        self.sharded = sharded
        self.ack_read_started = threading.Event()
        self.release_ack = threading.Event()
        self.ack_consumed = threading.Event()
        self.closed = threading.Event()
        self.messages: queue.Queue[_PubSubMessage] = queue.Queue()
        self.read_threads: list[int] = []
        self.get_message_calls: list[_GetMessageCall] = []
        self.get_sharded_message_calls: list[_GetMessageCall] = []

    @override
    def subscribe(self, *args: ChannelT, **kwargs: Callable[[_PubSubMessage], None]) -> None:
        del kwargs
        assert not self.sharded
        assert args == (self.topic,)

    def ssubscribe(self, *args: ChannelT, **kwargs: Callable[[_PubSubMessage], None]) -> None:
        del kwargs
        assert self.sharded
        assert args == (self.topic,)

    @override
    def unsubscribe(self, *args: ChannelT) -> None:
        assert args == (self.topic,)

    def sunsubscribe(self, *args: ChannelT) -> None:
        assert args == (self.topic,)

    @override
    def get_message(
        self,
        ignore_subscribe_messages: bool = False,
        timeout: float = 0.0,
    ) -> _PubSubMessage | None:
        self.get_message_calls.append(
            _GetMessageCall(ignore_subscribe_messages=ignore_subscribe_messages, timeout=timeout)
        )
        return self._next_message(timeout)

    def get_sharded_message(
        self,
        ignore_subscribe_messages: bool = False,
        timeout: float = 0.0,
        target_node: ClusterNode | None = None,
    ) -> _PubSubMessage | None:
        self.get_sharded_message_calls.append(
            _GetMessageCall(
                ignore_subscribe_messages=ignore_subscribe_messages,
                timeout=timeout,
                target_node=target_node,
            )
        )
        return self._next_message(timeout)

    def _next_message(self, timeout: float) -> _PubSubMessage | None:
        self.read_threads.append(threading.get_ident())
        if not self.ack_consumed.is_set():
            self.ack_read_started.set()
            if not self.release_ack.wait(timeout):
                return None
            self.ack_consumed.set()
            return {
                "type": "ssubscribe" if self.sharded else "subscribe",
                "channel": self.topic.encode(),
                "data": 1,
            }

        try:
            return self.messages.get(timeout=timeout)
        except queue.Empty:
            return None

    def publish(self, payload: bytes) -> None:
        if not self.ack_consumed.is_set():
            return
        self.messages.put_nowait(
            {
                "type": "smessage" if self.sharded else "message",
                "channel": self.topic.encode(),
                "data": payload,
            }
        )

    @override
    def close(self) -> None:
        self.closed.set()

    @override
    def reset(self) -> None:
        return None


class AckControlledRedis(_RedisBase):
    """Redis double delivering publishes directly to an ``AckControlledPubSub``."""

    def __init__(self, pubsub: AckControlledPubSub) -> None:
        self._pubsub = pubsub

    @override
    def publish(self, channel: ChannelT, message: EncodableT, **kwargs: object) -> int:
        del kwargs
        assert channel == self._pubsub.topic
        assert isinstance(message, bytes)
        self._pubsub.publish(message)
        return 1

    def spublish(self, shard_channel: ChannelT, message: EncodableT) -> int:
        assert shard_channel == self._pubsub.topic
        assert isinstance(message, bytes)
        self._pubsub.publish(message)
        return 1

    @override
    def close(self) -> None:
        return None


@pytest.mark.parametrize(
    ("subscription_class", "sharded"),
    [
        pytest.param(_RedisSubscription, False, id="regular"),
        pytest.param(_RedisShardedSubscription, True, id="sharded"),
    ],
)
def test_context_entry_waits_for_target_subscription_ack_before_listener_and_immediate_publish(
    subscription_class: _SubscriptionClass,
    sharded: bool,
) -> None:
    topic = "activation-barrier"
    pubsub = AckControlledPubSub(topic, sharded=sharded)
    client = AckControlledRedis(pubsub)
    subscription = subscription_class(client=client, pubsub=pubsub, topic=topic)
    activated = threading.Event()
    activation_errors: list[BaseException] = []

    def activate() -> None:
        try:
            subscription.__enter__()
            activated.set()
        except BaseException as error:
            activation_errors.append(error)

    activation_thread = threading.Thread(target=activate)
    activation_thread.start()
    try:
        assert pubsub.ack_read_started.wait(timeout=1)
        assert not activated.is_set()
        assert subscription._listener_thread is None
        assert pubsub.read_threads == [activation_thread.ident]

        pubsub.release_ack.set()
        activation_thread.join(timeout=1)
        assert not activation_thread.is_alive()
        assert activation_errors == []
        assert activated.is_set()
        assert pubsub.ack_consumed.is_set()

        if sharded:
            client.spublish(topic, b"terminal")
            assert pubsub.get_sharded_message_calls[0].ignore_subscribe_messages is False
        else:
            client.publish(topic, b"terminal")
            assert pubsub.get_message_calls[0].ignore_subscribe_messages is False
        assert subscription.receive(timeout=1) == b"terminal"
    finally:
        pubsub.release_ack.set()
        activation_thread.join(timeout=1)
        subscription.close()


@pytest.mark.parametrize(
    ("subscription_class", "sharded"),
    [
        pytest.param(_RedisSubscription, False, id="regular"),
        pytest.param(_RedisShardedSubscription, True, id="sharded"),
    ],
)
def test_subscription_ack_timeout_closes_pubsub_without_starting_listener(
    subscription_class: _SubscriptionClass,
    sharded: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    topic = "activation-timeout"
    pubsub = AckControlledPubSub(topic, sharded=sharded)
    client = AckControlledRedis(pubsub)
    monkeypatch.setattr("libs.broadcast_channel.redis._subscription._SUBSCRIPTION_ACK_TIMEOUT_SECONDS", 0.01)
    subscription = subscription_class(client=client, pubsub=pubsub, topic=topic)

    started_at = time.monotonic()
    with pytest.raises(TimeoutError, match="subscription acknowledgement"):
        subscription.__enter__()

    assert time.monotonic() - started_at < 0.5
    assert pubsub.closed.is_set()
    assert subscription._closed.is_set()
    assert subscription._pubsub is None
    assert subscription._listener_thread is None


class TestRedisSubscription:
    """Test cases for the _RedisSubscription class."""

    @pytest.fixture
    def redis_client(self) -> _RecordingRedisClient:
        return _RecordingRedisClient()

    @pytest.fixture
    def pubsub(self) -> _RecordingPubSub:
        """Create a recording PubSub instance for testing."""
        instance = _RecordingPubSub()
        instance.configure_ack("test-topic")
        return instance

    @pytest.fixture
    def subscription(
        self, pubsub: _RecordingPubSub, redis_client: _RecordingRedisClient
    ) -> Generator[_RedisSubscription]:
        """Create a _RedisSubscription instance for testing."""
        subscription = _RedisSubscription(
            client=redis_client,
            pubsub=pubsub,
            topic="test-topic",
        )
        yield subscription
        subscription.close()

    @pytest.fixture
    def started_subscription(self, subscription: _RedisSubscription) -> _RedisSubscription:
        """Create a subscription that has been started."""
        subscription._start_if_needed()
        return subscription

    # ==================== Lifecycle Tests ====================

    def test_subscription_initialization(self, pubsub: _RecordingPubSub, redis_client: _RecordingRedisClient) -> None:
        """Test that subscription is properly initialized."""
        subscription = _RedisSubscription(
            client=redis_client,
            pubsub=pubsub,
            topic="test-topic",
        )

        assert subscription._client is redis_client
        assert subscription._pubsub is pubsub
        assert subscription._topic == "test-topic"
        assert not subscription._closed.is_set()
        assert subscription._dropped_count == 0
        assert subscription._listener_thread is None
        assert not subscription._started

    def test_start_if_needed_first_call(self, subscription: _RedisSubscription, pubsub: _RecordingPubSub) -> None:
        """Test that _start_if_needed() properly starts subscription on first call."""
        subscription._start_if_needed()

        assert pubsub.subscribe_calls == [("test-topic",)]
        assert subscription._started is True
        assert subscription._listener_thread is not None

    def test_start_if_needed_subsequent_calls(self, started_subscription: _RedisSubscription) -> None:
        """Test that _start_if_needed() doesn't start subscription on subsequent calls."""
        original_thread = started_subscription._listener_thread
        started_subscription._start_if_needed()

        # Should not create new thread or generator
        assert started_subscription._listener_thread is original_thread

    def test_start_if_needed_when_closed(self, subscription: _RedisSubscription) -> None:
        """Test that _start_if_needed() raises error when subscription is closed."""
        subscription.close()

        with pytest.raises(SubscriptionClosedError, match="The Redis regular subscription is closed"):
            subscription._start_if_needed()

    def test_start_if_needed_when_cleaned_up(self, subscription: _RedisSubscription) -> None:
        """Test that _start_if_needed() raises error when pubsub is None."""
        subscription._pubsub = None

        with pytest.raises(SubscriptionClosedError, match="The Redis regular subscription has been cleaned up"):
            subscription._start_if_needed()

    def test_context_manager_usage(self, subscription: _RedisSubscription, pubsub: _RecordingPubSub) -> None:
        """Test that subscription works as context manager."""
        with subscription as sub:
            assert sub is subscription
            assert subscription._started is True
            assert pubsub.subscribe_calls == [("test-topic",)]

    def test_activation_ignores_other_channel_ack_and_preserves_data_before_target_ack(
        self,
        subscription: _RedisSubscription,
        pubsub: _RecordingPubSub,
    ) -> None:
        pubsub.set_scripted_responses(
            [
                {"type": "subscribe", "channel": b"other-topic", "data": 1},
                {"type": "message", "channel": b"test-topic", "data": b"early-message"},
                {"type": "subscribe", "channel": b"test-topic", "data": 1},
            ]
        )

        subscription.__enter__()

        assert subscription.receive(timeout=0.1) == b"early-message"
        assert [call.ignore_subscribe_messages for call in pubsub.get_message_calls[:3]] == [
            False,
            False,
            False,
        ]

    def test_close_idempotent(self, subscription: _RedisSubscription, pubsub: _RecordingPubSub) -> None:
        """Test that close() is idempotent and can be called multiple times."""
        subscription._start_if_needed()

        # Close multiple times
        subscription.close()
        subscription.close()
        subscription.close()

        # Should only cleanup once
        assert pubsub.unsubscribe_calls == [("test-topic",)]
        assert pubsub.close_calls == 1
        assert subscription._pubsub is None
        assert subscription._closed.is_set()

    def test_close_cleanup(self, subscription: _RedisSubscription, pubsub: _RecordingPubSub) -> None:
        """Test that close() properly cleans up all resources."""
        subscription._start_if_needed()
        thread = subscription._listener_thread

        subscription.close()

        # Verify cleanup
        assert pubsub.unsubscribe_calls == [("test-topic",)]
        assert pubsub.close_calls == 1
        assert subscription._pubsub is None
        assert subscription._listener_thread is None

        # Wait for thread to finish (with timeout)
        if thread and thread.is_alive():
            thread.join(timeout=1.0)
            assert not thread.is_alive()

    # ==================== Message Processing Tests ====================

    def test_message_iterator_with_messages(self, started_subscription: _RedisSubscription) -> None:
        """Test message iterator behavior with messages in queue."""
        test_messages = [b"msg1", b"msg2", b"msg3"]

        # Add messages to queue
        for msg in test_messages:
            started_subscription._queue.put_nowait(msg)

        # Iterate through messages
        received_messages = list(itertools.islice(iter(started_subscription), len(test_messages)))

        assert received_messages == test_messages

    def test_message_iterator_when_closed(self, subscription: _RedisSubscription) -> None:
        """Test that iterator stops when subscription is closed."""
        subscription.close()

        assert list(subscription) == []

    # ==================== Message Enqueue Tests ====================

    def test_enqueue_message_success(self, started_subscription: _RedisSubscription) -> None:
        """Test successful message enqueue."""
        payload = b"test message"

        started_subscription._enqueue_message(payload)

        assert started_subscription._queue.qsize() == 1
        assert started_subscription._queue.get_nowait() == payload

    def test_enqueue_message_when_closed(self, subscription: _RedisSubscription) -> None:
        """Test message enqueue when subscription is closed."""
        subscription.close()
        payload = b"test message"

        # Should not raise exception, but should not enqueue
        subscription._enqueue_message(payload)

        assert subscription._queue.empty()

    def test_enqueue_message_with_full_queue(self, started_subscription: _RedisSubscription) -> None:
        """Test message enqueue with full queue (dropping behavior)."""
        # Fill the queue
        for i in range(started_subscription._queue.maxsize):
            started_subscription._queue.put_nowait(f"old_msg_{i}".encode())

        # Try to enqueue new message (should drop oldest)
        new_message = b"new_message"
        started_subscription._enqueue_message(new_message)

        # Should have dropped one message and added new one
        assert started_subscription._dropped_count == 1

        # New message should be in queue
        messages: list[bytes] = []
        while not started_subscription._queue.empty():
            messages.append(started_subscription._queue.get_nowait())

        assert new_message in messages

    # ==================== Listener Thread Tests ====================

    def test_listener_thread_normal_operation(self, subscription: _RedisSubscription, pubsub: _RecordingPubSub) -> None:
        """Given a Redis message, receive waits for the listener and returns its payload."""
        pubsub.set_steady_message({"type": "message", "channel": "test-topic", "data": b"test payload"})

        # receive() waits for the listener to deliver the Redis payload instead of
        # assuming the background thread has run as soon as it starts.
        assert subscription.receive(timeout=1) == b"test payload"

    def test_listener_thread_ignores_subscribe_messages(
        self, subscription: _RedisSubscription, pubsub: _RecordingPubSub
    ) -> None:
        """Test that listener thread ignores subscribe/unsubscribe messages."""
        pubsub.set_steady_message({"type": "subscribe", "channel": "test-topic", "data": 1})

        subscription._start_if_needed()
        time.sleep(0.1)

        # Should not enqueue subscribe messages
        assert subscription._queue.empty()

    def test_listener_thread_ignores_wrong_channel(
        self, subscription: _RedisSubscription, pubsub: _RecordingPubSub
    ) -> None:
        """Test that listener thread ignores messages from wrong channels."""
        pubsub.set_steady_message({"type": "message", "channel": "wrong-topic", "data": b"test payload"})

        subscription._start_if_needed()
        time.sleep(0.1)

        # Should not enqueue messages from wrong channels
        assert subscription._queue.empty()

    def test_listener_thread_handles_redis_exceptions(
        self, subscription: _RedisSubscription, pubsub: _RecordingPubSub
    ) -> None:
        """Test that listener thread handles Redis exceptions gracefully."""
        pubsub.set_scripted_responses(
            [
                {"type": "subscribe", "channel": b"test-topic", "data": 1},
                Exception("Redis error"),
            ]
        )

        subscription._start_if_needed()

        # Wait for thread to handle exception
        time.sleep(0.2)

        assert subscription._listener_thread is not None
        assert not subscription._listener_thread.is_alive()

    def test_listener_thread_stops_when_closed(self, subscription: _RedisSubscription) -> None:
        """Test that listener thread stops when subscription is closed."""
        subscription._start_if_needed()
        thread = subscription._listener_thread

        # Close subscription
        subscription.close()

        # Wait for thread to finish
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)

        assert thread is None or not thread.is_alive()

    # ==================== Table-driven Tests ====================

    @pytest.mark.parametrize(
        "test_case",
        [
            SubscriptionTestCase(
                name="basic_message",
                buffer_size=5,
                payload=b"hello world",
                expected_messages=[b"hello world"],
                description="Basic message publishing and receiving",
            ),
            SubscriptionTestCase(
                name="empty_message",
                buffer_size=5,
                payload=b"",
                expected_messages=[b""],
                description="Empty message handling",
            ),
            SubscriptionTestCase(
                name="large_message",
                buffer_size=5,
                payload=b"x" * 10000,
                expected_messages=[b"x" * 10000],
                description="Large message handling",
            ),
            SubscriptionTestCase(
                name="unicode_message",
                buffer_size=5,
                payload="你好世界".encode(),
                expected_messages=["你好世界".encode()],
                description="Unicode message handling",
            ),
        ],
    )
    def test_subscription_scenarios(
        self,
        test_case: SubscriptionTestCase,
        pubsub: _RecordingPubSub,
        redis_client: _RecordingRedisClient,
    ) -> None:
        """Test various subscription scenarios using table-driven approach."""
        subscription = _RedisSubscription(
            client=redis_client,
            pubsub=pubsub,
            topic="test-topic",
        )

        # Simulate receiving message
        pubsub.set_steady_message({"type": "message", "channel": "test-topic", "data": test_case.payload})

        try:
            with subscription:
                # Wait for message processing
                time.sleep(0.1)

                # Collect received messages
                received = list(itertools.islice(subscription, len(test_case.expected_messages)))

                assert received == test_case.expected_messages, f"Failed: {test_case.description}"
        finally:
            subscription.close()

    def test_concurrent_close_and_enqueue(self, started_subscription: _RedisSubscription) -> None:
        """Test concurrent close and enqueue operations."""
        errors: list[Exception] = []

        def close_subscription() -> None:
            try:
                time.sleep(0.05)  # Small delay
                started_subscription.close()
            except Exception as e:
                errors.append(e)

        def enqueue_messages() -> None:
            try:
                for i in range(50):
                    started_subscription._enqueue_message(f"msg_{i}".encode())
                    time.sleep(0.001)
            except Exception as e:
                errors.append(e)

        # Start threads
        close_thread = threading.Thread(target=close_subscription)
        enqueue_thread = threading.Thread(target=enqueue_messages)

        close_thread.start()
        enqueue_thread.start()

        # Wait for completion
        close_thread.join(timeout=2.0)
        enqueue_thread.join(timeout=2.0)

        # Should not have any errors (operations should be safe)
        assert len(errors) == 0

    # ==================== Error Handling Tests ====================

    def test_iterator_after_close(self, subscription: _RedisSubscription) -> None:
        """Test iterator behavior after close."""
        subscription.close()

        assert list(subscription) == []

    def test_close_does_not_join_unstarted_listener_thread(self, subscription: _RedisSubscription) -> None:
        """close() should tolerate a listener object that has not been started yet."""

        def _noop() -> None:
            return None

        subscription._listener_thread = threading.Thread(target=_noop)

        subscription.close()

        assert subscription._listener_thread is None

    def test_start_after_close(self, subscription: _RedisSubscription) -> None:
        """Test start attempts after close."""
        subscription.close()

        with pytest.raises(SubscriptionClosedError, match="The Redis regular subscription is closed"):
            subscription._start_if_needed()

    def test_pubsub_none_operations(self, subscription: _RedisSubscription) -> None:
        """Test operations when pubsub is None."""
        subscription._pubsub = None

        with pytest.raises(SubscriptionClosedError, match="The Redis regular subscription has been cleaned up"):
            subscription._start_if_needed()

        # Close should still work
        subscription.close()  # Should not raise

    def test_channel_name_variations(self, pubsub: _RecordingPubSub, redis_client: _RecordingRedisClient) -> None:
        """Test various channel name formats."""
        channel_names = [
            "simple",
            "with-dashes",
            "with_underscores",
            "with.numbers",
            "WITH.UPPERCASE",
            "mixed-CASE_name",
            "very.long.channel.name.with.multiple.parts",
        ]

        for channel_name in channel_names:
            pubsub.configure_ack(channel_name)
            subscription = _RedisSubscription(
                client=redis_client,
                pubsub=pubsub,
                topic=channel_name,
            )

            subscription._start_if_needed()
            assert pubsub.subscribe_calls[-1] == (channel_name,)
            subscription.close()

    def test_received_on_closed_subscription(self, subscription: _RedisSubscription) -> None:
        subscription.close()

        with pytest.raises(SubscriptionClosedError):
            subscription.receive()


class TestRedisShardedSubscription:
    """Test cases for the _RedisShardedSubscription class."""

    @pytest.fixture
    def redis_client(self) -> _RecordingRedisClient:
        return _RecordingRedisClient()

    @pytest.fixture
    def pubsub(self) -> _RecordingPubSub:
        """Create a recording PubSub instance for testing."""
        instance = _RecordingPubSub()
        instance.configure_ack("test-sharded-topic", sharded=True)
        return instance

    @pytest.fixture
    def sharded_subscription(
        self, pubsub: _RecordingPubSub, redis_client: _RecordingRedisClient
    ) -> Generator[_RedisShardedSubscription]:
        """Create a _RedisShardedSubscription instance for testing."""
        subscription = _RedisShardedSubscription(
            client=redis_client,
            pubsub=pubsub,
            topic="test-sharded-topic",
        )
        yield subscription
        subscription.close()

    @pytest.fixture
    def started_sharded_subscription(
        self, sharded_subscription: _RedisShardedSubscription
    ) -> _RedisShardedSubscription:
        """Create a sharded subscription that has been started."""
        sharded_subscription._start_if_needed()
        return sharded_subscription

    # ==================== Lifecycle Tests ====================

    def test_sharded_subscription_initialization(
        self, pubsub: _RecordingPubSub, redis_client: _RecordingRedisClient
    ) -> None:
        """Test that sharded subscription is properly initialized."""
        subscription = _RedisShardedSubscription(
            client=redis_client,
            pubsub=pubsub,
            topic="test-sharded-topic",
        )

        assert subscription._client is redis_client
        assert subscription._pubsub is pubsub
        assert subscription._topic == "test-sharded-topic"
        assert not subscription._closed.is_set()
        assert subscription._dropped_count == 0
        assert subscription._listener_thread is None
        assert not subscription._started

    def test_start_if_needed_first_call(
        self, sharded_subscription: _RedisShardedSubscription, pubsub: _RecordingPubSub
    ) -> None:
        """Test that _start_if_needed() properly starts sharded subscription on first call."""
        sharded_subscription._start_if_needed()

        assert pubsub.ssubscribe_calls == [("test-sharded-topic",)]
        assert sharded_subscription._started is True
        assert sharded_subscription._listener_thread is not None

    def test_start_if_needed_subsequent_calls(self, started_sharded_subscription: _RedisShardedSubscription) -> None:
        """Test that _start_if_needed() doesn't start sharded subscription on subsequent calls."""
        original_thread = started_sharded_subscription._listener_thread
        started_sharded_subscription._start_if_needed()

        # Should not create new thread or generator
        assert started_sharded_subscription._listener_thread is original_thread

    def test_start_if_needed_when_closed(self, sharded_subscription: _RedisShardedSubscription) -> None:
        """Test that _start_if_needed() raises error when sharded subscription is closed."""
        sharded_subscription.close()

        with pytest.raises(SubscriptionClosedError, match="The Redis sharded subscription is closed"):
            sharded_subscription._start_if_needed()

    def test_start_if_needed_when_cleaned_up(self, sharded_subscription: _RedisShardedSubscription) -> None:
        """Test that _start_if_needed() raises error when pubsub is None."""
        sharded_subscription._pubsub = None

        with pytest.raises(SubscriptionClosedError, match="The Redis sharded subscription has been cleaned up"):
            sharded_subscription._start_if_needed()

    def test_context_manager_usage(
        self, sharded_subscription: _RedisShardedSubscription, pubsub: _RecordingPubSub
    ) -> None:
        """Test that sharded subscription works as context manager."""
        with sharded_subscription as sub:
            assert sub is sharded_subscription
            assert sharded_subscription._started is True
            assert pubsub.ssubscribe_calls == [("test-sharded-topic",)]

    def test_close_idempotent(self, sharded_subscription: _RedisShardedSubscription, pubsub: _RecordingPubSub) -> None:
        """Test that close() is idempotent and can be called multiple times."""
        sharded_subscription._start_if_needed()

        # Close multiple times
        sharded_subscription.close()
        sharded_subscription.close()
        sharded_subscription.close()

        # Should only cleanup once
        assert pubsub.sunsubscribe_calls == [("test-sharded-topic",)]
        assert pubsub.close_calls == 1
        assert sharded_subscription._pubsub is None
        assert sharded_subscription._closed.is_set()

    def test_close_cleanup(self, sharded_subscription: _RedisShardedSubscription, pubsub: _RecordingPubSub) -> None:
        """Test that close() properly cleans up all resources."""
        sharded_subscription._start_if_needed()
        thread = sharded_subscription._listener_thread

        sharded_subscription.close()

        # Verify cleanup
        assert pubsub.sunsubscribe_calls == [("test-sharded-topic",)]
        assert pubsub.close_calls == 1
        assert sharded_subscription._pubsub is None
        assert sharded_subscription._listener_thread is None

        # Wait for thread to finish (with timeout)
        if thread and thread.is_alive():
            thread.join(timeout=1.0)
            assert not thread.is_alive()

    # ==================== Message Processing Tests ====================

    def test_message_iterator_with_messages(self, started_sharded_subscription: _RedisShardedSubscription) -> None:
        """Test message iterator behavior with messages in queue."""
        test_messages = [b"sharded_msg1", b"sharded_msg2", b"sharded_msg3"]

        # Add messages to queue
        for msg in test_messages:
            started_sharded_subscription._queue.put_nowait(msg)

        # Iterate through messages
        received_messages = list(itertools.islice(iter(started_sharded_subscription), len(test_messages)))

        assert received_messages == test_messages

    def test_message_iterator_when_closed(self, sharded_subscription: _RedisShardedSubscription) -> None:
        """Test that iterator stops when sharded subscription is closed."""
        sharded_subscription.close()

        assert list(sharded_subscription) == []

    # ==================== Message Enqueue Tests ====================

    def test_enqueue_message_success(self, started_sharded_subscription: _RedisShardedSubscription) -> None:
        """Test successful message enqueue."""
        payload = b"test sharded message"

        started_sharded_subscription._enqueue_message(payload)

        assert started_sharded_subscription._queue.qsize() == 1
        assert started_sharded_subscription._queue.get_nowait() == payload

    def test_enqueue_message_when_closed(self, sharded_subscription: _RedisShardedSubscription) -> None:
        """Test message enqueue when sharded subscription is closed."""
        sharded_subscription.close()
        payload = b"test sharded message"

        # Should not raise exception, but should not enqueue
        sharded_subscription._enqueue_message(payload)

        assert sharded_subscription._queue.empty()

    def test_enqueue_message_with_full_queue(self, started_sharded_subscription: _RedisShardedSubscription) -> None:
        """Test message enqueue with full queue (dropping behavior)."""
        # Fill the queue
        for i in range(started_sharded_subscription._queue.maxsize):
            started_sharded_subscription._queue.put_nowait(f"old_msg_{i}".encode())

        # Try to enqueue new message (should drop oldest)
        new_message = b"new_sharded_message"
        started_sharded_subscription._enqueue_message(new_message)

        # Should have dropped one message and added new one
        assert started_sharded_subscription._dropped_count == 1

        # New message should be in queue
        messages: list[bytes] = []
        while not started_sharded_subscription._queue.empty():
            messages.append(started_sharded_subscription._queue.get_nowait())

        assert new_message in messages

    # ==================== Listener Thread Tests ====================

    def test_listener_thread_normal_operation(
        self, sharded_subscription: _RedisShardedSubscription, pubsub: _RecordingPubSub
    ) -> None:
        """Given a sharded Redis message, receive waits for the listener and returns its payload."""
        pubsub.set_steady_message(
            {"type": "smessage", "channel": "test-sharded-topic", "data": b"test sharded payload"}
        )

        # receive() waits for the listener to deliver the Redis payload instead of
        # assuming the background thread has run as soon as it starts.
        assert sharded_subscription.receive(timeout=1) == b"test sharded payload"

    def test_get_message_uses_target_node_for_cluster_client(self, pubsub: _RecordingPubSub) -> None:
        """Test that cluster clients use target_node for sharded messages."""
        target_node = ClusterNode(host="127.0.0.1", port=6379)
        client = _RecordingRedisClusterClient(target_node=target_node, pubsub_instance=pubsub)
        subscription = _RedisShardedSubscription(
            client=client,
            pubsub=pubsub,
            topic="test-sharded-topic",
        )
        expected_message: _PubSubMessage = {
            "type": "smessage",
            "channel": "test-sharded-topic",
            "data": b"payload",
        }
        pubsub.set_fixed_response(expected_message)

        result = subscription._get_message()

        assert client.node_lookup_calls == [("test-sharded-topic", False)]
        assert pubsub.get_sharded_message_calls == [
            _GetMessageCall(
                ignore_subscribe_messages=False,
                timeout=1,
                target_node=target_node,
            )
        ]
        assert result == expected_message

    def test_get_subscription_ack_uses_target_node_for_cluster_client(self, pubsub: _RecordingPubSub) -> None:
        target_node = ClusterNode(host="127.0.0.1", port=6379)
        client = _RecordingRedisClusterClient(target_node=target_node, pubsub_instance=pubsub)
        subscription = _RedisShardedSubscription(
            client=client,
            pubsub=pubsub,
            topic="test-sharded-topic",
        )
        acknowledgement: _PubSubMessage = {
            "type": "ssubscribe",
            "channel": b"test-sharded-topic",
            "data": 1,
        }
        pubsub.set_fixed_response(acknowledgement)

        result = subscription._get_subscription_message(timeout=0.25)

        assert client.node_lookup_calls == [("test-sharded-topic", False)]
        assert pubsub.get_sharded_message_calls == [
            _GetMessageCall(
                ignore_subscribe_messages=False,
                timeout=0.25,
                target_node=target_node,
            )
        ]
        assert result is acknowledgement

    def test_listener_thread_ignores_subscribe_messages(
        self, sharded_subscription: _RedisShardedSubscription, pubsub: _RecordingPubSub
    ) -> None:
        """Test that listener thread ignores ssubscribe/sunsubscribe messages."""
        pubsub.set_steady_message({"type": "ssubscribe", "channel": "test-sharded-topic", "data": 1})

        sharded_subscription._start_if_needed()
        time.sleep(0.1)

        # Should not enqueue ssubscribe messages
        assert sharded_subscription._queue.empty()

    def test_listener_thread_ignores_wrong_channel(
        self, sharded_subscription: _RedisShardedSubscription, pubsub: _RecordingPubSub
    ) -> None:
        """Test that listener thread ignores messages from wrong channels."""
        pubsub.set_steady_message({"type": "smessage", "channel": "wrong-sharded-topic", "data": b"test payload"})

        sharded_subscription._start_if_needed()
        time.sleep(0.1)

        # Should not enqueue messages from wrong channels
        assert sharded_subscription._queue.empty()

    def test_listener_thread_ignores_regular_messages(
        self, sharded_subscription: _RedisShardedSubscription, pubsub: _RecordingPubSub
    ) -> None:
        """Test that listener thread ignores regular (non-sharded) messages."""
        pubsub.set_steady_message({"type": "message", "channel": "test-sharded-topic", "data": b"test payload"})

        sharded_subscription._start_if_needed()
        time.sleep(0.1)

        # Should not enqueue regular messages in sharded subscription
        assert sharded_subscription._queue.empty()

    def test_listener_thread_handles_redis_exceptions(
        self, sharded_subscription: _RedisShardedSubscription, pubsub: _RecordingPubSub
    ) -> None:
        """Test that listener thread handles Redis exceptions gracefully."""
        pubsub.set_scripted_responses(
            [
                {"type": "ssubscribe", "channel": b"test-sharded-topic", "data": 1},
                Exception("Redis error"),
            ]
        )

        sharded_subscription._start_if_needed()

        # Wait for thread to handle exception
        time.sleep(0.2)

        assert sharded_subscription._listener_thread is not None
        assert not sharded_subscription._listener_thread.is_alive()

    def test_listener_thread_stops_when_closed(self, sharded_subscription: _RedisShardedSubscription) -> None:
        """Test that listener thread stops when sharded subscription is closed."""
        sharded_subscription._start_if_needed()
        thread = sharded_subscription._listener_thread

        # Close subscription
        sharded_subscription.close()

        # Wait for thread to finish
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)

        assert thread is None or not thread.is_alive()

    # ==================== Table-driven Tests ====================

    @pytest.mark.parametrize(
        "test_case",
        [
            SubscriptionTestCase(
                name="basic_sharded_message",
                buffer_size=5,
                payload=b"hello sharded world",
                expected_messages=[b"hello sharded world"],
                description="Basic sharded message publishing and receiving",
            ),
            SubscriptionTestCase(
                name="empty_sharded_message",
                buffer_size=5,
                payload=b"",
                expected_messages=[b""],
                description="Empty sharded message handling",
            ),
            SubscriptionTestCase(
                name="large_sharded_message",
                buffer_size=5,
                payload=b"x" * 10000,
                expected_messages=[b"x" * 10000],
                description="Large sharded message handling",
            ),
            SubscriptionTestCase(
                name="unicode_sharded_message",
                buffer_size=5,
                payload="你好世界".encode(),
                expected_messages=["你好世界".encode()],
                description="Unicode sharded message handling",
            ),
        ],
    )
    def test_sharded_subscription_scenarios(
        self,
        test_case: SubscriptionTestCase,
        pubsub: _RecordingPubSub,
        redis_client: _RecordingRedisClient,
    ) -> None:
        """Test various sharded subscription scenarios using table-driven approach."""
        subscription = _RedisShardedSubscription(
            client=redis_client,
            pubsub=pubsub,
            topic="test-sharded-topic",
        )

        # Simulate receiving sharded message
        pubsub.set_steady_message({"type": "smessage", "channel": "test-sharded-topic", "data": test_case.payload})

        try:
            with subscription:
                # Wait for message processing
                time.sleep(0.1)

                # Collect received messages
                received = list(itertools.islice(subscription, len(test_case.expected_messages)))

                assert received == test_case.expected_messages, f"Failed: {test_case.description}"
        finally:
            subscription.close()

    def test_concurrent_close_and_enqueue(self, started_sharded_subscription: _RedisShardedSubscription) -> None:
        """Test concurrent close and enqueue operations for sharded subscription."""
        errors: list[Exception] = []

        def close_subscription() -> None:
            try:
                time.sleep(0.05)  # Small delay
                started_sharded_subscription.close()
            except Exception as e:
                errors.append(e)

        def enqueue_messages() -> None:
            try:
                for i in range(50):
                    started_sharded_subscription._enqueue_message(f"sharded_msg_{i}".encode())
                    time.sleep(0.001)
            except Exception as e:
                errors.append(e)

        # Start threads
        close_thread = threading.Thread(target=close_subscription)
        enqueue_thread = threading.Thread(target=enqueue_messages)

        close_thread.start()
        enqueue_thread.start()

        # Wait for completion
        close_thread.join(timeout=2.0)
        enqueue_thread.join(timeout=2.0)

        # Should not have any errors (operations should be safe)
        assert len(errors) == 0

    # ==================== Error Handling Tests ====================

    def test_iterator_after_close(self, sharded_subscription: _RedisShardedSubscription) -> None:
        """Test iterator behavior after close for sharded subscription."""
        sharded_subscription.close()

        assert list(sharded_subscription) == []

    def test_start_after_close(self, sharded_subscription: _RedisShardedSubscription) -> None:
        """Test start attempts after close for sharded subscription."""
        sharded_subscription.close()

        with pytest.raises(SubscriptionClosedError, match="The Redis sharded subscription is closed"):
            sharded_subscription._start_if_needed()

    def test_pubsub_none_operations(self, sharded_subscription: _RedisShardedSubscription) -> None:
        """Test operations when pubsub is None for sharded subscription."""
        sharded_subscription._pubsub = None

        with pytest.raises(SubscriptionClosedError, match="The Redis sharded subscription has been cleaned up"):
            sharded_subscription._start_if_needed()

        # Close should still work
        sharded_subscription.close()  # Should not raise

    def test_channel_name_variations(self, pubsub: _RecordingPubSub, redis_client: _RecordingRedisClient) -> None:
        """Test various sharded channel name formats."""
        channel_names = [
            "simple",
            "with-dashes",
            "with_underscores",
            "with.numbers",
            "WITH.UPPERCASE",
            "mixed-CASE_name",
            "very.long.sharded.channel.name.with.multiple.parts",
        ]

        for channel_name in channel_names:
            pubsub.configure_ack(channel_name, sharded=True)
            subscription = _RedisShardedSubscription(
                client=redis_client,
                pubsub=pubsub,
                topic=channel_name,
            )

            subscription._start_if_needed()
            assert pubsub.ssubscribe_calls[-1] == (channel_name,)
            subscription.close()

    def test_receive_on_closed_sharded_subscription(self, sharded_subscription: _RedisShardedSubscription) -> None:
        """Test receive method on closed sharded subscription."""
        sharded_subscription.close()

        with pytest.raises(SubscriptionClosedError):
            sharded_subscription.receive()

    def test_receive_with_timeout(self, started_sharded_subscription: _RedisShardedSubscription) -> None:
        """Test receive method with timeout for sharded subscription."""
        # Should return None when no message available and timeout expires
        result = started_sharded_subscription.receive(timeout=0.01)
        assert result is None

    def test_receive_with_message(self, started_sharded_subscription: _RedisShardedSubscription) -> None:
        """Test receive method when message is available for sharded subscription."""
        test_message = b"test sharded receive"
        started_sharded_subscription._queue.put_nowait(test_message)

        result = started_sharded_subscription.receive(timeout=1.0)
        assert result == test_message


class TestRedisSubscriptionCommon:
    """Parameterized tests for common Redis subscription functionality.

    This test suite eliminates duplication by running the same tests against
    both regular and sharded subscriptions using pytest.mark.parametrize.
    """

    @pytest.fixture(
        params=[
            _SubscriptionParams(_SubscriptionKind.REGULAR, _RedisSubscription),
            _SubscriptionParams(_SubscriptionKind.SHARDED, _RedisShardedSubscription),
        ]
    )
    def subscription_params(self, request: pytest.FixtureRequest) -> _SubscriptionParams:
        """Parameterized fixture providing subscription type and class."""
        assert isinstance(request.param, _SubscriptionParams)
        return request.param

    @pytest.fixture
    def redis_client(self) -> _RecordingRedisClient:
        return _RecordingRedisClient()

    @pytest.fixture
    def pubsub(self, subscription_params: _SubscriptionParams) -> _RecordingPubSub:
        """Create a recording PubSub instance for testing."""
        subscription_type = subscription_params.subscription_type
        topic = f"test-{subscription_type}-topic"
        instance = _RecordingPubSub()
        instance.configure_ack(topic, sharded=subscription_type is _SubscriptionKind.SHARDED)
        return instance

    @pytest.fixture
    def subscription(
        self,
        subscription_params: _SubscriptionParams,
        pubsub: _RecordingPubSub,
        redis_client: _RecordingRedisClient,
    ) -> Generator[_RedisSubscriptionInstance]:
        """Create a subscription instance based on parameterized type."""
        topic_name = f"test-{subscription_params.subscription_type}-topic"
        subscription = subscription_params.subscription_class(
            client=redis_client,
            pubsub=pubsub,
            topic=topic_name,
        )
        yield subscription
        subscription.close()

    @pytest.fixture
    def started_subscription(self, subscription: _RedisSubscriptionInstance) -> _RedisSubscriptionInstance:
        """Create a subscription that has been started."""
        subscription._start_if_needed()
        return subscription

    # ==================== Initialization Tests ====================

    def test_subscription_initialization(
        self,
        subscription: _RedisSubscriptionInstance,
        subscription_params: _SubscriptionParams,
    ) -> None:
        """Test that subscription is properly initialized."""
        expected_topic = f"test-{subscription_params.subscription_type}-topic"

        assert subscription._pubsub is not None
        assert subscription._topic == expected_topic
        assert not subscription._closed.is_set()
        assert subscription._dropped_count == 0
        assert subscription._listener_thread is None
        assert not subscription._started

    def test_subscription_type(
        self,
        subscription: _RedisSubscriptionInstance,
        subscription_params: _SubscriptionParams,
    ) -> None:
        """Test that subscription returns correct type."""
        assert subscription._get_subscription_type() == subscription_params.subscription_type

    def test_listener_ignores_close_signal_from_another_subscription(
        self,
        subscription: _RedisSubscriptionInstance,
        subscription_params: _SubscriptionParams,
        pubsub: _RecordingPubSub,
    ) -> None:
        subscription_type = subscription_params.subscription_type
        topic = f"test-{subscription_type}-topic"
        message_type = "message" if subscription_type is _SubscriptionKind.REGULAR else "smessage"
        pubsub.set_scripted_responses(
            [
                {"type": message_type, "channel": topic, "data": SIG_CLOSE},
                {"type": message_type, "channel": topic, "data": b"next-event"},
            ],
            on_exhausted=subscription._closed.set,
        )

        subscription._listen()

        assert subscription._queue.get_nowait() == b"next-event"
        assert subscription._queue.empty()

    # ==================== Lifecycle Tests ====================

    def test_start_if_needed_first_call(
        self,
        subscription: _RedisSubscriptionInstance,
        subscription_params: _SubscriptionParams,
        pubsub: _RecordingPubSub,
    ) -> None:
        """Test that _start_if_needed() properly starts subscription on first call."""
        subscription._start_if_needed()

        if subscription_params.subscription_type is _SubscriptionKind.REGULAR:
            assert len(pubsub.subscribe_calls) == 1
        else:
            assert len(pubsub.ssubscribe_calls) == 1

        assert subscription._started is True
        assert subscription._listener_thread is not None

    def test_start_if_needed_subsequent_calls(self, started_subscription: _RedisSubscriptionInstance) -> None:
        """Test that _start_if_needed() doesn't start subscription on subsequent calls."""
        original_thread = started_subscription._listener_thread
        started_subscription._start_if_needed()

        # Should not create new thread
        assert started_subscription._listener_thread is original_thread

    def test_context_manager_usage(
        self,
        subscription: _RedisSubscriptionInstance,
        subscription_params: _SubscriptionParams,
        pubsub: _RecordingPubSub,
    ) -> None:
        """Test that subscription works as context manager."""
        subscription_type = subscription_params.subscription_type
        expected_topic = f"test-{subscription_type}-topic"

        with subscription as sub:
            assert sub is subscription
            assert subscription._started is True
            if subscription_type is _SubscriptionKind.REGULAR:
                assert pubsub.subscribe_calls[-1] == (expected_topic,)
            else:
                assert pubsub.ssubscribe_calls[-1] == (expected_topic,)

    def test_close_idempotent(
        self,
        subscription: _RedisSubscriptionInstance,
        subscription_params: _SubscriptionParams,
        pubsub: _RecordingPubSub,
    ) -> None:
        """Test that close() is idempotent and can be called multiple times."""
        subscription._start_if_needed()

        # Close multiple times
        subscription.close()
        subscription.close()
        subscription.close()

        # Should only cleanup once
        if subscription_params.subscription_type is _SubscriptionKind.REGULAR:
            assert len(pubsub.unsubscribe_calls) == 1
        else:
            assert len(pubsub.sunsubscribe_calls) == 1
        assert pubsub.close_calls == 1
        assert subscription._pubsub is None
        assert subscription._closed.is_set()

    # ==================== Message Processing Tests ====================

    def test_message_iterator_with_messages(self, started_subscription: _RedisSubscriptionInstance) -> None:
        """Test message iterator behavior with messages in queue."""
        test_messages = [b"msg1", b"msg2", b"msg3"]

        # Add messages to queue
        for msg in test_messages:
            started_subscription._queue.put_nowait(msg)

        # Iterate through messages
        received_messages = list(itertools.islice(iter(started_subscription), len(test_messages)))

        assert received_messages == test_messages

    def test_message_iterator_when_closed(self, subscription: _RedisSubscriptionInstance) -> None:
        """Test that iterator stops when subscription is closed."""
        subscription.close()

        assert list(subscription) == []

    # ==================== Message Enqueue Tests ====================

    def test_enqueue_message_success(self, started_subscription: _RedisSubscriptionInstance) -> None:
        """Test successful message enqueue."""
        payload = b"test message"

        started_subscription._enqueue_message(payload)

        assert started_subscription._queue.qsize() == 1
        assert started_subscription._queue.get_nowait() == payload

    def test_enqueue_message_when_closed(self, subscription: _RedisSubscriptionInstance) -> None:
        """Test message enqueue when subscription is closed."""
        subscription.close()
        payload = b"test message"

        # Should not raise exception, but should not enqueue
        subscription._enqueue_message(payload)

        assert subscription._queue.empty()

    def test_enqueue_message_with_full_queue(self, started_subscription: _RedisSubscriptionInstance) -> None:
        """Test message enqueue with full queue (dropping behavior)."""
        # Fill the queue
        for i in range(started_subscription._queue.maxsize):
            started_subscription._queue.put_nowait(f"old_msg_{i}".encode())

        # Try to enqueue new message (should drop oldest)
        new_message = b"new_message"
        started_subscription._enqueue_message(new_message)

        # Should have dropped one message and added new one
        assert started_subscription._dropped_count == 1

        # New message should be in queue
        messages: list[bytes] = []
        while not started_subscription._queue.empty():
            messages.append(started_subscription._queue.get_nowait())

        assert new_message in messages

    # ==================== Message Type Tests ====================

    def test_get_message_type(
        self,
        subscription: _RedisSubscriptionInstance,
        subscription_params: _SubscriptionParams,
    ) -> None:
        """Test that subscription returns correct message type."""
        expected_type = "message" if subscription_params.subscription_type is _SubscriptionKind.REGULAR else "smessage"
        assert subscription._get_message_type() == expected_type

    # ==================== Error Handling Tests ====================

    def test_start_if_needed_when_closed(
        self,
        subscription: _RedisSubscriptionInstance,
        subscription_params: _SubscriptionParams,
    ) -> None:
        """Test that _start_if_needed() raises error when subscription is closed."""
        subscription.close()

        with pytest.raises(
            SubscriptionClosedError,
            match=f"The Redis {subscription_params.subscription_type} subscription is closed",
        ):
            subscription._start_if_needed()

    def test_start_if_needed_when_cleaned_up(
        self,
        subscription: _RedisSubscriptionInstance,
        subscription_params: _SubscriptionParams,
    ) -> None:
        """Test that _start_if_needed() raises error when pubsub is None."""
        subscription._pubsub = None

        with pytest.raises(
            SubscriptionClosedError,
            match=f"The Redis {subscription_params.subscription_type} subscription has been cleaned up",
        ):
            subscription._start_if_needed()

    def test_iterator_after_close(self, subscription: _RedisSubscriptionInstance) -> None:
        """Test iterator behavior after close."""
        subscription.close()

        assert list(subscription) == []

    def test_start_after_close(
        self,
        subscription: _RedisSubscriptionInstance,
        subscription_params: _SubscriptionParams,
    ) -> None:
        """Test start attempts after close."""
        subscription.close()

        with pytest.raises(
            SubscriptionClosedError,
            match=f"The Redis {subscription_params.subscription_type} subscription is closed",
        ):
            subscription._start_if_needed()

    def test_pubsub_none_operations(
        self,
        subscription: _RedisSubscriptionInstance,
        subscription_params: _SubscriptionParams,
    ) -> None:
        """Test operations when pubsub is None."""
        subscription._pubsub = None

        with pytest.raises(
            SubscriptionClosedError,
            match=f"The Redis {subscription_params.subscription_type} subscription has been cleaned up",
        ):
            subscription._start_if_needed()

        # Close should still work
        subscription.close()  # Should not raise

    def test_receive_on_closed_subscription(self, subscription: _RedisSubscriptionInstance) -> None:
        """Test receive method on closed subscription."""
        subscription.close()

        with pytest.raises(SubscriptionClosedError):
            subscription.receive()

    def test_receive_does_not_leak_close_signal(self, subscription: _RedisSubscriptionInstance) -> None:
        subscription._queue.put_nowait(SIG_CLOSE)

        with pytest.raises(SubscriptionClosedError):
            subscription.receive()

    # ==================== Table-driven Tests ====================

    @pytest.mark.parametrize(
        "test_case",
        [
            SubscriptionTestCase(
                name="basic_message",
                buffer_size=5,
                payload=b"hello world",
                expected_messages=[b"hello world"],
                description="Basic message publishing and receiving",
            ),
            SubscriptionTestCase(
                name="empty_message",
                buffer_size=5,
                payload=b"",
                expected_messages=[b""],
                description="Empty message handling",
            ),
            SubscriptionTestCase(
                name="large_message",
                buffer_size=5,
                payload=b"x" * 10000,
                expected_messages=[b"x" * 10000],
                description="Large message handling",
            ),
            SubscriptionTestCase(
                name="unicode_message",
                buffer_size=5,
                payload="你好世界".encode(),
                expected_messages=["你好世界".encode()],
                description="Unicode message handling",
            ),
        ],
    )
    def test_subscription_scenarios(
        self,
        test_case: SubscriptionTestCase,
        subscription: _RedisSubscriptionInstance,
        subscription_params: _SubscriptionParams,
        pubsub: _RecordingPubSub,
    ) -> None:
        """Test various subscription scenarios using table-driven approach."""
        subscription_type = subscription_params.subscription_type
        expected_topic = f"test-{subscription_type}-topic"
        expected_message_type = "message" if subscription_type is _SubscriptionKind.REGULAR else "smessage"

        # Simulate receiving message
        pubsub.set_steady_message({"type": expected_message_type, "channel": expected_topic, "data": test_case.payload})

        try:
            with subscription:
                # Wait for message processing
                time.sleep(0.1)

                # Collect received messages
                received = list(itertools.islice(subscription, len(test_case.expected_messages)))

                assert received == test_case.expected_messages, f"Failed: {test_case.description}"
        finally:
            subscription.close()

    # ==================== Concurrency Tests ====================

    def test_concurrent_close_and_enqueue(self, started_subscription: _RedisSubscriptionInstance) -> None:
        """Test concurrent close and enqueue operations."""
        errors: list[Exception] = []

        def close_subscription() -> None:
            try:
                time.sleep(0.05)  # Small delay
                started_subscription.close()
            except Exception as e:
                errors.append(e)

        def enqueue_messages() -> None:
            try:
                for i in range(50):
                    started_subscription._enqueue_message(f"msg_{i}".encode())
                    time.sleep(0.001)
            except Exception as e:
                errors.append(e)

        # Start threads
        close_thread = threading.Thread(target=close_subscription)
        enqueue_thread = threading.Thread(target=enqueue_messages)

        close_thread.start()
        enqueue_thread.start()

        # Wait for completion
        close_thread.join(timeout=2.0)
        enqueue_thread.join(timeout=2.0)

        # Should not have any errors (operations should be safe)
        assert len(errors) == 0
