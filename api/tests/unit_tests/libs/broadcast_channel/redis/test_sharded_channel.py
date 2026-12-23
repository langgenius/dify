from collections.abc import Callable

import pytest
from redis.cluster import ClusterNode

from libs.broadcast_channel.redis.sharded_channel import ShardedRedisBroadcastChannel
from libs.broadcast_channel.signals import SIG_CLOSE
from tests.helpers.unit.libs.broadcast_channel_redis_fakes import (
    GUARD_SECONDS,
    FakePubSubRedis,
    FakePubSubRedisCluster,
    PubSubRead,
    PubSubServer,
)

OWNING_NODE = ClusterNode("127.0.0.1", 7001)


@pytest.mark.parametrize(("prefix", "redis_name"), [("", "orders"), ("enterprise-a", "enterprise-a:orders")])
@pytest.mark.parametrize("cluster", [False, True], ids=["standalone", "cluster"])
def test_topic_uses_sharded_pubsub_commands(
    prefix: str, redis_name: str, cluster: bool, config_overrides: Callable[..., None]
) -> None:
    config_overrides(REDIS_KEY_PREFIX=prefix)
    server = PubSubServer()
    client = FakePubSubRedisCluster(server, {redis_name: OWNING_NODE}) if cluster else FakePubSubRedis(server)
    topic = ShardedRedisBroadcastChannel(client).topic("orders")

    assert topic.as_subscriber() is topic
    with topic.as_subscriber().subscribe() as subscription:
        topic.as_producer().publish(b"event")
        assert subscription.receive(timeout=GUARD_SECONDS) == b"event"

    assert server.published == [("spublish", redis_name, b"event"), ("spublish", redis_name, SIG_CLOSE)]
    (pubsub,) = server.connections
    assert pubsub.commands == [("ssubscribe", redis_name), ("sunsubscribe", redis_name), ("close",)]
    # Without a target node, cluster reads busy-loop. Asking a cluster to ignore subscribe messages
    # makes redis-py drop every message.
    assert {(read.command, read.ignore_subscribe_messages, read.target_node) for read in pubsub.reads} == {
        ("get_sharded_message", False, OWNING_NODE if cluster else None)
    }
    assert 1 < pubsub.reads[0].timeout <= 2
    assert set(pubsub.reads[1:]) == {
        PubSubRead("get_sharded_message", False, timeout=1, target_node=OWNING_NODE if cluster else None)
    }
