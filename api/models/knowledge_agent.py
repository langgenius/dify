"""Personal agents (Claude Code, Codex, any MCP client) reading Agent Knowledge Bases as a user.

A connection (``models.oauth.OAuthGrant``) is either an OAuth authorization of one MCP client or one
personal token. It belongs to one account in one workspace and covers the knowledge bases chosen
for it. Its bearer lives in ``oauth_access_tokens`` as a ``dfoa_`` account token whose ``grant_id``
names the connection (one row per connection, rotated in place), so it shares the account's token
list, revocation path and audit trail with the other account tokens while carrying only the
``knowledge:read`` scope.
"""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import func
from sqlalchemy.orm import Mapped, mapped_column

from .base import TypeBase
from .types import StringUUID


class KnowledgeAgentGrantSpace(TypeBase):
    """A knowledge base (control-space) chosen for a connection."""

    __tablename__ = "knowledge_agent_grant_spaces"
    __table_args__ = (
        sa.PrimaryKeyConstraint("grant_id", "control_space_id", name="knowledge_agent_grant_space_pkey"),
        sa.ForeignKeyConstraint(
            ["grant_id"], ["oauth_grants.id"], name="knowledge_agent_grant_space_grant_fk", ondelete="CASCADE"
        ),
    )

    grant_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    control_space_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    tenant_id: Mapped[str] = mapped_column(StringUUID, nullable=False)


class KnowledgeAgentWorkspaceSetting(TypeBase):
    """Workspace switch for personal agents. No row means the default: allowed."""

    __tablename__ = "knowledge_agent_workspace_settings"
    __table_args__ = (sa.PrimaryKeyConstraint("tenant_id", name="knowledge_agent_workspace_setting_pkey"),)

    tenant_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    enabled: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default=sa.text("true"), default=True)
    updated_by_account_id: Mapped[str | None] = mapped_column(StringUUID, nullable=True, default=None)
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
        init=False,
    )
