"""Revision and immutable operation records for the Composer draft boundary."""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from libs.datetime_utils import naive_utc_now
from models.base import TypeBase
from models.types import StringUUID


class ComposerDraftRevision(TypeBase, kw_only=True):
    __tablename__ = "composer_draft_revisions"

    tenant_id: Mapped[str] = mapped_column(StringUUID, primary_key=True)
    scope: Mapped[str] = mapped_column(sa.String(48), primary_key=True)
    revision: Mapped[str] = mapped_column(StringUUID)
    managed: Mapped[bool] = mapped_column(sa.Boolean)


class ComposerCandidateOperation(TypeBase, kw_only=True):
    __tablename__ = "composer_candidate_operations"

    tenant_id: Mapped[str] = mapped_column(StringUUID, primary_key=True)
    scope: Mapped[str] = mapped_column(sa.String(48), primary_key=True)
    account_id: Mapped[str] = mapped_column(StringUUID, primary_key=True)
    operation_digest: Mapped[str] = mapped_column(sa.String(64), primary_key=True)
    candidate_agent_id: Mapped[str] = mapped_column(StringUUID)
    candidate_kind: Mapped[str] = mapped_column(sa.String(32))
    expected_revision: Mapped[str] = mapped_column(sa.String(36))
    result_revision: Mapped[str] = mapped_column(StringUUID)
    applied: Mapped[bool] = mapped_column(sa.Boolean)
    created_at: Mapped[datetime] = mapped_column(sa.DateTime, default_factory=naive_utc_now)
