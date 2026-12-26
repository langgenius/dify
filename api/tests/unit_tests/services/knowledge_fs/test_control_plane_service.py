from __future__ import annotations

from collections.abc import Sequence
from typing import override

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from models.knowledge_fs import (
    KnowledgeFSAuthorizationRevision,
    KnowledgeFSCapabilityIssuanceAudit,
    KnowledgeFSCapabilityIssuanceReservation,
    KnowledgeFSControlSpace,
    KnowledgeFSControlSpacePermission,
    KnowledgeFSControlSpacePermissionRole,
    KnowledgeFSControlSpacePermissionStatus,
    KnowledgeFSControlSpaceState,
    KnowledgeFSControlSpaceVisibility,
    KnowledgeFSExternalAccessPolicy,
    KnowledgeFSLifecycleOutbox,
)
from repositories.knowledge_fs.access import SQLAlchemyControlSpaceAccess
from repositories.knowledge_fs.product_spaces import product_space_snapshot
from repositories.knowledge_fs.revocation_commands import KnowledgeFSRevocationCommandProducer
from services.knowledge_fs.authorization import AuthorizedKnowledgeFSControlSpace
from services.knowledge_fs.control_plane_service import KnowledgeFSControlPlaneService
from services.knowledge_fs.errors import KnowledgeFSRevocationCommandError
from services.knowledge_fs.operations import KnowledgeFSProductPermission
from services.knowledge_fs.product_dto import (
    KnowledgeFSExternalAccessPayload,
    KnowledgeFSMemberBindingPayload,
)
from tests.helpers.unit.services.knowledge_fs_fakes import claims_summary, revoke_payload


class FakeProduct:
    def __init__(self, control_space: KnowledgeFSControlSpace) -> None:
        self.control_space = control_space
        self.calls: list[KnowledgeFSProductPermission] = []

    def authorize_control_space(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        permission: KnowledgeFSProductPermission,
        require_active: bool = False,
    ) -> AuthorizedKnowledgeFSControlSpace:
        _ = (tenant_id, account_id, control_space_id, require_active)
        self.calls.append(permission)
        return AuthorizedKnowledgeFSControlSpace(product_space_snapshot(self.control_space), permission, (permission,))


class FakeMembers:
    def __init__(self, account_ids: Sequence[str]) -> None:
        self.account_ids = frozenset(account_ids)

    def are_active_members(self, *, session: Session, tenant_id: str, account_ids: Sequence[str]) -> bool:
        _ = (session, tenant_id)
        return frozenset(account_ids).issubset(self.account_ids)


@pytest.mark.parametrize(
    "sqlite_session",
    [(KnowledgeFSControlSpace,)],
    indirect=True,
)
def test_remote_revision_advance_is_monotonic_and_bumps_resource_version(sqlite_session: Session) -> None:
    space = KnowledgeFSControlSpace(
        tenant_id="tenant-1",
        owner_account_id="owner-1",
        provisioning_key="provision-1",
        knowledge_space_id="space-1",
        knowledge_space_revision=1,
        resource_version=3,
        state=KnowledgeFSControlSpaceState.ACTIVE,
    )
    sqlite_session.add(space)
    sqlite_session.commit()
    service = KnowledgeFSControlPlaneService(
        SQLAlchemyControlSpaceAccess(
            sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False),
            FakeMembers([]),
            KnowledgeFSRevocationCommandProducer(),
        ),
        product=FakeProduct(space),
    )

    service.advance_knowledge_space_revision(
        tenant_id="tenant-1",
        control_space_id=space.id,
        knowledge_space_id="space-1",
        revision=2,
    )
    service.advance_knowledge_space_revision(
        tenant_id="tenant-1",
        control_space_id=space.id,
        knowledge_space_id="space-1",
        revision=2,
    )

    sqlite_session.expire_all()
    persisted = sqlite_session.get(KnowledgeFSControlSpace, space.id)
    assert persisted is not None
    assert persisted.knowledge_space_revision == 2
    assert persisted.resource_version == 4


@pytest.mark.parametrize(
    "sqlite_session",
    [(KnowledgeFSControlSpace,)],
    indirect=True,
)
def test_icon_background_update_persists_and_bumps_resource_version_once(
    sqlite_session: Session,
) -> None:
    space = KnowledgeFSControlSpace(
        tenant_id="tenant-1",
        owner_account_id="owner-1",
        provisioning_key="provision-icon-background",
        knowledge_space_id="space-1",
        resource_version=3,
        state=KnowledgeFSControlSpaceState.ACTIVE,
    )
    sqlite_session.add(space)
    sqlite_session.commit()
    product = FakeProduct(space)
    service = KnowledgeFSControlPlaneService(
        SQLAlchemyControlSpaceAccess(
            sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False),
            FakeMembers([]),
            KnowledgeFSRevocationCommandProducer(),
        ),
        product=product,
    )

    for _ in range(2):
        service.update_icon_background(
            tenant_id="tenant-1",
            actor_account_id="owner-1",
            control_space_id=space.id,
            icon_background="#FCE7F6",
        )

    sqlite_session.expire_all()
    persisted = sqlite_session.get(KnowledgeFSControlSpace, space.id)
    assert persisted is not None
    assert persisted.icon_background == "#FCE7F6"
    assert persisted.resource_version == 4
    assert product.calls == [KnowledgeFSProductPermission.EDIT, KnowledgeFSProductPermission.EDIT]


def _issuance_audit(
    *,
    control_space_id: str,
    grant_id: str,
    subject: str,
    caller_kind: str,
    marker: str,
) -> KnowledgeFSCapabilityIssuanceAudit:
    return KnowledgeFSCapabilityIssuanceAudit(
        tenant_id="tenant-1",
        control_space_id=control_space_id,
        trace_id=f"trace-{marker}",
        jti_hash=f"sha256:{marker * 64}",
        claims_summary=claims_summary(
            tenant_id="tenant-1",
            control_space_id=control_space_id,
            caller_kind=caller_kind,
            grant_id=grant_id,
            subject=subject,
        ),
    )


@pytest.mark.parametrize(
    "sqlite_session",
    [
        (
            KnowledgeFSControlSpace,
            KnowledgeFSControlSpacePermission,
            KnowledgeFSExternalAccessPolicy,
            KnowledgeFSAuthorizationRevision,
        )
    ],
    indirect=True,
)
def test_member_visibility_and_external_policy_updates_bump_authorization_epochs(sqlite_session: Session) -> None:
    space = KnowledgeFSControlSpace(
        tenant_id="tenant-1",
        owner_account_id="owner-1",
        provisioning_key="provision-1",
    )
    sqlite_session.add_all(
        [
            space,
            KnowledgeFSControlSpacePermission(
                tenant_id="tenant-1",
                control_space_id=space.id,
                account_id="owner-1",
                role=KnowledgeFSControlSpacePermissionRole.OWNER,
            ),
            KnowledgeFSAuthorizationRevision(tenant_id="tenant-1", control_space_id=space.id),
        ]
    )
    sqlite_session.commit()
    service = KnowledgeFSControlPlaneService(
        SQLAlchemyControlSpaceAccess(
            sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False),
            FakeMembers(["member-1"]),
            KnowledgeFSRevocationCommandProducer(),
        ),
        product=FakeProduct(space),
    )

    response = service.replace_members(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        members=[
            KnowledgeFSMemberBindingPayload(
                account_id="member-1",
                role=KnowledgeFSControlSpacePermissionRole.EDITOR,
            )
        ],
    )
    service.update_visibility(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        visibility=KnowledgeFSControlSpaceVisibility.PARTIAL_MEMBERS,
    )
    external = service.update_external_access(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        payload=KnowledgeFSExternalAccessPayload(
            service_api_enabled=True,
            agent_enabled=False,
            workflow_enabled=True,
        ),
    )

    revision = sqlite_session.scalar(
        select(KnowledgeFSAuthorizationRevision).where(KnowledgeFSAuthorizationRevision.control_space_id == space.id)
    )
    member = sqlite_session.scalar(
        select(KnowledgeFSControlSpacePermission).where(
            KnowledgeFSControlSpacePermission.control_space_id == space.id,
            KnowledgeFSControlSpacePermission.account_id == "member-1",
        )
    )
    assert {item.account_id for item in response.data} == {"owner-1", "member-1"}
    assert member is not None
    assert member.status is KnowledgeFSControlSpacePermissionStatus.ACTIVE
    assert revision is not None
    assert revision.space_acl_epoch == 2
    assert revision.external_access_epoch == 1
    assert external.service_api_enabled is True
    assert external.revision == 1


# spec: knowledge-spaces/access-channels-of-a-new-knowledge-base
def test_personal_agents_default_to_allowed_and_toggle_without_touching_channel_grants(
    sqlite_session: Session,
) -> None:
    space = KnowledgeFSControlSpace(
        tenant_id="tenant-1",
        owner_account_id="owner-1",
        provisioning_key="provision-agents",
    )
    sqlite_session.add_all([space, KnowledgeFSAuthorizationRevision(tenant_id="tenant-1", control_space_id=space.id)])
    sqlite_session.commit()
    store = SQLAlchemyControlSpaceAccess(
        sessionmaker(bind=sqlite_session.get_bind()), FakeMembers([]), KnowledgeFSRevocationCommandProducer()
    )
    service = KnowledgeFSControlPlaneService(store, product=FakeProduct(space))
    initial = service.get_external_access(tenant_id="tenant-1", actor_account_id="owner-1", control_space_id=space.id)
    assert initial.personal_agent_enabled is True
    blocked = service.update_external_access(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        payload=KnowledgeFSExternalAccessPayload(
            service_api_enabled=False,
            agent_enabled=False,
            workflow_enabled=False,
            personal_agent_enabled=False,
        ),
    )
    # An older client that omits the flag keeps it as stored.
    kept = service.update_external_access(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        payload=KnowledgeFSExternalAccessPayload(
            service_api_enabled=False, agent_enabled=False, workflow_enabled=False
        ),
    )
    revision = sqlite_session.scalar(
        select(KnowledgeFSAuthorizationRevision).where(KnowledgeFSAuthorizationRevision.control_space_id == space.id)
    )
    assert blocked.personal_agent_enabled is False
    assert blocked.revision == 1
    assert kept.personal_agent_enabled is False
    assert kept.revision == 1
    # Personal agents act as the member and hold no channel grants: no epoch bump.
    assert revision is not None
    assert revision.external_access_epoch == 0


@pytest.mark.parametrize(
    "sqlite_session",
    [
        (
            KnowledgeFSControlSpace,
            KnowledgeFSControlSpacePermission,
            KnowledgeFSExternalAccessPolicy,
            KnowledgeFSAuthorizationRevision,
            KnowledgeFSCapabilityIssuanceAudit,
            KnowledgeFSCapabilityIssuanceReservation,
            KnowledgeFSLifecycleOutbox,
        )
    ],
    indirect=True,
)
def test_visibility_and_external_access_narrowing_revoke_only_newly_affected_grants(
    sqlite_session: Session,
) -> None:
    space = KnowledgeFSControlSpace(
        tenant_id="tenant-1",
        owner_account_id="owner-1",
        provisioning_key="provision-policy-revoke",
        knowledge_space_id="10000000-0000-4000-8000-000000000010",
        state=KnowledgeFSControlSpaceState.ACTIVE,
        visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS,
    )
    sqlite_session.add_all(
        [
            space,
            KnowledgeFSControlSpacePermission(
                tenant_id="tenant-1",
                control_space_id=space.id,
                account_id="owner-1",
                role=KnowledgeFSControlSpacePermissionRole.OWNER,
            ),
            KnowledgeFSControlSpacePermission(
                tenant_id="tenant-1",
                control_space_id=space.id,
                account_id="member-1",
                role=KnowledgeFSControlSpacePermissionRole.EDITOR,
            ),
            KnowledgeFSExternalAccessPolicy(
                tenant_id="tenant-1",
                control_space_id=space.id,
                service_api_enabled=True,
                agent_enabled=True,
                revision=7,
            ),
            KnowledgeFSAuthorizationRevision(tenant_id="tenant-1", control_space_id=space.id),
            _issuance_audit(
                control_space_id=space.id,
                grant_id="20000000-0000-4000-8000-000000000010",
                subject="dify-account:owner-1",
                caller_kind="interactive",
                marker="a",
            ),
            _issuance_audit(
                control_space_id=space.id,
                grant_id="20000000-0000-4000-8000-000000000011",
                subject="dify-account:member-1",
                caller_kind="interactive",
                marker="b",
            ),
            _issuance_audit(
                control_space_id=space.id,
                grant_id="20000000-0000-4000-8000-000000000012",
                subject="dify-account:workspace-member-without-binding",
                caller_kind="interactive",
                marker="c",
            ),
            _issuance_audit(
                control_space_id=space.id,
                grant_id="20000000-0000-4000-8000-000000000013",
                subject="dify-service-credential:credential-1",
                caller_kind="service",
                marker="d",
            ),
            _issuance_audit(
                control_space_id=space.id,
                grant_id="20000000-0000-4000-8000-000000000014",
                subject="dify-app:app-1",
                caller_kind="agent",
                marker="e",
            ),
        ]
    )
    sqlite_session.commit()
    service = KnowledgeFSControlPlaneService(
        SQLAlchemyControlSpaceAccess(
            sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False),
            FakeMembers(["member-1"]),
            KnowledgeFSRevocationCommandProducer(),
        ),
        product=FakeProduct(space),
    )

    service.update_visibility(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        visibility=KnowledgeFSControlSpaceVisibility.PARTIAL_MEMBERS,
    )
    service.update_visibility(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        visibility=KnowledgeFSControlSpaceVisibility.ONLY_ME,
    )
    service.update_visibility(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        visibility=KnowledgeFSControlSpaceVisibility.ONLY_ME,
    )
    disabled = KnowledgeFSExternalAccessPayload(
        service_api_enabled=False,
        agent_enabled=False,
        workflow_enabled=False,
    )
    first_external = service.update_external_access(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        payload=disabled,
    )
    replayed_external = service.update_external_access(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        payload=disabled,
    )

    sqlite_session.expire_all()
    revision = sqlite_session.scalar(
        select(KnowledgeFSAuthorizationRevision).where(KnowledgeFSAuthorizationRevision.control_space_id == space.id)
    )
    commands = tuple(sqlite_session.scalars(select(KnowledgeFSLifecycleOutbox)))
    payloads = sorted(commands, key=lambda command: revoke_payload(command)["revoke_sequence"])
    assert [revoke_payload(command)["grant_id"] for command in payloads] == [
        "20000000-0000-4000-8000-000000000012",
        "20000000-0000-4000-8000-000000000011",
        "20000000-0000-4000-8000-000000000014",
        "20000000-0000-4000-8000-000000000013",
    ]
    assert [revoke_payload(command)["revoke_sequence"] for command in payloads] == [1, 2, 3, 4]
    assert [revoke_payload(command)["reason_code"] for command in payloads] == [
        "visibility_narrowed",
        "visibility_narrowed",
        "external_access_revoked",
        "external_access_revoked",
    ]
    assert all(revoke_payload(command)["principal"] != "dify-account:owner-1" for command in payloads)
    assert revision is not None
    assert revision.space_acl_epoch == 2
    assert revision.external_access_epoch == 1
    assert revision.revoke_sequence == 4
    assert first_external.revision == replayed_external.revision == 8


@pytest.mark.parametrize(
    "sqlite_session",
    [
        (
            KnowledgeFSControlSpace,
            KnowledgeFSExternalAccessPolicy,
            KnowledgeFSAuthorizationRevision,
            KnowledgeFSCapabilityIssuanceAudit,
            KnowledgeFSCapabilityIssuanceReservation,
            KnowledgeFSLifecycleOutbox,
        )
    ],
    indirect=True,
)
def test_external_access_narrowing_rolls_back_when_revoke_enqueue_fails(sqlite_session: Session) -> None:
    space = KnowledgeFSControlSpace(
        tenant_id="tenant-1",
        owner_account_id="owner-1",
        provisioning_key="provision-policy-rollback",
        knowledge_space_id="10000000-0000-4000-8000-000000000020",
        state=KnowledgeFSControlSpaceState.ACTIVE,
    )
    policy = KnowledgeFSExternalAccessPolicy(
        tenant_id="tenant-1",
        control_space_id=space.id,
        service_api_enabled=True,
        revision=3,
    )
    sqlite_session.add_all(
        [
            space,
            policy,
            KnowledgeFSAuthorizationRevision(tenant_id="tenant-1", control_space_id=space.id),
            _issuance_audit(
                control_space_id=space.id,
                grant_id="legacy-non-uuid-grant",
                subject="dify-service-credential:credential-1",
                caller_kind="service",
                marker="f",
            ),
        ]
    )
    sqlite_session.commit()
    service = KnowledgeFSControlPlaneService(
        SQLAlchemyControlSpaceAccess(
            sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False),
            FakeMembers([]),
            KnowledgeFSRevocationCommandProducer(),
        ),
        product=FakeProduct(space),
    )

    with pytest.raises(KnowledgeFSRevocationCommandError, match="not a UUID"):
        service.update_external_access(
            tenant_id="tenant-1",
            actor_account_id="owner-1",
            control_space_id=space.id,
            payload=KnowledgeFSExternalAccessPayload(
                service_api_enabled=False,
                agent_enabled=False,
                workflow_enabled=False,
            ),
        )

    sqlite_session.expire_all()
    persisted_policy = sqlite_session.get(KnowledgeFSExternalAccessPolicy, policy.id)
    revision = sqlite_session.scalar(select(KnowledgeFSAuthorizationRevision))
    assert persisted_policy is not None
    assert persisted_policy.service_api_enabled is True
    assert persisted_policy.revision == 3
    assert revision is not None
    assert revision.external_access_epoch == 0
    assert revision.revoke_sequence == 0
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
# spec: knowledge-space-settings/a-member-is-removed
def test_member_revoke_atomically_enqueues_exact_grants_once(sqlite_session: Session) -> None:
    space = KnowledgeFSControlSpace(
        tenant_id="tenant-1",
        owner_account_id="owner-1",
        provisioning_key="provision-revoke",
        knowledge_space_id="10000000-0000-4000-8000-000000000001",
        state=KnowledgeFSControlSpaceState.ACTIVE,
    )
    member = KnowledgeFSControlSpacePermission(
        tenant_id="tenant-1",
        control_space_id=space.id,
        account_id="member-1",
        role=KnowledgeFSControlSpacePermissionRole.EDITOR,
    )
    sqlite_session.add_all(
        [
            space,
            member,
            KnowledgeFSAuthorizationRevision(tenant_id="tenant-1", control_space_id=space.id),
            KnowledgeFSCapabilityIssuanceAudit(
                tenant_id="tenant-1",
                control_space_id=space.id,
                trace_id="trace-member",
                jti_hash=f"sha256:{'a' * 64}",
                claims_summary=claims_summary(
                    tenant_id="tenant-1",
                    control_space_id=space.id,
                    caller_kind="interactive",
                    grant_id="20000000-0000-4000-8000-000000000001",
                    subject="dify-account:member-1",
                ),
            ),
        ]
    )
    sqlite_session.commit()
    service = KnowledgeFSControlPlaneService(
        SQLAlchemyControlSpaceAccess(
            sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False),
            FakeMembers([]),
            KnowledgeFSRevocationCommandProducer(),
        ),
        product=FakeProduct(space),
    )

    service.replace_members(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        members=[],
    )
    service.replace_members(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        members=[],
    )

    sqlite_session.expire_all()
    command = sqlite_session.scalar(select(KnowledgeFSLifecycleOutbox))
    revision = sqlite_session.scalar(
        select(KnowledgeFSAuthorizationRevision).where(KnowledgeFSAuthorizationRevision.control_space_id == space.id)
    )
    assert command is not None
    assert revoke_payload(command)["principal"] == "dify-account:member-1"
    assert revoke_payload(command)["revoke_sequence"] == 1
    assert member.status is KnowledgeFSControlSpacePermissionStatus.REVOKED
    assert revision is not None
    assert revision.revoke_sequence == 1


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
# spec: knowledge-space-settings/a-member-s-role-is-lowered
def test_member_role_downgrade_atomically_revokes_existing_write_grants_once(sqlite_session: Session) -> None:
    space = KnowledgeFSControlSpace(
        tenant_id="tenant-1",
        owner_account_id="owner-1",
        provisioning_key="provision-role-downgrade",
        knowledge_space_id="10000000-0000-4000-8000-000000000003",
        state=KnowledgeFSControlSpaceState.ACTIVE,
    )
    member = KnowledgeFSControlSpacePermission(
        tenant_id="tenant-1",
        control_space_id=space.id,
        account_id="member-1",
        role=KnowledgeFSControlSpacePermissionRole.EDITOR,
    )
    sqlite_session.add_all(
        [
            space,
            member,
            KnowledgeFSAuthorizationRevision(tenant_id="tenant-1", control_space_id=space.id),
            KnowledgeFSCapabilityIssuanceAudit(
                tenant_id="tenant-1",
                control_space_id=space.id,
                trace_id="trace-role-downgrade",
                jti_hash=f"sha256:{'e' * 64}",
                claims_summary=claims_summary(
                    tenant_id="tenant-1",
                    control_space_id=space.id,
                    caller_kind="interactive",
                    grant_id="20000000-0000-4000-8000-000000000003",
                    subject="dify-account:member-1",
                ),
            ),
        ]
    )
    sqlite_session.commit()
    service = KnowledgeFSControlPlaneService(
        SQLAlchemyControlSpaceAccess(
            sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False),
            FakeMembers(["member-1"]),
            KnowledgeFSRevocationCommandProducer(),
        ),
        product=FakeProduct(space),
    )
    viewer_binding = KnowledgeFSMemberBindingPayload(
        account_id="member-1",
        role=KnowledgeFSControlSpacePermissionRole.VIEWER,
    )

    service.replace_members(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        members=[viewer_binding],
    )
    service.replace_members(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        members=[viewer_binding],
    )

    sqlite_session.expire_all()
    persisted_member = sqlite_session.get(KnowledgeFSControlSpacePermission, member.id)
    command = sqlite_session.scalar(select(KnowledgeFSLifecycleOutbox))
    revision = sqlite_session.scalar(select(KnowledgeFSAuthorizationRevision))
    assert persisted_member is not None
    assert persisted_member.role is KnowledgeFSControlSpacePermissionRole.VIEWER
    assert persisted_member.status is KnowledgeFSControlSpacePermissionStatus.ACTIVE
    assert command is not None
    assert revoke_payload(command)["principal"] == "dify-account:member-1"
    assert revoke_payload(command)["reason_code"] == "permission_role_narrowed"
    assert revision is not None
    assert revision.revoke_sequence == 1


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
def test_member_role_downgrade_rolls_back_when_revoke_enqueue_fails(sqlite_session: Session) -> None:
    space = KnowledgeFSControlSpace(
        tenant_id="tenant-1",
        owner_account_id="owner-1",
        provisioning_key="provision-role-downgrade-rollback",
        knowledge_space_id="10000000-0000-4000-8000-000000000004",
        state=KnowledgeFSControlSpaceState.ACTIVE,
    )
    member = KnowledgeFSControlSpacePermission(
        tenant_id="tenant-1",
        control_space_id=space.id,
        account_id="member-1",
        role=KnowledgeFSControlSpacePermissionRole.EDITOR,
    )
    sqlite_session.add_all(
        [
            space,
            member,
            KnowledgeFSAuthorizationRevision(tenant_id="tenant-1", control_space_id=space.id),
            KnowledgeFSCapabilityIssuanceAudit(
                tenant_id="tenant-1",
                control_space_id=space.id,
                trace_id="trace-role-downgrade-invalid",
                jti_hash=f"sha256:{'f' * 64}",
                claims_summary=claims_summary(
                    tenant_id="tenant-1",
                    control_space_id=space.id,
                    caller_kind="interactive",
                    grant_id="invalid-grant-id",
                    subject="dify-account:member-1",
                ),
            ),
        ]
    )
    sqlite_session.commit()
    service = KnowledgeFSControlPlaneService(
        SQLAlchemyControlSpaceAccess(
            sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False),
            FakeMembers(["member-1"]),
            KnowledgeFSRevocationCommandProducer(),
        ),
        product=FakeProduct(space),
    )

    with pytest.raises(KnowledgeFSRevocationCommandError, match="not a UUID"):
        service.replace_members(
            tenant_id="tenant-1",
            actor_account_id="owner-1",
            control_space_id=space.id,
            members=[
                KnowledgeFSMemberBindingPayload(
                    account_id="member-1",
                    role=KnowledgeFSControlSpacePermissionRole.VIEWER,
                )
            ],
        )

    sqlite_session.expire_all()
    persisted_member = sqlite_session.get(KnowledgeFSControlSpacePermission, member.id)
    revision = sqlite_session.scalar(select(KnowledgeFSAuthorizationRevision))
    assert persisted_member is not None
    assert persisted_member.role is KnowledgeFSControlSpacePermissionRole.EDITOR
    assert persisted_member.status is KnowledgeFSControlSpacePermissionStatus.ACTIVE
    assert revision is not None
    assert revision.revoke_sequence == 0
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
def test_member_revoke_rolls_back_source_state_when_outbox_production_fails(sqlite_session: Session) -> None:
    space = KnowledgeFSControlSpace(
        tenant_id="tenant-1",
        owner_account_id="owner-1",
        provisioning_key="provision-rollback",
        visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS,
        knowledge_space_id="10000000-0000-4000-8000-000000000002",
        state=KnowledgeFSControlSpaceState.ACTIVE,
    )
    member = KnowledgeFSControlSpacePermission(
        tenant_id="tenant-1",
        control_space_id=space.id,
        account_id="member-1",
        role=KnowledgeFSControlSpacePermissionRole.EDITOR,
    )
    sqlite_session.add_all(
        [
            space,
            member,
            KnowledgeFSAuthorizationRevision(tenant_id="tenant-1", control_space_id=space.id),
            KnowledgeFSCapabilityIssuanceAudit(
                tenant_id="tenant-1",
                control_space_id=space.id,
                trace_id="trace-invalid-grant",
                jti_hash=f"sha256:{'d' * 64}",
                claims_summary=claims_summary(
                    tenant_id="tenant-1",
                    control_space_id=space.id,
                    caller_kind="interactive",
                    grant_id="legacy-non-uuid-grant",
                    subject="dify-account:member-1",
                ),
            ),
        ]
    )
    sqlite_session.commit()
    service = KnowledgeFSControlPlaneService(
        SQLAlchemyControlSpaceAccess(
            sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False),
            FakeMembers(["member-2"]),
            KnowledgeFSRevocationCommandProducer(),
        ),
        product=FakeProduct(space),
    )

    with pytest.raises(KnowledgeFSRevocationCommandError, match="not a UUID"):
        service.replace_members(
            tenant_id="tenant-1",
            actor_account_id="owner-1",
            control_space_id=space.id,
            members=[
                KnowledgeFSMemberBindingPayload(
                    account_id="member-2", role=KnowledgeFSControlSpacePermissionRole.VIEWER
                )
            ],
        )

    sqlite_session.expire_all()
    persisted_member = sqlite_session.get(KnowledgeFSControlSpacePermission, member.id)
    revision = sqlite_session.scalar(select(KnowledgeFSAuthorizationRevision))
    assert persisted_member is not None
    assert persisted_member.status is KnowledgeFSControlSpacePermissionStatus.ACTIVE
    assert revision is not None
    assert space.visibility is KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS
    assert revision.space_acl_epoch == 0
    assert revision.revoke_sequence == 0
    assert sqlite_session.scalar(select(KnowledgeFSLifecycleOutbox)) is None


@pytest.mark.parametrize("operation", ["external", "visibility", "members"])
def test_access_write_rechecks_authority_after_product_decision(
    sqlite_session: Session,
    operation: str,
) -> None:
    from services.knowledge_fs.workspace_members import AccessChangedError

    space = KnowledgeFSControlSpace(tenant_id="tenant-1", owner_account_id="owner-1", provisioning_key="provision")
    revision = KnowledgeFSAuthorizationRevision(tenant_id=space.tenant_id, control_space_id=space.id)
    policy = KnowledgeFSExternalAccessPolicy(
        tenant_id=space.tenant_id, control_space_id=space.id, service_api_enabled=False
    )
    sqlite_session.add_all([space, revision, policy])
    sqlite_session.commit()
    sessions = sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)

    class ChangingProduct(FakeProduct):
        @override
        def authorize_control_space(self, **_kwargs: object) -> AuthorizedKnowledgeFSControlSpace:
            with sessions.begin() as writer:
                writer.get_one(KnowledgeFSControlSpace, space.id).owner_account_id = "owner-2"
            return AuthorizedKnowledgeFSControlSpace(
                product_space_snapshot(space), KnowledgeFSProductPermission.ACCESS_CONFIG, ()
            )

    service = KnowledgeFSControlPlaneService(
        SQLAlchemyControlSpaceAccess(sessions, FakeMembers([]), KnowledgeFSRevocationCommandProducer()),
        product=ChangingProduct(space),
    )

    def mutate() -> None:
        if operation == "external":
            service.update_external_access(
                tenant_id=space.tenant_id,
                control_space_id=space.id,
                actor_account_id="owner-1",
                payload=KnowledgeFSExternalAccessPayload(
                    service_api_enabled=True, agent_enabled=False, workflow_enabled=False, mcp_enabled=False
                ),
            )
        elif operation == "visibility":
            service.update_visibility(
                tenant_id=space.tenant_id,
                control_space_id=space.id,
                actor_account_id="owner-1",
                visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS,
            )
        else:
            service.replace_members(
                tenant_id=space.tenant_id, control_space_id=space.id, actor_account_id="owner-1", members=[]
            )

    with pytest.raises(AccessChangedError):
        mutate()
    sqlite_session.refresh(policy)
    assert not policy.service_api_enabled


def test_policy_lock_order_and_grant_revocation_share_one_authorization_lock(sqlite_session: Session) -> None:
    from sqlalchemy import event

    space = KnowledgeFSControlSpace(
        tenant_id="tenant-1",
        owner_account_id="owner-1",
        provisioning_key="key",
        knowledge_space_id="remote",
        state=KnowledgeFSControlSpaceState.ACTIVE,
    )
    sqlite_session.add_all(
        [
            space,
            KnowledgeFSAuthorizationRevision(tenant_id=space.tenant_id, control_space_id=space.id),
            KnowledgeFSExternalAccessPolicy(
                tenant_id=space.tenant_id, control_space_id=space.id, service_api_enabled=True
            ),
            _issuance_audit(
                control_space_id=space.id,
                grant_id="20000000-0000-4000-8000-000000000013",
                subject="dify-service-credential:credential-1",
                caller_kind="service",
                marker="a",
            ),
        ]
    )
    sqlite_session.commit()
    sessions = sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)
    store = SQLAlchemyControlSpaceAccess(sessions, FakeMembers([]), KnowledgeFSRevocationCommandProducer())
    service = KnowledgeFSControlPlaneService(store, product=FakeProduct(space))
    locked = []

    def track(_conn: object, statement: object, *_args: object) -> None:
        sql = str(statement)
        if "FOR UPDATE" in sql:
            locked.append(sql.split("FROM ")[1].split()[0])

    engine = sqlite_session.get_bind()
    event.listen(engine, "before_execute", track)
    try:
        service.update_external_access(
            tenant_id=space.tenant_id,
            control_space_id=space.id,
            actor_account_id="owner-1",
            payload=KnowledgeFSExternalAccessPayload(
                service_api_enabled=False, agent_enabled=False, workflow_enabled=False
            ),
        )
    finally:
        event.remove(engine, "before_execute", track)
    assert locked == [
        KnowledgeFSControlSpace.__tablename__,
        KnowledgeFSAuthorizationRevision.__tablename__,
        KnowledgeFSExternalAccessPolicy.__tablename__,
    ]
    assert sqlite_session.scalar(select(KnowledgeFSLifecycleOutbox)) is not None


def test_missing_space_is_not_an_authorization_race(sqlite_session: Session) -> None:
    from services.knowledge_fs.errors import KnowledgeFSProductNotFoundError, KnowledgeFSSpaceNotFoundError
    from services.knowledge_fs.space_members.adapters import ControlPlaneSpaceMembers

    store = SQLAlchemyControlSpaceAccess(
        sessionmaker(bind=sqlite_session.get_bind()), FakeMembers([]), KnowledgeFSRevocationCommandProducer()
    )

    class MissingSpace:
        def authorize_control_space(self, **_kwargs: object) -> object:
            raise KnowledgeFSProductNotFoundError("KnowledgeFS control-space was not found")

    service = KnowledgeFSControlPlaneService(store, product=MissingSpace())
    members = ControlPlaneSpaceMembers(load_control_plane=lambda: service)
    with pytest.raises(KnowledgeFSSpaceNotFoundError):
        members.replace_members(workspace_id="tenant", account_id="owner", control_space_id="missing", members=())


def test_visibility_cannot_restore_a_member_who_left_the_workspace(sqlite_session: Session) -> None:
    from repositories.knowledge_fs.access import SQLKnowledgeFSWorkspaceMemberPort
    from services.knowledge_fs.workspace_members import KnowledgeFSControlPlaneInvariantError

    space = KnowledgeFSControlSpace(tenant_id="tenant", owner_account_id="owner", provisioning_key="departed")
    sqlite_session.add_all(
        [
            space,
            KnowledgeFSAuthorizationRevision(tenant_id="tenant", control_space_id=space.id),
            KnowledgeFSControlSpacePermission(
                tenant_id="tenant",
                control_space_id=space.id,
                account_id="departed",
                role=KnowledgeFSControlSpacePermissionRole.VIEWER,
            ),
        ]
    )
    sqlite_session.commit()
    store = SQLAlchemyControlSpaceAccess(
        sessionmaker(bind=sqlite_session.get_bind()),
        SQLKnowledgeFSWorkspaceMemberPort(),
        KnowledgeFSRevocationCommandProducer(),
    )
    service = KnowledgeFSControlPlaneService(store, product=FakeProduct(space))
    with pytest.raises(KnowledgeFSControlPlaneInvariantError, match="belong to the workspace"):
        service.update_visibility(
            tenant_id="tenant",
            actor_account_id="owner",
            control_space_id=space.id,
            visibility=KnowledgeFSControlSpaceVisibility.PARTIAL_MEMBERS,
        )
    sqlite_session.refresh(space)
    assert space.visibility is KnowledgeFSControlSpaceVisibility.ONLY_ME
    assert sqlite_session.scalar(select(KnowledgeFSAuthorizationRevision.space_acl_epoch)) == 0


def test_delegated_owner_can_manage_access_but_cannot_replace_the_space_owner(sqlite_session: Session) -> None:
    from services.knowledge_fs.workspace_members import AccessChangedError, KnowledgeFSControlPlaneInvariantError

    space = KnowledgeFSControlSpace(tenant_id="tenant", owner_account_id="owner", provisioning_key="space")
    delegated = KnowledgeFSControlSpacePermission(
        tenant_id=space.tenant_id,
        control_space_id=space.id,
        account_id="delegate",
        role=KnowledgeFSControlSpacePermissionRole.OWNER,
    )
    sqlite_session.add_all(
        [space, delegated, KnowledgeFSAuthorizationRevision(tenant_id=space.tenant_id, control_space_id=space.id)]
    )
    sqlite_session.commit()
    service = KnowledgeFSControlPlaneService(
        SQLAlchemyControlSpaceAccess(
            sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False),
            FakeMembers(["delegate", "owner"]),
            KnowledgeFSRevocationCommandProducer(),
        ),
        product=FakeProduct(space),
    )

    def replace(account_id: str) -> None:
        service.replace_members(
            tenant_id=space.tenant_id,
            actor_account_id="delegate",
            control_space_id=space.id,
            members=[
                KnowledgeFSMemberBindingPayload(account_id=account_id, role=KnowledgeFSControlSpacePermissionRole.OWNER)
            ],
        )

    replace("delegate")
    with pytest.raises(KnowledgeFSControlPlaneInvariantError, match="exclude the owner"):
        replace("owner")
    delegated.status = KnowledgeFSControlSpacePermissionStatus.REVOKED
    sqlite_session.commit()
    with pytest.raises(AccessChangedError):
        replace("delegate")
