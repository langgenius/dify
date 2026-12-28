from collections.abc import Callable

import pytest

from libs.broadcast_channel.redis.pubsub_channel import BroadcastChannel
from libs.broadcast_channel.signals import SIG_CLOSE
from tests.helpers.unit.libs.broadcast_channel_redis_fakes import (
    GUARD_SECONDS,
    FakePubSubRedis,
    PubSubRead,
    PubSubServer,
)


@pytest.mark.parametrize(("prefix", "redis_name"), [("", "orders"), ("enterprise-a", "enterprise-a:orders")])
def test_topic_uses_regular_pubsub_commands(
    prefix: str, redis_name: str, config_overrides: Callable[..., None]
) -> None:
    config_overrides(REDIS_KEY_PREFIX=prefix)
    server = PubSubServer()
    topic = BroadcastChannel(FakePubSubRedis(server)).topic("orders")

    assert topic.as_subscriber() is topic
    with topic.as_subscriber().subscribe() as subscription:
        topic.as_producer().publish(b"event")
        assert subscription.receive(timeout=GUARD_SECONDS) == b"event"

    assert server.published == [("publish", redis_name, b"event"), ("publish", redis_name, SIG_CLOSE)]
    (pubsub,) = server.connections
    assert pubsub.commands == [("subscribe", redis_name), ("unsubscribe", redis_name), ("close",)]
    # The first read waits for the acknowledgement; the listener only wants messages.
    assert pubsub.reads[0].ignore_subscribe_messages is False
    assert set(pubsub.reads[1:]) == {PubSubRead("get_message", ignore_subscribe_messages=True, timeout=1)}
