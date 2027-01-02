"""Invalidate KnowledgeFS caches after a tenant binding change becomes durable.

Only ORM changes to the TiDB binding itself participate. Savepoints can flush
changes, but the outer transaction alone may make them visible to Redis.
"""

import logging
from uuid import UUID, uuid4

from sqlalchemy import Connection, event, inspect
from sqlalchemy.orm import Mapper, Session, SessionTransaction, object_session

from configs import dify_config
from extensions.ext_redis import redis_client
from extensions.redis_names import serialize_redis_name
from models.dataset import TidbAuthBinding

logger = logging.getLogger(__name__)
_PENDING = "knowledge_fs.pending_tidb_invalidations"


def _publish(tenant_id: str) -> None:
    """Fence in-flight fills before notifying subscribers. The cache TTL bounds missed notifications."""
    try:
        tenant = str(UUID(tenant_id))
        redis_client.set(f"knowledge_fs:tidb_binding:v1:{tenant}", f"!{uuid4().hex}", ex=600)
        redis_client.publish(serialize_redis_name("knowledge_fs:tidb_binding:invalidate:v1"), tenant)
    except Exception:
        # A committed mutation must not appear to fail. Redis errors can contain credentials.
        logger.warning("KnowledgeFS TiDB binding invalidation failed")


def _committed(session: Session) -> None:
    """Merge a released savepoint into its parent, or publish the committed outer transaction once."""
    tx = session.get_nested_transaction() or session.get_transaction()
    pending: dict[SessionTransaction, set[str]] = session.info.get(_PENDING, {})
    if tx is None or tx not in pending:
        return
    affected = pending.pop(tx)
    if tx.parent is not None:
        pending.setdefault(tx.parent, set()).update(affected)
    else:
        for tenant_id in affected:
            _publish(tenant_id)


def _ended(session: Session, transaction: SessionTransaction) -> None:
    """Discard a rolled-back or closed transaction without touching its parent or a reused session."""
    session.info.get(_PENDING, {}).pop(transaction, None)


def _record(mapper: Mapper[TidbAuthBinding], connection: Connection, binding: TidbAuthBinding) -> None:
    """Remember both owners of a flushed binding, including a previous owner on reassignment."""
    if dify_config.VECTOR_STORE != "tidb_on_qdrant":
        return
    session = object_session(binding)
    if session is None:
        return
    tx = session.get_nested_transaction() or session.get_transaction()
    if tx is None:
        return
    previous = inspect(binding).attrs.tenant_id.history.deleted
    affected = {tenant for tenant in (*previous, binding.tenant_id) if tenant}
    if affected:
        if not event.contains(session, "after_commit", _committed):
            event.listen(session, "after_commit", _committed)
            event.listen(session, "after_transaction_end", _ended)
        session.info.setdefault(_PENDING, {}).setdefault(tx, set()).update(affected)


def install() -> None:
    """Register once for all TiDB writers, including workers without a binding decryption key."""
    if dify_config.VECTOR_STORE != "tidb_on_qdrant":
        return
    for name in ("after_insert", "after_update", "after_delete"):
        if not event.contains(TidbAuthBinding, name, _record):
            event.listen(TidbAuthBinding, name, _record)
