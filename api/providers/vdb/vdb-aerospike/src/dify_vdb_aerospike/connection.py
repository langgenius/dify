"""Process-wide shared cluster and session.

Invariants: at most one live cluster per (config, pid); a forked worker never
reuses its parent's connection. Index readiness is part of the live
connection's state: it is tracked per (config, pid) entry and is discarded
with that entry by ``close_all``.
"""

from __future__ import annotations

import os
import threading
from itertools import starmap

from dify_vdb_aerospike.config import AerospikeConfig

_lock = threading.Lock()


class _Entry:
    __slots__ = ("cluster", "session", "indexes_ready")

    def __init__(self, cluster, session):
        self.cluster = cluster
        self.session = session
        self.indexes_ready = False


_shared: dict[tuple[AerospikeConfig, int], _Entry] = {}


def _missing_vector_capabilities(cluster) -> list[str]:
    """Return the vector-provider capabilities absent from ``cluster``."""
    missing = []
    if not cluster.supports_vector():
        missing.append("vector bins")
    if not cluster.supports_query_top_k():
        missing.append("Top-K ranking")
    return missing


def _connect_cluster(definition):
    """Connect ``definition`` without stalling a gevent hub's OS thread.

    When gevent monkey-patching is active, native Rust I/O inside
    ``definition.connect()`` bypasses patched Python sockets and would
    freeze sibling greenlets on the thread. Running ``connect()`` on
    gevent's native threadpool yields the hub while connecting.
    """
    try:
        import gevent
        from gevent import monkey
    except ImportError:
        return definition.connect()
    if monkey.is_module_patched("socket"):
        return gevent.get_hub().threadpool.apply(definition.connect)
    return definition.connect()


def _connect(config: AerospikeConfig):
    from aerospike_sdk import Behavior, Host
    from aerospike_sdk.policy import Settings
    from aerospike_sdk.sync import ClusterDefinition

    definition = ClusterDefinition(hosts=list(starmap(Host, config.seed_hosts)))
    if config.tls is not None:
        definition.with_tls_config(
            tls_name=config.tls.tls_name,
            ca_file=config.tls.ca_file,
            client_cert_file=config.tls.client_cert_file,
            client_key_file=config.tls.client_key_file,
        )
    if config.user is not None and config.password is not None:
        definition.with_native_credentials(config.user, config.password)
    cluster = _connect_cluster(definition)
    missing = _missing_vector_capabilities(cluster)
    if missing:
        cluster.close()
        raise RuntimeError(
            "Aerospike vector provider requires vector bins and Top-K ranking support "
            "(Aerospike Server 8.2.1+ on every node); missing: " + ", ".join(missing)
        )
    # send_key so record keys (and thus chunk doc_ids) are recoverable from query results.
    behavior = Behavior.DEFAULT.derive_with_changes("dify-vdb-aerospike", writes=Settings(send_key=True))
    return cluster, cluster.create_session(behavior)


def get_session(config: AerospikeConfig):
    """Return the shared session for ``config``, connecting lazily once.

    ``_connect`` runs outside ``_lock`` so a slow or yielding connect never
    blocks other registry operations or deadlocks a gevent hub when ``_lock``
    is an unpatched OS lock. If two callers race on the first connect for the
    same ``(config, pid)``, the losing cluster is closed immediately and both
    callers receive the winning entry's session.
    """
    key = (config, os.getpid())
    with _lock:
        entry = _shared.get(key)
        if entry is not None:
            return entry.session

    cluster, session = _connect(config)

    loser = None
    with _lock:
        entry = _shared.get(key)
        if entry is None:
            entry = _Entry(cluster, session)
            _shared[key] = entry
        else:
            loser = cluster
        result = entry.session
    if loser is not None:
        loser.close()
    return result


def indexes_ready(config: AerospikeConfig) -> bool:
    """Return whether indexes were verified for the live connection.

    Precondition: none; safe to call before any connection exists.
    Postcondition: returns True only when a live entry for (config, pid)
    exists and was marked ready via ``mark_indexes_ready``; returns False
    when there is no connection or it was never marked. No side effects.
    """
    with _lock:
        entry = _shared.get((config, os.getpid()))
        return entry is not None and entry.indexes_ready


def mark_indexes_ready(config: AerospikeConfig, session) -> None:
    """Mark the live connection for ``config`` as index-ready.

    Precondition: ``session`` is the object previously returned by
    ``get_session(config)`` and captured before index bootstrap ran.
    Postcondition: on success the live entry for (config, pid) is flagged
    ready. Failure behaviour: if there is no live entry, or the entry's
    session is not exactly ``session`` (a stale session from before
    ``close_all``), the call does nothing — readiness can never leak onto a
    different connection.
    """
    with _lock:
        entry = _shared.get((config, os.getpid()))
        if entry is not None and entry.session is session:
            entry.indexes_ready = True


def reset_indexes_ready(config: AerospikeConfig) -> None:
    """Clear the index-ready flag on the live connection for ``config``.

    Use when server-side state no longer matches the cached readiness — a
    query failing with ``INDEX_NOT_FOUND`` proves the server lost the index
    (wipe, drop, or recreation behind a live connection) even though this
    process verified it earlier. Clearing forces the next readiness check to
    re-run the bootstrap instead of trusting the stale flag.

    Precondition: none; safe to call before any connection exists.
    Postcondition: if a live entry exists for (config, pid), it is no longer
    marked ready; the connection itself is untouched. No side effects when
    there is no live entry.
    """
    with _lock:
        entry = _shared.get((config, os.getpid()))
        if entry is not None:
            entry.indexes_ready = False


def close_all() -> None:
    """Close every live cluster and empty the registry.

    Precondition: none; safe to call at any time.
    Postcondition: ``_shared`` is empty on both success and failure, and
    every previously registered cluster had ``close()`` attempted exactly
    once. On failure, all close() errors are raised together as an
    ``ExceptionGroup`` after every cluster has been attempted; a failing
    close never prevents the remaining clusters from being closed.
    """
    with _lock:
        entries = list(_shared.values())
        _shared.clear()
        errors = []
        for entry in entries:
            try:
                entry.cluster.close()
            except Exception as exc:
                errors.append(exc)
        if errors:
            raise ExceptionGroup("failed to close Aerospike clusters", errors)
