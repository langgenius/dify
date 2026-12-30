from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from unittest.mock import Mock

import grpc
import pytest
from dify_app_proto.application.v1 import application_pb2 as pb
from dify_app_proto.application.v1 import application_pb2_grpc as rpc

from adapters.app_runner import balancing, grpc_client
from configs import dify_config


def test_app_affinity_spills_under_load_and_drains_removed_replicas(monkeypatch: pytest.MonkeyPatch) -> None:
    ready = {"a", "b"}
    clock = 100.0
    monkeypatch.setattr(balancing, "monotonic", lambda: clock)
    monkeypatch.setattr(balancing, "resolve", lambda _host, _port: ready.copy())
    peers = {name: Mock(spec=grpc.Channel) for name in "abcd"}
    pool = balancing.ReplicaPool("runner", 50051, peers.__getitem__)
    with pool.acquire("hot") as first:
        with pool.acquire("hot") as second:
            assert first is not second
    with pool.acquire("hot") as again:
        assert first is again
        ready.update(("c", "d"))
        clock += 16
        with ExitStack() as stack:
            active = [stack.enter_context(pool.acquire("hot")) for _ in range(7)]
            assert all([first, *active].count(peer) == 2 for peer in peers.values())
        ready.clear()
        ready.update(("c", "d"))
        clock += 16
        with pool.acquire("hot") as new:
            assert new in (peers["c"], peers["d"])
        first.close.assert_not_called()
        second.close.assert_called_once()
    first.close.assert_called_once()


def test_rendezvous_only_moves_apps_to_added_replica(monkeypatch: pytest.MonkeyPatch) -> None:
    peers = {name: Mock(spec=grpc.Channel) for name in "abc"}

    def placement(names: str) -> list[grpc.Channel]:
        monkeypatch.setattr(balancing, "resolve", lambda _host, _port: set(names))
        pool = balancing.ReplicaPool("runner", 50051, peers.__getitem__)
        result = []
        for i in range(128):
            with pool.acquire(str(i)) as channel:
                result.append(channel)
        return result

    old, new = placement("ab"), placement("abc")
    assert set(new) == set(peers.values())
    assert all(a is b or b is peers["c"] for a, b in zip(old, new, strict=True))


class _Probe(rpc.ApplicationServiceServicer):
    def __init__(self, name: str) -> None:
        self.name = name

    def HealthCheck(self, request: pb.HealthCheckRequest, context: grpc.ServicerContext) -> pb.HealthCheckResponse:  # noqa: N802
        assert ("x-inner-api-key", "key") in context.invocation_metadata()
        assert request == pb.HealthCheckRequest()
        return pb.HealthCheckResponse(serving=True, runner_id=self.name)


def test_live_channels_follow_dns_without_interrupting_borrowers(monkeypatch: pytest.MonkeyPatch) -> None:
    ready: list[str] = []
    clock = 1.0
    monkeypatch.setattr(balancing, "monotonic", lambda: clock)
    monkeypatch.setattr(balancing, "resolve", lambda _host, _port: set(ready))
    monkeypatch.setattr(grpc_client, "_replicas", {})
    monkeypatch.setattr(dify_config, "APP_RUNNER_DNS_DISCOVERY", True)
    monkeypatch.setattr(dify_config, "APP_RUNNER_ALLOW_INSECURE_CHANNEL", True)
    with ThreadPoolExecutor(4) as executor, ExitStack() as servers:
        for i in range(4):
            server = grpc.server(executor)
            rpc.add_ApplicationServiceServicer_to_server(_Probe(str(i)), server)
            ready.append(f"127.0.0.1:{server.add_insecure_port('127.0.0.1:0')}")
            server.start()
            servers.callback(server.stop, 0)
        addresses = ready.copy()
        for size in (2, 4, 2):
            ready[:] = addresses[:size]
            clock += 16
            with ExitStack() as stack:
                clients = [
                    stack.enter_context(grpc_client.runner_application("runner:50051", "key", app_id="hot"))
                    for _ in range(size)
                ]
                assert {c.health_check().runner_id for c in clients} == {str(i) for i in range(size)}
        ready[:] = addresses[2:]
        clock += 16
        with grpc_client.runner_application("runner:50051", "key", app_id="hot") as client:
            assert client.health_check().runner_id in {"2", "3"}
