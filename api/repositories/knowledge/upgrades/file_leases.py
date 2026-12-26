"""Physical-retention checks for legacy files captured by an upgrade snapshot."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from contextlib import suppress
from datetime import datetime, timedelta

import sqlalchemy as sa
from sqlalchemy.orm import Session, aliased, sessionmaker

from libs.datetime_utils import naive_utc_now
from models.knowledge_fs import KnowledgeFSUpgradeFileLease, KnowledgeFSUpgradeFileLeaseStatus, KnowledgeFSUpgradeJob
from models.model import UploadFile
from repositories.file.upload_file_reclamation import SQLAlchemyUploadFileReclaimer

logger = logging.getLogger(__name__)


def reserve_upgrade_file_cleanup(
    session: Session,
    upload_file_ids: Iterable[str],
    *,
    now: datetime | None = None,
) -> set[str]:
    """Persist cleanup intent for files whose active migration lease blocks deletion."""

    requested_at = now or naive_utc_now()
    normalized_ids = frozenset(str(upload_file_id) for upload_file_id in upload_file_ids if upload_file_id)
    if not normalized_ids:
        return set()
    leases = list(
        session.scalars(
            sa.select(KnowledgeFSUpgradeFileLease)
            .where(
                KnowledgeFSUpgradeFileLease.old_upload_file_id.in_(normalized_ids),
                KnowledgeFSUpgradeFileLease.status == KnowledgeFSUpgradeFileLeaseStatus.ACTIVE,
                KnowledgeFSUpgradeFileLease.expires_at > requested_at,
            )
            .order_by(KnowledgeFSUpgradeFileLease.id)
            .with_for_update()
        )
    )
    for lease in leases:
        if lease.cleanup_requested_at is None:
            lease.cleanup_requested_at = requested_at
    return {lease.old_upload_file_id for lease in leases}


def release_upgrade_file_lease(
    session: Session,
    *,
    job_id: str,
    upload_file_id: str,
    now: datetime | None = None,
) -> None:
    """Record release only. The committed cleanup request drives the periodic sweep."""
    lease = session.scalar(
        sa.select(KnowledgeFSUpgradeFileLease)
        .where(
            KnowledgeFSUpgradeFileLease.job_id == job_id,
            KnowledgeFSUpgradeFileLease.old_upload_file_id == upload_file_id,
        )
        .with_for_update()
    )
    if lease is None:
        return
    lease.status = KnowledgeFSUpgradeFileLeaseStatus.RELEASED
    lease.released_at = now or naive_utc_now()


class SQLAlchemyUpgradeFileCleanup:
    """Release leases and reclaim unreferenced files in the same transaction."""

    def __init__(
        self,
        session_maker: sessionmaker[Session],
        reclaimer: SQLAlchemyUploadFileReclaimer,
        delete_blob: Callable[[str], None],
    ) -> None:
        self._session_maker = session_maker
        self._reclaimer = reclaimer
        self._delete_blob = delete_blob

    def pending_cleanup(self, *, limit: int, now: datetime) -> list[str]:
        with self._session_maker() as session:
            candidate = aliased(KnowledgeFSUpgradeFileLease)
            blocking = aliased(KnowledgeFSUpgradeFileLease)
            return list(
                session.scalars(
                    sa.select(candidate.old_upload_file_id)
                    .where(
                        candidate.cleanup_requested_at <= now,
                        ~sa.exists(
                            sa.select(blocking.id).where(
                                blocking.old_upload_file_id == candidate.old_upload_file_id,
                                blocking.status == KnowledgeFSUpgradeFileLeaseStatus.ACTIVE,
                                blocking.expires_at > now,
                            )
                        ),
                    )
                    .group_by(candidate.old_upload_file_id)
                    .order_by(sa.func.min(candidate.cleanup_requested_at), candidate.old_upload_file_id)
                    .limit(limit)
                )
            )

    def defer_cleanup(self, upload_file_id: str, retry_at: datetime) -> None:
        with self._session_maker.begin() as session:
            session.execute(
                sa.update(KnowledgeFSUpgradeFileLease)
                .where(
                    KnowledgeFSUpgradeFileLease.old_upload_file_id == upload_file_id,
                    KnowledgeFSUpgradeFileLease.cleanup_requested_at.is_not(None),
                )
                .values(cleanup_requested_at=retry_at)
            )

    def cleanup_file(self, upload_file_id: str, now: datetime) -> bool:
        """Commit a durable key with metadata removal and acknowledge storage separately."""
        committed: list[str] = []
        with self._session_maker.begin() as session:
            lease = KnowledgeFSUpgradeFileLease
            rows = session.execute(
                sa.select(lease, KnowledgeFSUpgradeJob.tenant_id)
                .join(KnowledgeFSUpgradeJob, KnowledgeFSUpgradeJob.id == lease.job_id)
                .where(lease.old_upload_file_id == upload_file_id)
                .order_by(lease.id)
                .with_for_update(of=lease)
            ).all()
            if not any(row.cleanup_requested_at is not None and row.cleanup_requested_at <= now for row, _ in rows):
                return False
            for row, _ in rows:
                if row.status == KnowledgeFSUpgradeFileLeaseStatus.ACTIVE:
                    if row.expires_at > now:
                        return False
                    row.status = KnowledgeFSUpgradeFileLeaseStatus.EXPIRED
            session.flush()
            key = next((row.pending_blob_key for row, _ in rows if row.pending_blob_key), None)
            newly_removed = False
            if key is None:
                file = session.scalar(
                    sa.select(UploadFile)
                    .where(UploadFile.id == upload_file_id, UploadFile.tenant_id == rows[0].tenant_id)
                    .with_for_update()
                )
                if file is None:
                    for row, _ in rows:
                        row.cleanup_requested_at = None
                    return False
                newly_removed = bool(
                    self._reclaimer.delete_unreferenced_files_in_session(
                        session, tenant_id=rows[0].tenant_id, file_ids=[upload_file_id], delete_blob=committed.append
                    )
                )
                if newly_removed:
                    key = file.key
            for row, _ in rows:
                row.cleanup_requested_at = now + timedelta(minutes=1)
                row.pending_blob_key = key

        if key and (not newly_removed or key in committed):
            try:
                self._delete_blob_and_ack(upload_file_id, key)
            except Exception:
                logger.exception("Deferred blob deletion will retry for upload %s", upload_file_id)
        return newly_removed

    def _delete_blob_and_ack(self, upload_file_id: str, key: str) -> None:
        """Called after commit or on redelivery. An interrupted deletion remains eligible for retry."""
        with suppress(FileNotFoundError):
            self._delete_blob(key)
        with self._session_maker.begin() as session:
            lease = KnowledgeFSUpgradeFileLease
            session.execute(
                sa.update(lease)
                .where(lease.old_upload_file_id == upload_file_id, lease.pending_blob_key == key)
                .values(pending_blob_key=None, cleanup_requested_at=None)
            )
