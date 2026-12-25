from __future__ import annotations

from datetime import datetime
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from extensions.application_services.knowledge_fs import build_control_space_management
from models.knowledge_fs import (
    KnowledgeFSAuthorizationRevision,
    KnowledgeFSControlSpace,
    KnowledgeFSControlSpacePermission,
    KnowledgeFSControlSpacePermissionRole,
    KnowledgeFSControlSpaceState,
)
from services.knowledge_fs.control_space_commands import KnowledgeFSControlSpaceIntentConflictError
from services.knowledge_fs.spaces.intents import KnowledgeFSControlSpaceRegistration


@pytest.mark.parametrize(
    "sqlite_session",
    [
        (
            KnowledgeFSControlSpace,
            KnowledgeFSControlSpacePermission,
            KnowledgeFSAuthorizationRevision,
        )
    ],
    indirect=True,
)
def test_registration_and_replay_ensure_one_owner_permission(sqlite_session: Session) -> None:
    session_maker = sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)
    service = build_control_space_management(session_maker)
    registration = KnowledgeFSControlSpaceRegistration(
        tenant_id="tenant-1",
        owner_account_id="account-1",
        provisioning_key="provision-1",
        knowledge_space_id="space-1",
        knowledge_space_revision=7,
    )

    created, replayed = service.register(registration)
    with session_maker.begin() as session:
        session.get_one(KnowledgeFSControlSpace, created.id).knowledge_space_revision = 8
    replay, was_replayed = service.register(registration)
    assert replay.knowledge_space_revision == 8

    with session_maker() as session:
        permissions = tuple(session.scalars(select(KnowledgeFSControlSpacePermission)))
        revisions = tuple(session.scalars(select(KnowledgeFSAuthorizationRevision)))
    assert replayed is False
    assert was_replayed is True
    assert replay.id == created.id
    assert created.lifecycle_operation_id is not None
    assert UUID(created.lifecycle_operation_id).version == 5
    assert replay.lifecycle_operation_id == created.lifecycle_operation_id
    assert len(permissions) == 1
    assert permissions[0].control_space_id == created.id
    assert permissions[0].account_id == "account-1"
    assert permissions[0].role is KnowledgeFSControlSpacePermissionRole.OWNER
    assert len(revisions) == 1


@pytest.mark.parametrize(
    "sqlite_session",
    [(KnowledgeFSControlSpace, KnowledgeFSControlSpacePermission, KnowledgeFSAuthorizationRevision)],
    indirect=True,
)
def test_dry_run_supports_global_and_tenant_scopes_and_counts_irreversible_rows(sqlite_session: Session) -> None:
    session_maker = sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)
    service = build_control_space_management(session_maker)
    first, _ = service.register(
        KnowledgeFSControlSpaceRegistration("tenant-1", "account-1", "provision-1", "space-1", 1)
    )
    _second, _ = service.register(
        KnowledgeFSControlSpaceRegistration("tenant-2", "account-2", "provision-2", "space-2", 1)
    )
    with session_maker.begin() as session:
        persisted = session.get(KnowledgeFSControlSpace, first.id)
        assert persisted is not None
        persisted.state = KnowledgeFSControlSpaceState.DELETING
        persisted.deletion_irreversible_at = datetime(2026, 7, 21)

    global_report = service.dry_run()
    tenant_report = service.dry_run(tenant_id="tenant-1")

    assert global_report.total == 2
    assert global_report.by_state == {"active": 1, "deleting": 1}
    assert global_report.irreversible_deletions == 1
    assert tenant_report.total == 1
    assert tenant_report.irreversible_deletions == 1


@pytest.mark.parametrize(
    "sqlite_session",
    [(KnowledgeFSControlSpace, KnowledgeFSControlSpacePermission, KnowledgeFSAuthorizationRevision)],
    indirect=True,
)
def test_registration_rejects_reusing_either_remote_or_local_identity(sqlite_session: Session) -> None:
    session_maker = sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)
    service = build_control_space_management(session_maker)
    service.register(KnowledgeFSControlSpaceRegistration("tenant-1", "account-1", "provision-1", "space-1", 1))

    with pytest.raises(KnowledgeFSControlSpaceIntentConflictError, match="conflicts"):
        service.register(
            KnowledgeFSControlSpaceRegistration("tenant-1", "different-owner", "provision-1", "space-2", 1)
        )
    with pytest.raises(KnowledgeFSControlSpaceIntentConflictError, match="conflicts"):
        service.register(KnowledgeFSControlSpaceRegistration("tenant-1", "account-1", "different-key", "space-1", 1))


def test_repair_registration_persists_uuid_with_version_check(sqlite_session: Session) -> None:
    from domain.knowledge_fs.control_space import KnowledgeFSControlSpaceVersionConflictError

    space = KnowledgeFSControlSpace(
        tenant_id="tenant",
        owner_account_id="owner",
        provisioning_key="repair",
        state=KnowledgeFSControlSpaceState.ERROR,
    )
    sqlite_session.add(space)
    sqlite_session.commit()
    service = build_control_space_management(sessionmaker(bind=sqlite_session.get_bind()))
    version = space.resource_version

    def repair() -> None:
        service.repair_registration(
            tenant_id="tenant",
            control_space_id=space.id,
            expected_resource_version=version,
            knowledge_space_id="remote",
            knowledge_space_revision=9,
        )

    repair()
    sqlite_session.refresh(space)
    assert space.state is KnowledgeFSControlSpaceState.ACTIVE
    assert space.lifecycle_operation_id is not None
    assert UUID(space.lifecycle_operation_id).version == 5
    with pytest.raises(KnowledgeFSControlSpaceVersionConflictError):
        repair()
