"""Persistence model for conversation-scoped, prefix-cache-ordered AgentLoop contexts."""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from libs.datetime_utils import naive_utc_now
from libs.uuid_utils import uuidv7

from .base import TypeBase
from .types import LongText, StringUUID


class ConversationAgentContext(TypeBase):
    """Durable append-only trajectory ledger for a Chatflow AgentLoop context namespace.

    Invariants:
    - Scoped by ``(tenant_id, app_id, conversation_id, context_id)`` via unique constraint.
    - ``epoch`` increments monotonically on explicit context reset/compaction; concurrent
      writers guard updates against ``epoch`` to avoid clobbering a compacted trajectory.
    """

    __tablename__ = "conversation_agent_contexts"
    __table_args__ = (
        sa.PrimaryKeyConstraint("id", name="conversation_agent_context_pkey"),
        sa.UniqueConstraint(
            "tenant_id",
            "app_id",
            "conversation_id",
            "context_id",
            name="conversation_agent_contexts_scope_uk",
        ),
    )

    id: Mapped[str] = mapped_column(StringUUID, init=False, default_factory=lambda: str(uuidv7()))
    tenant_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    app_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    conversation_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    context_id: Mapped[str] = mapped_column(sa.String(128), nullable=False)
    epoch: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)
    system_prompt_sha256: Mapped[str] = mapped_column(sa.String(64), nullable=False, default="")
    canonical_tools_digest: Mapped[str] = mapped_column(sa.String(64), nullable=False, default="")
    entries_json: Mapped[str] = mapped_column(LongText, nullable=False, default="[]")
    committed_entry_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)
    estimated_tokens: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)
    last_message_id: Mapped[str | None] = mapped_column(StringUUID, nullable=True, default=None)
    sandbox_state_key: Mapped[str | None] = mapped_column(sa.String(512), nullable=True, default=None)
    sandbox_status: Mapped[str] = mapped_column(sa.String(32), nullable=False, default="none")
    sandbox_last_active_at: Mapped[datetime | None] = mapped_column(sa.DateTime, nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(sa.DateTime, nullable=False, default_factory=naive_utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime, nullable=False, default_factory=naive_utc_now, onupdate=naive_utc_now
    )
