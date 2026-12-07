"""CI-only key isolation checks on disposable Redis and Redis Cluster instances."""

from __future__ import annotations

import socket
import time
from collections.abc import Iterator

import pytest
import redis
from redis.cluster import RedisCluster
from testcontainers.redis import RedisContainer

from extensions.ext_redis import RedisClientWrapper
from graphon.engine.command import AbortCommand, RedisChannel
from tests.helpers.unit.config_override import config_overrides_context


@pytest.fixture(scope="module")
def single_node_cluster() -> Iterator[RedisCluster[bytes]]:
    """Yield a Cluster whose single primary serves every slot."""
    command = (
        "redis-server --port 6379 --cluster-enabled yes --cluster-config-file nodes.conf "
        "--cluster-node-timeout 5000 --appendonly no --protected-mode no"
    )
    with RedisContainer(image="redis:7-alpine").with_command(command) as container:
        host, port = container.get_container_host_ip(), int(container.get_exposed_port(6379))
        announced_ip = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)[0][4][0]
        with redis.Redis(host=host, port=port) as node:
            node.config_set("cluster-announce-ip", announced_ip)
            node.config_set("cluster-announce-port", port)
            node.execute_command("CLUSTER", "ADDSLOTSRANGE", 0, 16383)
            deadline = time.monotonic() + 5.0
            ready = False
            while time.monotonic() < deadline and not ready:
                info = node.execute_command("CLUSTER", "INFO")
                info_text = info.decode() if isinstance(info, bytes) else str(info)
                ready = "cluster_state:ok" in info_text
                if not ready:
                    time.sleep(0.05)
            assert ready, "Redis cluster did not become ready in time"
        with RedisCluster(host=host, port=port) as client:
            yield client


def test_prefixed_scan_can_delete_binary_keys(application_redis: RedisClientWrapper) -> None:
    raw = application_redis._require_client()
    with config_overrides_context(REDIS_KEY_PREFIX="app[1]*?"):
        application_redis.set("item", "target")
        raw.set("app1xy:item", "sibling")

        assert list(application_redis.scan_iter(match="*")) == [b"item"]
        assert application_redis.keys("*") == [b"item"]
        application_redis.delete(*application_redis.scan_iter(match="*"))
        assert not application_redis.exists("item")
        assert raw.get("app1xy:item") == b"sibling"


@pytest.mark.parametrize("transaction", [True, False], ids=["transaction", "batch"])
def test_prefixed_pipelines_and_mget_use_physical_names(
    application_redis: RedisClientWrapper, transaction: bool
) -> None:
    with config_overrides_context(REDIS_KEY_PREFIX="enterprise-a"):
        with application_redis.pipeline(transaction=transaction) as pipe:
            pipe.set("alpha", "one")
            pipe.set("beta", "two")
            pipe.execute()

        assert application_redis.mget(["alpha", "beta"]) == [b"one", b"two"]
        assert set(application_redis._require_client().keys()) == {b"enterprise-a:alpha", b"enterprise-a:beta"}


def test_prefixed_graphon_redis_channel_round_trips(application_redis: RedisClientWrapper) -> None:
    channel_key = "engine-command"
    with config_overrides_context(REDIS_KEY_PREFIX="enterprise-a"):
        channel = RedisChannel(application_redis, channel_key)
        channel.send_command(AbortCommand(reason="stop"))

        assert set(application_redis._require_client().keys()) == {
            b"enterprise-a:engine-command",
            b"enterprise-a:engine-command:pending",
        }
        assert channel.fetch_commands() == [AbortCommand(reason="stop")]
        assert not application_redis.exists(channel_key)


def test_prefixed_same_slot_transaction_on_redis_cluster(single_node_cluster: RedisCluster[bytes]) -> None:
    redis_client = RedisClientWrapper()
    redis_client.initialize(single_node_cluster)
    payload, counter = "cluster-tx:{job}:payload", "cluster-tx:{job}:counter"
    prefix = "enterprise-a"
    with config_overrides_context(REDIS_KEY_PREFIX=prefix):
        with redis_client.pipeline(transaction=True) as pipe:
            pipe.set(payload, "ready")
            pipe.set(counter, 0)
            pipe.expire(payload, 60)
            assert pipe.execute() == [True, True, True]

    physical_payload, physical_counter = f"{prefix}:{payload}".encode(), f"{prefix}:{counter}".encode()
    assert single_node_cluster.mget([physical_payload, physical_counter]) == [b"ready", b"0"]
    assert 0 < single_node_cluster.ttl(physical_payload) <= 60
