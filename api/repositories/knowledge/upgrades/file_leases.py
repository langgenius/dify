"""Physical-retention checks for legacy files captured by an upgrade snapshot."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Session, aliased, sessionmaker

from libs.datetime_utils import naive_utc_now
from models.knowledge_fs import KnowledgeFSUpgradeFileLease, KnowledgeFSUpgradeFileLeaseStatus, KnowledgeFSUpgradeJob
from repositories.file.upload_file_reclamation import SQLAlchemyUploadFileReclaimer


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
        with self._session_maker.begin() as session:
            lease = KnowledgeFSUpgradeFileLease
            rows = session.execute(
                sa.select(lease, KnowledgeFSUpgradeJob.tenant_id)
                .join(KnowledgeFSUpgradeJob, KnowledgeFSUpgradeJob.id == lease.job_id)
                .where(lease.old_upload_file_id == upload_file_id)
                .order_by(lease.id)
                .with_for_update(of=lease)
            ).all()
            if not any(row.cleanup_requested_at is not None for row, _ in rows):
                return False
            for row, _ in rows:
                if row.status == KnowledgeFSUpgradeFileLeaseStatus.ACTIVE:
                    if row.expires_at > now:
                        return False
                    row.status = KnowledgeFSUpgradeFileLeaseStatus.EXPIRED
            for row, _ in rows:
                row.cleanup_requested_at = None
            session.flush()
            return bool(
                self._reclaimer.delete_unreferenced_files_in_session(
                    session, tenant_id=rows[0].tenant_id, file_ids=[upload_file_id], delete_blob=self._delete_blob
                )
            )
