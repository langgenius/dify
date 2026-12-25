from __future__ import annotations

from hashlib import sha256
from uuid import NAMESPACE_URL, uuid5

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from models.knowledge_fs import (
    KnowledgeFSAuthorizationRevision,
    KnowledgeFSCapabilityIssuanceAudit,
    KnowledgeFSCapabilityIssuanceReservation,
    KnowledgeFSControlSpace,
    KnowledgeFSControlSpacePermission,
    KnowledgeFSControlSpacePermissionRole,
    KnowledgeFSControlSpacePermissionStatus,
    KnowledgeFSControlSpaceState,
    KnowledgeFSLifecycleOutbox,
)
from repositories.knowledge_fs.membership_changes import (
    KnowledgeFSMembershipChangeInvariantError,
    KnowledgeFSWorkspaceMembershipChange,
    apply_workspace_membership_change,
    apply_workspace_rbac_role_change,
)
from services.knowledge_fs.errors import KnowledgeFSRevocationCommandError
from tests.helpers.unit.services.knowledge_fs_fakes import claims_summary, revoke_payload


@pytest.mark.parametrize(
    "sqlite_session",
    [
        (
            KnowledgeFSControlSpace,
            KnowledgeFSControlSpacePermission,
            KnowledgeFSAuthorizationRevision,
            KnowledgeFSCapabilityIssuanceAudit,
            KnowledgeFSCapabilityIssuanceReservation,
            KnowledgeFSLifecycleOutbox,
        )
    ],
    indirect=True,
)
def test_member_removal_reassigns_owned_spaces_and_revokes_grants_atomically(sqlite_session: Session) -> None:
    anchor = _greenfield_anchor(owner_account_id="member-1")
    space = _space(owner_account_id="member-1")
    removed_owner = _permission(space, "member-1", KnowledgeFSControlSpacePermissionRole.OWNER)
    replacement = _permission(space, "owner-1", KnowledgeFSControlSpacePermissionRole.EDITOR)
    revision = KnowledgeFSAuthorizationRevision(tenant_id="tenant-1", control_space_id=space.id)
    sqlite_session.add_all(
        [
            anchor,
            space,
            removed_owner,
            replacement,
            revision,
            _audit(space, "member-1", "20000000-0000-4000-8000-000000000011"),
        ]
    )
    sqlite_session.commit()

    apply_workspace_membership_change(
        session=sqlite_session,
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        account_ids=("member-1",),
        change=KnowledgeFSWorkspaceMembershipChange.MEMBER_REMOVED,
        removed_account_id="member-1",
        replacement_owner_account_id="owner-1",
    )
    sqlite_session.commit()

    sqlite_session.expire_all()
    command = sqlite_session.scalar(select(KnowledgeFSLifecycleOutbox))
    assert anchor.owner_account_id == "member-1"
    assert anchor.knowledge_space_id is None
    assert space.owner_account_id == "owner-1"
    assert removed_owner.status is KnowledgeFSControlSpacePermissionStatus.REVOKED
    assert replacement.status is KnowledgeFSControlSpacePermissionStatus.ACTIVE
    assert replacement.role is KnowledgeFSControlSpacePermissionRole.OWNER
    assert revision.membership_epoch == 1
    assert revision.space_acl_epoch == 1
    assert command is not None
    assert revoke_payload(command)["principal"] == "dify-account:member-1"
    assert revoke_payload(command)["reason_code"] == "workspace_membership_removed"


@pytest.mark.parametrize(
    "sqlite_session",
    [
        (
            KnowledgeFSControlSpace,
            KnowledgeFSControlSpacePermission,
            KnowledgeFSAuthorizationRevision,
            KnowledgeFSCapabilityIssuanceAudit,
            KnowledgeFSCapabilityIssuanceReservation,
            KnowledgeFSLifecycleOutbox,
        )
    ],
    indirect=True,
)
def test_workspace_role_change_advances_each_space_epoch_and_revokes_affected_principals(
    sqlite_session: Session,
) -> None:
    spaces = [_space(suffix="1"), _space(suffix="2")]
    revisions = [KnowledgeFSAuthorizationRevision(tenant_id="tenant-1", control_space_id=space.id) for space in spaces]
    sqlite_session.add_all(
        [
            *spaces,
            *revisions,
            *[
                _audit(space, "member-1", f"20000000-0000-4000-8000-00000000002{index}")
                for index, space in enumerate(spaces, start=1)
            ],
        ]
    )
    sqlite_session.commit()

    apply_workspace_membership_change(
        session=sqlite_session,
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        account_ids=("member-1",),
        change=KnowledgeFSWorkspaceMembershipChange.ROLE_CHANGED,
    )
    sqlite_session.commit()

    sqlite_session.expire_all()
    commands = tuple(sqlite_session.scalars(select(KnowledgeFSLifecycleOutbox)))
    assert [revision.membership_epoch for revision in revisions] == [1, 1]
    assert len(commands) == 2
    assert {revoke_payload(command)["reason_code"] for command in commands} == {"workspace_role_changed"}


@pytest.mark.parametrize(
    "sqlite_session",
    [
        (
            KnowledgeFSControlSpace,
            KnowledgeFSAuthorizationRevision,
            KnowledgeFSCapabilityIssuanceAudit,
            KnowledgeFSCapabilityIssuanceReservation,
            KnowledgeFSLifecycleOutbox,
        )
    ],
    indirect=True,
)
def test_workspace_rbac_role_change_revokes_every_interactive_grant_without_touching_service_grants(
    sqlite_session: Session,
) -> None:
    space = _space()
    revision = KnowledgeFSAuthorizationRevision(tenant_id="tenant-1", control_space_id=space.id)
    sqlite_session.add_all(
        [
            _greenfield_anchor(),
            space,
            revision,
            _audit(space, "member-1", "20000000-0000-4000-8000-000000000031"),
            _audit(space, "member-2", "20000000-0000-4000-8000-000000000032"),
            KnowledgeFSCapabilityIssuanceAudit(
                tenant_id="tenant-1",
                control_space_id=space.id,
                trace_id="trace-service-grant",
                jti_hash=f"sha256:{sha256(b'service-grant').hexdigest()}",
                claims_summary=claims_summary(
                    tenant_id="tenant-1",
                    control_space_id=space.id,
                    caller_kind="service_api",
                    grant_id="20000000-0000-4000-8000-000000000033",
                    subject="dify-api-credential:credential-1",
                ),
            ),
        ]
    )
    sqlite_session.commit()

    apply_workspace_rbac_role_change(session=sqlite_session, tenant_id="tenant-1")
    sqlite_session.commit()

    sqlite_session.expire_all()
    commands = tuple(sqlite_session.scalars(select(KnowledgeFSLifecycleOutbox)))
    assert revision.membership_epoch == 1
    assert {revoke_payload(command)["principal"] for command in commands} == {
        "dify-account:member-1",
        "dify-account:member-2",
    }
    assert {revoke_payload(command)["reason_code"] for command in commands} == {"workspace_rbac_role_changed"}


@pytest.mark.parametrize(
    "sqlite_session",
    [(KnowledgeFSControlSpace, KnowledgeFSAuthorizationRevision)],
    indirect=True,
)
def test_deleted_real_space_missing_revision_still_blocks_membership_change(sqlite_session: Session) -> None:
    space = _space()
    space.state = KnowledgeFSControlSpaceState.DELETED
    sqlite_session.add_all([_greenfield_anchor(), space])
    sqlite_session.commit()

    with pytest.raises(KnowledgeFSMembershipChangeInvariantError, match="authorization revision is missing"):
        apply_workspace_membership_change(
            session=sqlite_session,
            tenant_id="tenant-1",
            actor_account_id="owner-1",
            account_ids=("member-1",),
            change=KnowledgeFSWorkspaceMembershipChange.MEMBER_ADDED,
        )


@pytest.mark.parametrize(
    "sqlite_session",
    [(KnowledgeFSControlSpace, KnowledgeFSAuthorizationRevision)],
    indirect=True,
)
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("id", "10000000-0000-4000-8000-000000000001"),
        ("provisioning_key", "not-the-anchor"),
        ("state", KnowledgeFSControlSpaceState.PROVISIONING),
        ("knowledge_space_id", "10000000-0000-4000-8000-000000000002"),
        ("lifecycle_operation_id", "10000000-0000-4000-8000-000000000003"),
    ],
)
def test_inconsistent_greenfield_anchor_missing_revision_still_blocks_membership_change(
    sqlite_session: Session, field: str, value: str | KnowledgeFSControlSpaceState
) -> None:
    anchor = _greenfield_anchor()
    setattr(anchor, field, value)
    sqlite_session.add(anchor)
    sqlite_session.commit()

    with pytest.raises(KnowledgeFSMembershipChangeInvariantError, match="authorization revision is missing"):
        apply_workspace_membership_change(
            session=sqlite_session,
            tenant_id="tenant-1",
            actor_account_id="owner-1",
            account_ids=("member-1",),
            change=KnowledgeFSWorkspaceMembershipChange.MEMBER_ADDED,
        )


@pytest.mark.parametrize(
    "sqlite_session",
    [
        (
            KnowledgeFSControlSpace,
            KnowledgeFSAuthorizationRevision,
            KnowledgeFSCapabilityIssuanceAudit,
            KnowledgeFSCapabilityIssuanceReservation,
            KnowledgeFSLifecycleOutbox,
        )
    ],
    indirect=True,
)
def test_member_add_advances_epoch_without_revoking_existing_grants(sqlite_session: Session) -> None:
    space = _space()
    revision = KnowledgeFSAuthorizationRevision(tenant_id="tenant-1", control_space_id=space.id)
    sqlite_session.add_all([space, revision])
    sqlite_session.commit()

    apply_workspace_membership_change(
        session=sqlite_session,
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        account_ids=("member-1",),
        change=KnowledgeFSWorkspaceMembershipChange.MEMBER_ADDED,
    )
    sqlite_session.commit()

    assert revision.membership_epoch == 1
    assert sqlite_session.scalar(select(KnowledgeFSLifecycleOutbox)) is None


@pytest.mark.parametrize(
    "sqlite_session",
    [
        (
            KnowledgeFSControlSpace,
            KnowledgeFSControlSpacePermission,
            KnowledgeFSAuthorizationRevision,
            KnowledgeFSCapabilityIssuanceAudit,
            KnowledgeFSCapabilityIssuanceReservation,
            KnowledgeFSLifecycleOutbox,
        )
    ],
    indirect=True,
)
def test_member_removal_rolls_back_owner_and_epoch_when_revoke_reservation_is_invalid(
    sqlite_session: Session,
) -> None:
    space = _space(owner_account_id="member-1")
    removed_owner = _permission(space, "member-1", KnowledgeFSControlSpacePermissionRole.OWNER)
    revision = KnowledgeFSAuthorizationRevision(tenant_id="tenant-1", control_space_id=space.id)
    sqlite_session.add_all([space, removed_owner, revision, _audit(space, "member-1", "invalid-grant")])
    sqlite_session.commit()

    with pytest.raises(KnowledgeFSRevocationCommandError, match="not a UUID"):
        apply_workspace_membership_change(
            session=sqlite_session,
            tenant_id="tenant-1",
            actor_account_id="owner-1",
            account_ids=("member-1",),
            change=KnowledgeFSWorkspaceMembershipChange.MEMBER_REMOVED,
            removed_account_id="member-1",
            replacement_owner_account_id="owner-1",
        )
    sqlite_session.rollback()
    sqlite_session.expire_all()

    assert space.owner_account_id == "member-1"
    assert removed_owner.status is KnowledgeFSControlSpacePermissionStatus.ACTIVE
    assert revision.membership_epoch == 0
    assert sqlite_session.scalar(select(KnowledgeFSLifecycleOutbox)) is None


def _greenfield_anchor(*, owner_account_id: str = "owner-1") -> KnowledgeFSControlSpace:
    provisioning_key = "dify-kfs-greenfield-activation:tenant-1"
    anchor_id = str(uuid5(NAMESPACE_URL, provisioning_key))
    anchor = KnowledgeFSControlSpace(
        tenant_id="tenant-1",
        owner_account_id=owner_account_id,
        provisioning_key=provisioning_key,
        state=KnowledgeFSControlSpaceState.DELETED,
        lifecycle_operation_id=anchor_id,
    )
    anchor.id = anchor_id
    return anchor


def _space(*, owner_account_id: str = "owner-1", suffix: str = "0") -> KnowledgeFSControlSpace:
    return KnowledgeFSControlSpace(
        tenant_id="tenant-1",
        owner_account_id=owner_account_id,
        provisioning_key=f"membership-change-{suffix}",
        knowledge_space_id=f"10000000-0000-4000-8000-00000000000{suffix}",
        state=KnowledgeFSControlSpaceState.ACTIVE,
    )


def _permission(
    space: KnowledgeFSControlSpace,
    account_id: str,
    role: KnowledgeFSControlSpacePermissionRole,
) -> KnowledgeFSControlSpacePermission:
    return KnowledgeFSControlSpacePermission(
        tenant_id="tenant-1",
        control_space_id=space.id,
        account_id=account_id,
        role=role,
    )


def _audit(space: KnowledgeFSControlSpace, account_id: str, grant_id: str) -> KnowledgeFSCapabilityIssuanceAudit:
    return KnowledgeFSCapabilityIssuanceAudit(
        tenant_id="tenant-1",
        control_space_id=space.id,
        trace_id=f"trace-{grant_id}",
        jti_hash=f"sha256:{sha256(grant_id.encode()).hexdigest()}",
        claims_summary=claims_summary(
            tenant_id="tenant-1",
            control_space_id=space.id,
            caller_kind="interactive",
            grant_id=grant_id,
            subject=f"dify-account:{account_id}",
        ),
    )


@pytest.mark.parametrize("size", [1, 10])
@pytest.mark.parametrize("with_grants", [True, False])
def test_workspace_rbac_invalidation_batches_grants_across_spaces(
    sqlite_session: Session, size: int, with_grants: bool
) -> None:
    from sqlalchemy import event

    for index in range(size):
        space = _space(suffix=str(index))
        if with_grants:
            sqlite_session.add(_audit(space, f"member-{index}", f"20000000-0000-4000-8000-{index:012d}"))
        sqlite_session.add_all(
            [space, KnowledgeFSAuthorizationRevision(tenant_id=space.tenant_id, control_space_id=space.id)]
        )
    sqlite_session.commit()
    reads: list[str] = []
    connection = sqlite_session.connection()

    def record(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        if statement.lstrip().upper().startswith("SELECT"):
            reads.append(statement)

    event.listen(connection, "before_cursor_execute", record)
    try:
        apply_workspace_rbac_role_change(session=sqlite_session, tenant_id="tenant-1")
    finally:
        event.remove(connection, "before_cursor_execute", record)
    assert len(reads) == 4
    assert len(sqlite_session.scalars(select(KnowledgeFSLifecycleOutbox)).all()) == (size if with_grants else 0)
