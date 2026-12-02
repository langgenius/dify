"""Physical-retention checks for legacy files captured by an upgrade snapshot."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Session, aliased, sessionmaker

from extensions.ext_storage import storage
from libs.datetime_utils import naive_utc_now
from models.knowledge_fs import KnowledgeFSUpgradeFileLease, KnowledgeFSUpgradeFileLeaseStatus
from models.model import UploadFile
from services.file_adapters import delete_upload_blob, reclaim_uploads_in_session


def active_upgrade_file_ids(
    session: Session,
    upload_file_ids: Iterable[str],
    *,
    now: datetime | None = None,
) -> set[str]:
    """Return source files whose physical deletion must wait for migration."""

    normalized_ids = frozenset(str(upload_file_id) for upload_file_id in upload_file_ids if upload_file_id)
    if not normalized_ids:
        return set()
    return set(
        session.scalars(
            sa.select(KnowledgeFSUpgradeFileLease.old_upload_file_id).where(
                KnowledgeFSUpgradeFileLease.old_upload_file_id.in_(normalized_ids),
                KnowledgeFSUpgradeFileLease.status == KnowledgeFSUpgradeFileLeaseStatus.ACTIVE,
                KnowledgeFSUpgradeFileLease.expires_at > (now or naive_utc_now()),
            )
        )
    )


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


def delete_unreferenced_uploads_in_session(
    session: Session,
    *,
    tenant_id: str,
    file_ids: Sequence[str],
    delete_blob: Callable[[str], None] = delete_upload_blob,
    scan_full_chat_history: bool = False,
) -> None:
    reserved = reserve_upgrade_file_cleanup(session, file_ids)
    reclaim_uploads_in_session(
        session,
        tenant_id=tenant_id,
        file_ids=[file_id for file_id in file_ids if file_id not in reserved],
        delete_blob=delete_blob,
        scan_full_chat_history=scan_full_chat_history,
    )


def _reclaim_released_upload(session: Session, upload_file_id: str) -> bool:
    upload = session.get(UploadFile, upload_file_id)
    if upload is None:
        return False
    return bool(
        reclaim_uploads_in_session(
            session,
            tenant_id=upload.tenant_id,
            file_ids=[upload_file_id],
            delete_blob=storage.delete,
            scan_full_chat_history=True,
        )
    )


def release_upgrade_file_lease(
    session: Session,
    *,
    job_id: str,
    upload_file_id: str,
    now: datetime | None = None,
) -> bool:
    """Release one lease and fulfill deferred cleanup after the last protection ends."""

    released_at = now or naive_utc_now()
    leases = list(
        session.scalars(
            sa.select(KnowledgeFSUpgradeFileLease)
            .where(KnowledgeFSUpgradeFileLease.old_upload_file_id == upload_file_id)
            .with_for_update()
        )
    )
    current = next((lease for lease in leases if lease.job_id == job_id), None)
    if current is None:
        return False
    current.status = KnowledgeFSUpgradeFileLeaseStatus.RELEASED
    current.released_at = released_at
    cleanup_requested = any(lease.cleanup_requested_at is not None for lease in leases)
    still_protected = any(
        lease.status == KnowledgeFSUpgradeFileLeaseStatus.ACTIVE and lease.expires_at > released_at for lease in leases
    )
    if not cleanup_requested or still_protected:
        return False
    return _reclaim_released_upload(session, upload_file_id)


def cleanup_deferred_upgrade_files(
    session_maker: sessionmaker[Session],
    *,
    limit: int = 100,
    now: datetime | None = None,
) -> int:
    """Retry bounded cleanup requests after abandoned migration leases expire."""

    cleanup_at = now or naive_utc_now()
    with session_maker() as session:
        candidate = aliased(KnowledgeFSUpgradeFileLease)
        blocking = aliased(KnowledgeFSUpgradeFileLease)
        upload_file_ids = list(
            session.scalars(
                sa.select(candidate.old_upload_file_id)
                .where(
                    candidate.cleanup_requested_at.is_not(None),
                    ~sa.exists(
                        sa.select(blocking.id).where(
                            blocking.old_upload_file_id == candidate.old_upload_file_id,
                            blocking.status == KnowledgeFSUpgradeFileLeaseStatus.ACTIVE,
                            blocking.expires_at > cleanup_at,
                        )
                    ),
                )
                .distinct()
                .limit(limit)
            )
        )
    cleaned = 0
    for upload_file_id in upload_file_ids:
        with session_maker.begin() as session:
            leases = list(
                session.scalars(
                    sa.select(KnowledgeFSUpgradeFileLease)
                    .where(KnowledgeFSUpgradeFileLease.old_upload_file_id == upload_file_id)
                    .with_for_update()
                )
            )
            for lease in leases:
                if lease.status == KnowledgeFSUpgradeFileLeaseStatus.ACTIVE and lease.expires_at <= cleanup_at:
                    lease.status = KnowledgeFSUpgradeFileLeaseStatus.EXPIRED
            if any(
                lease.status == KnowledgeFSUpgradeFileLeaseStatus.ACTIVE and lease.expires_at > cleanup_at
                for lease in leases
            ):
                continue
            cleaned += int(_reclaim_released_upload(session, upload_file_id))
            for lease in leases:
                lease.cleanup_requested_at = None
    return cleaned


__all__ = [
    "active_upgrade_file_ids",
    "cleanup_deferred_upgrade_files",
    "delete_unreferenced_uploads_in_session",
    "release_upgrade_file_lease",
    "reserve_upgrade_file_cleanup",
]
