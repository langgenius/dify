"""Canonical KnowledgeFS authorization locks and bounded admission waits."""

from __future__ import annotations

import math

import sqlalchemy as sa
from sqlalchemy.orm import Session

from models.knowledge_fs import KnowledgeFSAuthorizationRevision, KnowledgeFSControlSpace

_POSTGRES_TIMEOUT_SQLSTATES = frozenset({"55P03", "57014"})


def lock_control_space(
    session: Session,
    *,
    tenant_id: str,
    control_space_id: str,
    shared: bool = False,
) -> KnowledgeFSControlSpace | None:
    """Lock one tenant control-space row.

    Preconditions: the caller is inside a transaction. Writers take an
    exclusive lock before any authorization or binding row; issuance takes a
    shared lock so concurrent readers of one Space do not queue behind each
    other. Postconditions: on PostgreSQL the row remains locked until commit
    or rollback; dialects without row locks ignore the clause.
    """
    return session.scalar(
        sa.select(KnowledgeFSControlSpace)
        .where(
            KnowledgeFSControlSpace.tenant_id == tenant_id,
            KnowledgeFSControlSpace.id == control_space_id,
        )
        .with_for_update(read=shared)
    )


def lock_authorization_revision(
    session: Session,
    *,
    tenant_id: str,
    control_space_id: str,
    shared: bool = False,
) -> KnowledgeFSAuthorizationRevision | None:
    """Lock one Space authorization revision in the canonical lock order.

    Preconditions: the caller already locked the owning control-space row
    with ``lock_control_space`` in this transaction. Postconditions: the
    returned revision is locked for the rest of the transaction.
    """
    return session.scalar(
        sa.select(KnowledgeFSAuthorizationRevision)
        .where(
            KnowledgeFSAuthorizationRevision.tenant_id == tenant_id,
            KnowledgeFSAuthorizationRevision.control_space_id == control_space_id,
        )
        .with_for_update(read=shared)
    )


def configure_postgres_wait_timeouts(session: Session, *, timeout_seconds: float) -> None:
    """Bound lock and statement waits for the current PostgreSQL transaction.

    Preconditions: ``timeout_seconds`` is positive and the session is in a
    transaction. Postconditions: PostgreSQL local ``lock_timeout`` and
    ``statement_timeout`` equal the rounded-up budget in milliseconds; other
    dialects are unchanged and keep their connector defaults.
    """
    bind = session.get_bind()
    if bind.dialect.name != "postgresql":
        return
    wait_ms = max(1, math.ceil(timeout_seconds * 1000))
    value = f"{wait_ms}ms"
    session.execute(sa.text("SELECT set_config('lock_timeout', :value, true)"), {"value": value})
    session.execute(sa.text("SELECT set_config('statement_timeout', :value, true)"), {"value": value})


def is_postgres_timeout_error(error: BaseException) -> bool:
    """Return whether a DBAPI failure came from a lock or statement timeout.

    Preconditions: ``error`` is the exception raised by SQLAlchemy or its
    wrapped DBAPI cause. Postconditions: true only when the wrapped error
    reports PostgreSQL SQLSTATE 55P03 or 57014.
    """
    orig = getattr(error, "orig", None)
    state = getattr(orig, "pgcode", None) or getattr(orig, "sqlstate", None)
    return state in _POSTGRES_TIMEOUT_SQLSTATES


__all__ = [
    "configure_postgres_wait_timeouts",
    "is_postgres_timeout_error",
    "lock_authorization_revision",
    "lock_control_space",
]
