import pytest
from dify_vdb_aerospike.config import load_config
from dify_vdb_aerospike.connection import close_all, get_session


@pytest.fixture(autouse=True)
def clean_connections():
    close_all()
    yield
    close_all()


class _FakeCluster:
    def __init__(self, *, vector=True, top_k=True):
        self.vector = vector
        self.top_k = top_k
        self.close_calls = 0
        self.session_behavior = None
        self.session = object()

    def supports_vector(self):
        return self.vector

    def supports_query_top_k(self):
        return self.top_k

    def create_session(self, behavior):
        self.session_behavior = behavior
        return self.session

    def close(self):
        self.close_calls += 1


class _FakeClusterDefinition:
    instances = []
    next_cluster = None

    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        self.tls_calls = []
        self.credentials = None
        self.cluster = type(self).next_cluster or _FakeCluster()
        type(self).next_cluster = None
        type(self).instances.append(self)

    def with_tls_config(self, **kwargs):
        self.tls_calls.append(kwargs)
        return self

    def with_native_credentials(self, user, password):
        self.credentials = (user, password)
        return self

    def connect(self):
        return self.cluster


@pytest.fixture
def cluster_definition(monkeypatch):
    _FakeClusterDefinition.instances = []
    _FakeClusterDefinition.next_cluster = None
    monkeypatch.setattr("aerospike_sdk.sync.ClusterDefinition", _FakeClusterDefinition)
    return _FakeClusterDefinition


def test_tls_config_uses_staged_keyword_api(cluster_definition):
    config = load_config(
        {
            "AEROSPIKE_TLS_ENABLED": "true",
            "AEROSPIKE_TLS_CA_FILE": "/ca.pem",
            "AEROSPIKE_TLS_NAME": "cluster-tls",
            "AEROSPIKE_TLS_CERT_FILE": "/client.pem",
            "AEROSPIKE_TLS_KEY_FILE": "/client.key",
        }
    )
    get_session(config)
    (definition,) = cluster_definition.instances
    assert definition.tls_calls == [
        {
            "tls_name": "cluster-tls",
            "ca_file": "/ca.pem",
            "client_cert_file": "/client.pem",
            "client_key_file": "/client.key",
        }
    ]


def test_tls_without_ca_file_passes_none_for_compiled_public_roots(cluster_definition):
    config = load_config({"AEROSPIKE_TLS_ENABLED": "true", "AEROSPIKE_TLS_NAME": "cluster-tls"})
    get_session(config)
    (definition,) = cluster_definition.instances
    assert definition.tls_calls[0]["ca_file"] is None
    assert definition.tls_calls[0]["tls_name"] == "cluster-tls"


def test_plaintext_connection_does_not_configure_tls(cluster_definition):
    get_session(load_config({}))
    (definition,) = cluster_definition.instances
    assert definition.tls_calls == []


def test_session_behavior_scopes_send_key_to_writes(cluster_definition):
    from aerospike_sdk.policy import Mode, OpKind, OpShape

    get_session(load_config({}))
    behavior = cluster_definition.instances[0].cluster.session_behavior
    write_batch = behavior.get_settings(OpKind.WRITE_RETRYABLE, OpShape.BATCH, Mode.AP)
    write_point = behavior.get_settings(OpKind.WRITE_RETRYABLE, OpShape.POINT, Mode.AP)
    non_retryable_point = behavior.get_settings(OpKind.WRITE_NON_RETRYABLE, OpShape.POINT, Mode.AP)
    read_point = behavior.get_settings(OpKind.READ, OpShape.POINT, Mode.AP)
    assert write_batch.send_key is True
    assert write_point.send_key is True
    assert non_retryable_point.send_key is True
    assert read_point.send_key is not True


@pytest.mark.parametrize(
    ("vector", "top_k", "missing"),
    [
        (False, True, "vector"),
        (True, False, "Top-K"),
        (False, False, "vector"),
    ],
)
def test_unsupported_cluster_fails_fast_closes_and_is_not_cached(cluster_definition, vector, top_k, missing):
    config = load_config({})
    for _ in range(2):
        cluster_definition.next_cluster = _FakeCluster(vector=vector, top_k=top_k)
        with pytest.raises(RuntimeError, match="Aerospike Server 8.2.1") as excinfo:
            get_session(config)
        definition = cluster_definition.instances[-1]
        assert missing in str(excinfo.value)
        assert definition.cluster.close_calls == 1
    assert len(cluster_definition.instances) == 2


def test_capability_failure_can_be_retried_after_upgrade(cluster_definition):
    config = load_config({})
    cluster_definition.next_cluster = _FakeCluster(vector=False, top_k=True)
    with pytest.raises(RuntimeError, match="vector"):
        get_session(config)

    cluster_definition.next_cluster = _FakeCluster(vector=True, top_k=True)
    session = get_session(config)
    second = cluster_definition.instances[-1]
    assert session is second.cluster.session
    assert second.cluster.close_calls == 0
    assert len(cluster_definition.instances) == 2


def test_credentials_still_use_native_auth(cluster_definition):
    config = load_config({"AEROSPIKE_USER": "user", "AEROSPIKE_PASSWORD": "secret"})
    get_session(config)
    assert cluster_definition.instances[0].credentials == ("user", "secret")


class _FakeThreadpool:
    def __init__(self):
        self.applied = []

    def apply(self, fn):
        self.applied.append(fn)
        return fn()


class _FakeHub:
    def __init__(self):
        self.threadpool = _FakeThreadpool()


def _patch_gevent(monkeypatch, *, socket_patched):
    import gevent
    import gevent.monkey

    hub = _FakeHub()
    monkeypatch.setattr(
        gevent.monkey, "is_module_patched", lambda module: socket_patched if module == "socket" else False
    )
    monkeypatch.setattr(gevent, "get_hub", lambda: hub)
    return hub


def test_connect_runs_on_gevent_threadpool_when_socket_patched(monkeypatch, cluster_definition):
    hub = _patch_gevent(monkeypatch, socket_patched=True)
    session = get_session(load_config({}))
    (definition,) = cluster_definition.instances
    assert hub.threadpool.applied == [definition.connect]
    assert session is definition.cluster.session


def test_connect_runs_directly_when_socket_not_patched(monkeypatch, cluster_definition):
    hub = _patch_gevent(monkeypatch, socket_patched=False)
    session = get_session(load_config({}))
    (definition,) = cluster_definition.instances
    assert hub.threadpool.applied == []
    assert session is definition.cluster.session


def test_get_session_does_not_hold_lock_during_connect(monkeypatch, cluster_definition):
    import dify_vdb_aerospike.connection as connection_mod

    config = load_config({})
    seen = {}
    original_connect = _FakeClusterDefinition.connect

    def checking_connect(self):
        seen["lock_held"] = connection_mod._lock.locked()
        seen["indexes_ready"] = connection_mod.indexes_ready(config)
        return original_connect(self)

    monkeypatch.setattr(_FakeClusterDefinition, "connect", checking_connect)
    get_session(config)
    assert seen == {"lock_held": False, "indexes_ready": False}


def test_concurrent_first_connect_closes_losing_cluster_and_returns_one_session(monkeypatch, cluster_definition):
    import threading

    config = load_config({})
    barrier = threading.Barrier(2)
    original_connect = _FakeClusterDefinition.connect

    def synced_connect(self):
        barrier.wait(timeout=5)
        return original_connect(self)

    monkeypatch.setattr(_FakeClusterDefinition, "connect", synced_connect)

    results = []
    errors = []

    def worker():
        try:
            results.append(get_session(config))
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert not errors
    assert len(results) == 2
    assert results[0] is results[1]
    instances = cluster_definition.instances
    assert len(instances) == 2
    assert sorted(definition.cluster.close_calls for definition in instances) == [0, 1]


_GEVENT_CHILD_SCRIPT = """
import sys

{patch_prologue}

import gevent

import aerospike_sdk.sync
from dify_vdb_aerospike.config import load_config
from dify_vdb_aerospike import connection


class FakeCluster:
    def supports_vector(self):
        return True

    def supports_query_top_k(self):
        return True

    def create_session(self, behavior):
        return object()

    def close(self):
        pass


class FakeDefinition:
    def __init__(self, *args, **kwargs):
        pass

    def with_tls_config(self, **kwargs):
        return self

    def with_native_credentials(self, user, password):
        return self

    def connect(self):
        monkey.get_original("time", "sleep")(0.1)
        return FakeCluster()


aerospike_sdk.sync.ClusterDefinition = FakeDefinition

config = load_config({{}})


def connecting():
    connection.get_session(config)


def checking():
    gevent.sleep(0.05)
    connection.indexes_ready(config)


jobs = [gevent.spawn(connecting), gevent.spawn(checking)]
gevent.joinall(jobs, timeout=4, raise_error=True)
if any(not job.ready() for job in jobs):
    print("deadlock: greenlets did not finish", file=sys.stderr)
    sys.exit(1)
"""

_PATCH_PROLOGUES = {
    "patch_socket_only": ("from gevent import monkey\nmonkey.patch_socket()\n"),
    "import_before_patch_all": (
        "from dify_vdb_aerospike import connection as _early_import\nfrom gevent import monkey\nmonkey.patch_all()\n"
    ),
}


@pytest.mark.parametrize("scenario", sorted(_PATCH_PROLOGUES))
def test_gevent_connect_does_not_deadlock_with_unpatched_lock(scenario):
    import os
    import subprocess
    import sys
    from pathlib import Path

    api_dir = Path(__file__).resolve().parents[7]
    assert (api_dir / "core").is_dir()
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(api_dir), env.get("PYTHONPATH", "")])
    script = _GEVENT_CHILD_SCRIPT.format(patch_prologue=_PATCH_PROLOGUES[scenario])
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=env,
        timeout=5,
    )
    assert result.returncode == 0, (
        f"scenario {scenario} exited {result.returncode}\nstdout: {result.stdout}\nstderr: {result.stderr}"
    )
