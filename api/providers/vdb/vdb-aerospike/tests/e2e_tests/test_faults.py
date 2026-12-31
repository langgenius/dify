"""Operational-failure assurance (ported from the standalone behavioral
suite): an operational failure must surface as an error, never as a
successful empty result.
"""

import time
import uuid

import pytest
from aerospike_sdk.exceptions import ConnectionError
from dify_vdb_aerospike import AerospikeVector, load_config

EMB = [0.1, 0.2, 0.3, 0.4]
TIMEOUT_BOUND_S = 30.0


def _dead_adapter():
    """An adapter bound to an unreachable endpoint. Deliberately NOT
    registered with adapter_factory cleanup: it never writes, so there is
    nothing to delete."""
    return AerospikeVector(
        f"dead_{uuid.uuid4().hex}",
        dataset_id=f"ds_{uuid.uuid4().hex}",
        config=load_config(
            {
                "AEROSPIKE_HOST": "127.0.0.1",
                "AEROSPIKE_PORT": "1",  # port 1: unreachable
                "AEROSPIKE_NAMESPACE": "test",
                "AEROSPIKE_SET": "dify_vdb_test",
            }
        ),
    )


def test_unavailable_server(adapter_factory, make_document):
    """Writes against an unreachable endpoint must raise, not succeed
    silently. A separate adapter bound to a dead endpoint is used so the
    shared healthy connection is untouched."""
    adapter_factory()  # gate: require the disposable endpoint
    with pytest.raises(ConnectionError):
        _dead_adapter().add_texts([make_document("dead1")], [EMB])


def test_timeout_bounded(adapter_factory, make_document):
    """Connection failure is surfaced within a bounded wall clock for both
    writes and query-path operations."""
    adapter_factory()  # gate: require the disposable endpoint
    dead = _dead_adapter()
    started = time.monotonic()
    with pytest.raises(ConnectionError):
        dead.add_texts([make_document("t1")], [EMB])
    assert time.monotonic() - started < TIMEOUT_BOUND_S
    started = time.monotonic()
    with pytest.raises(ConnectionError):
        dead.delete()
    assert time.monotonic() - started < TIMEOUT_BOUND_S


def test_batch_delete_failures_surface(adapter_factory, aerospike_config):
    """A multi-key batch delete that the server cannot honour surfaces the
    in-stream per-key failures as AerospikeError (count + first key), not a
    silent success. Uses a nonexistent namespace so every key fails."""
    from aerospike_sdk.exceptions import AerospikeError

    adapter_factory()  # gate: require the disposable endpoint
    dead_ns = _dead_adapter_ns(aerospike_config, "nosuchns")
    with pytest.raises(AerospikeError, match="2/2") as excinfo:
        dead_ns.delete_by_ids(["gone1", "gone2"])
    assert dead_ns._pk("gone1") in str(excinfo.value)


def _dead_adapter_ns(aerospike_config, namespace):
    """An adapter bound to a namespace the server does not have."""
    return AerospikeVector(
        f"deadns_{uuid.uuid4().hex}",
        dataset_id=f"ds_{uuid.uuid4().hex}",
        config=load_config(
            {
                "AEROSPIKE_HOST": aerospike_config.host,
                "AEROSPIKE_PORT": str(aerospike_config.port),
                "AEROSPIKE_NAMESPACE": namespace,
                "AEROSPIKE_SET": aerospike_config.set_,
            }
        ),
    )
