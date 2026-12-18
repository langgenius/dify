"""The shared reclaimer preserves tenant-owned uploads with unreleased BYOA leases."""

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from libs.datetime_utils import naive_utc_now
from models.external_agent import ExternalAgentFileLease
from models.model import UploadFile
from repositories.file.upload_file_repository import UploadFileRepository
from services.file_adapters import build_upload_file_reclaimer


@pytest.mark.usefixtures("enable_online_upload_file_reclamation")
def test_reclaimer_checks_live_external_agent_leases(sqlite_session_factory: sessionmaker[Session]) -> None:
    """Reclaim released or unowned candidates and retain planned and committed leases."""
    tenant_id, foreign_tenant_id = str(uuid4()), str(uuid4())
    owner_id = str(uuid4())
    now = naive_utc_now()
    protected_names = {"planned", "committed", "expired"}
    reclaimable_names = {"released", "foreign-lease", "no-lease"}
    with sqlite_session_factory.begin() as session:
        uploads = {
            name: UploadFile(
                tenant_id=tenant_id,
                storage_type=StorageType.LOCAL,
                key=f"upload_files/{tenant_id}/{name}.txt",
                name=f"{name}.txt",
                size=4,
                extension="txt",
                mime_type="text/plain",
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by=owner_id,
                created_at=now,
                used=False,
            )
            for name in protected_names | reclaimable_names
        }
        session.add_all(uploads.values())
        ids = {name: upload.id for name, upload in uploads.items()}
        keys = {name: upload.key for name, upload in uploads.items()}
        session.add_all(
            ExternalAgentFileLease(
                id=str(uuid4()),
                tenant_id=foreign_tenant_id if name == "foreign-lease" else tenant_id,
                file_id=ids[name],
                owner_id=owner_id,
                purpose="input" if name == "planned" else "output",
                write_state="planned" if name == "planned" else "committed",
                expires_at=now - timedelta(seconds=1) if name == "expired" else now + timedelta(hours=1),
                released_at=now if name == "released" else None,
            )
            for name in uploads.keys() - {"no-lease"}
        )

    reclaimer = build_upload_file_reclaimer(
        session_factory=sqlite_session_factory,
        files=UploadFileRepository(session_factory=sqlite_session_factory),
    )
    deleted_blobs: list[str] = []
    reclaimed = reclaimer.delete_unreferenced_files(
        tenant_id=tenant_id,
        file_ids=tuple(ids.values()),
        delete_blob=deleted_blobs.append,
    )

    assert set(reclaimed) == {ids[name] for name in reclaimable_names}
    assert sorted(deleted_blobs) == sorted(keys[name] for name in reclaimable_names)
    with sqlite_session_factory() as session:
        remaining = session.scalars(select(UploadFile.id).where(UploadFile.tenant_id == tenant_id))
        assert set(remaining) == {ids[name] for name in protected_names}
