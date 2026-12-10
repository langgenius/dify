"""Receipts for effective Billing Apps capacity changes, owned by the workspace."""

from datetime import datetime, timedelta

from sqlalchemy import BigInteger, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from models.base import TypeBase
from models.types import StringUUID


class AppQuotaTransition(TypeBase, kw_only=True):
    __tablename__ = "app_quota_transitions"
    __table_args__ = (UniqueConstraint("tenant_id", "revision", name="app_quota_transition_revision_key"),)

    tenant_id: Mapped[str] = mapped_column(StringUUID, primary_key=True)
    transition_id: Mapped[str] = mapped_column(StringUUID, primary_key=True)
    revision: Mapped[int] = mapped_column(BigInteger)
    effective_at: Mapped[datetime]
    target_limit: Mapped[int | None] = mapped_column(BigInteger)
    disable_excess: Mapped[bool]
    disabled_apps: Mapped[int]
    disabled_agents: Mapped[int]
    confirmed_at: Mapped[datetime | None] = mapped_column(default=None)

    @property
    def adjustment_deadline(self) -> datetime | None:
        """Only the original disablement opens a window; neither replay nor confirmation extends it."""
        if self.disabled_apps or self.disabled_agents:
            return self.effective_at + timedelta(days=7)
        return None
