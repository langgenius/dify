"""Shared-connection lifecycle against a real server.

Migrated from the original offline tests that stubbed the connect call.
The close-failure paths those tests covered (ExceptionGroup aggregation,
attempting every cluster, reconnect after a failed close) are not
reproducible with a real cluster — ``cluster.close()`` is idempotent — so
they are intentionally absent here.
"""

import dataclasses
import uuid

from dify_vdb_aerospike import connection


def _other_config(config):
    return dataclasses.replace(config, set_=f"other_{uuid.uuid4().hex[:10]}")


def test_session_reused_per_config(aerospike_config):
    """Same config returns the identical live session; a different config
    gets its own."""
    session = connection.get_session(aerospike_config)
    assert connection.get_session(aerospike_config) is session
    assert connection.get_session(_other_config(aerospike_config)) is not session


def test_indexes_ready_flag_lifecycle(aerospike_config):
    """Readiness starts false, is set by mark_indexes_ready, and is discarded
    with the connection by close_all (a reconnect is not ready)."""
    assert not connection.indexes_ready(aerospike_config)
    session = connection.get_session(aerospike_config)
    assert not connection.indexes_ready(aerospike_config)
    connection.mark_indexes_ready(aerospike_config, session)
    assert connection.indexes_ready(aerospike_config)
    connection.close_all()
    assert not connection.indexes_ready(aerospike_config)
    connection.get_session(aerospike_config)
    assert not connection.indexes_ready(aerospike_config)


def test_stale_session_cannot_mark_new_connection(aerospike_config):
    """A session captured before close_all cannot flag the reconnected entry."""
    stale = connection.get_session(aerospike_config)
    connection.close_all()
    fresh = connection.get_session(aerospike_config)
    assert fresh is not stale
    connection.mark_indexes_ready(aerospike_config, stale)
    assert not connection.indexes_ready(aerospike_config)
    connection.mark_indexes_ready(aerospike_config, fresh)
    assert connection.indexes_ready(aerospike_config)


def test_close_all_empties_registry_and_reconnects(aerospike_config):
    """close_all clears the process registry; the next get_session lazily
    connects again."""
    connection.get_session(aerospike_config)
    assert connection._shared != {}
    connection.close_all()
    assert connection._shared == {}
    connection.get_session(aerospike_config)  # reconnects without error


def test_configs_tracked_independently(aerospike_config):
    """Readiness is tracked per (config, pid): marking one config does not
    touch another."""
    other = _other_config(aerospike_config)
    connection.mark_indexes_ready(aerospike_config, connection.get_session(aerospike_config))
    assert connection.indexes_ready(aerospike_config)
    assert not connection.indexes_ready(other)
    connection.get_session(other)
    assert not connection.indexes_ready(other)
