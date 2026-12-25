"""Access mutations performed under the control space writer transaction."""

from collections.abc import Sequence
from typing import Protocol

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from enums.knowledge_fs import KnowledgeFSUpgradeStage
from libs.datetime_utils import naive_utc_now
from models.account import TenantAccountJoin
from models.knowledge_fs import (
    KnowledgeFSAuthorizationRevision,
    KnowledgeFSControlSpace,
    KnowledgeFSControlSpacePermission,
    KnowledgeFSControlSpacePermissionRole,
    KnowledgeFSControlSpacePermissionStatus,
    KnowledgeFSControlSpaceState,
    KnowledgeFSControlSpaceVisibility,
    KnowledgeFSExternalAccessPolicy,
    KnowledgeFSLifecycleOperation,
    KnowledgeFSLifecycleOutbox,
    KnowledgeFSUpgradeJob,
)
from services.knowledge_fs.product_dto import (
    KnowledgeFSExternalAccessPayload,
    KnowledgeFSExternalAccessResponse,
    KnowledgeFSMemberBindingPayload,
    KnowledgeFSPermissionListResponse,
    KnowledgeFSPermissionResponse,
)
from services.knowledge_fs.workspace_members import (
    AccessChangedError,
    KnowledgeFSControlPlaneInvariantError,
    validate_member_account_ids,
)

type LockedAccess = tuple[KnowledgeFSControlSpace, KnowledgeFSAuthorizationRevision]


class KnowledgeFSRevocationCommandPort(Protocol):
    def enqueue_principal_grants(
        self,
        *,
        session: Session,
        locked: LockedAccess | None = None,
        tenant_id: str,
        control_space_id: str,
        subject: str,
        reason_code: str,
        caller_kinds: Sequence[str] = (),
    ) -> tuple[KnowledgeFSLifecycleOutbox, ...]: ...

    def enqueue_control_space_grants(
        self,
        *,
        session: Session,
        locked: LockedAccess | None = None,
        tenant_id: str,
        control_space_id: str,
        reason_code: str,
        caller_kinds: Sequence[str],
        included_subjects: Sequence[str] | None = None,
        excluded_subjects: Sequence[str] = (),
    ) -> tuple[KnowledgeFSLifecycleOutbox, ...]: ...


class KnowledgeFSWorkspaceMemberPort(Protocol):
    def are_active_members(self, *, session: Session, tenant_id: str, account_ids: Sequence[str]) -> bool: ...


class SQLKnowledgeFSWorkspaceMemberPort:
    def are_active_members(self, *, session: Session, tenant_id: str, account_ids: Sequence[str]) -> bool:
        unique_ids = frozenset(account_ids)
        if not unique_ids:
            return True
        found = frozenset(
            session.scalars(
                sa.select(TenantAccountJoin.account_id).where(
                    TenantAccountJoin.tenant_id == tenant_id,
                    TenantAccountJoin.account_id.in_(unique_ids),
                )
            )
        )
        return found == unique_ids


def lock_space_accesses(session: Session, *, tenant_id: str, control_space_ids: set[str]) -> dict[str, LockedAccess]:
    """Lock all spaces by ID before any revisions, then allow locking their policies and bindings."""
    if not control_space_ids:
        return {}
    spaces = {
        space.id: space
        for space in session.scalars(
            sa.select(KnowledgeFSControlSpace)
            .where(KnowledgeFSControlSpace.tenant_id == tenant_id, KnowledgeFSControlSpace.id.in_(control_space_ids))
            .order_by(KnowledgeFSControlSpace.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    }
    if spaces.keys() != control_space_ids:
        raise KnowledgeFSControlPlaneInvariantError("KnowledgeFS control-space was not found")
    rows = {
        revision.control_space_id: (spaces[revision.control_space_id], revision)
        for revision in session.scalars(
            sa.select(KnowledgeFSAuthorizationRevision)
            .where(
                KnowledgeFSAuthorizationRevision.tenant_id == tenant_id,
                KnowledgeFSAuthorizationRevision.control_space_id.in_(control_space_ids),
            )
            .order_by(KnowledgeFSAuthorizationRevision.control_space_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    }
    if rows.keys() != control_space_ids:
        raise KnowledgeFSControlPlaneInvariantError("KnowledgeFS authorization revision is missing")
    return rows


def lock_space_access(session: Session, *, tenant_id: str, control_space_id: str) -> LockedAccess:
    return lock_space_accesses(session, tenant_id=tenant_id, control_space_ids={control_space_id})[control_space_id]


def set_external_access(
    session: Session,
    *,
    tenant_id: str,
    control_space_id: str,
    actor_account_id: str,
    service_api_enabled: bool,
    agent_enabled: bool,
    workflow_enabled: bool,
    mcp_enabled: bool,
    personal_agent_enabled: bool | None = None,
    revocations: KnowledgeFSRevocationCommandPort,
) -> KnowledgeFSExternalAccessPolicy:
    locked = lock_space_access(session, tenant_id=tenant_id, control_space_id=control_space_id)
    _require_owner(session, locked[0], actor_account_id)
    _, revision = locked
    policy = session.scalar(
        sa.select(KnowledgeFSExternalAccessPolicy)
        .where(
            KnowledgeFSExternalAccessPolicy.tenant_id == tenant_id,
            KnowledgeFSExternalAccessPolicy.control_space_id == control_space_id,
        )
        .with_for_update()
    )
    if policy is None:
        policy = KnowledgeFSExternalAccessPolicy(
            tenant_id=tenant_id,
            control_space_id=control_space_id,
        )
        session.add(policy)
        session.flush()
    previous_channels = {
        "service": policy.service_api_enabled,
        "agent": policy.agent_enabled,
        "workflow": policy.workflow_enabled,
        "mcp": policy.mcp_enabled,
    }
    requested_channels = {
        "service": service_api_enabled,
        "agent": agent_enabled,
        "workflow": workflow_enabled,
        "mcp": mcp_enabled,
    }
    requested_personal_agents = (
        policy.personal_agent_enabled if personal_agent_enabled is None else personal_agent_enabled
    )
    if previous_channels == requested_channels:
        # Personal agents act as the member and hold no channel grants: no epoch or revocation.
        if requested_personal_agents != policy.personal_agent_enabled:
            policy.personal_agent_enabled = requested_personal_agents
            policy.revision += 1
            policy.updated_by_account_id = actor_account_id
            session.flush()
        return policy
    policy.personal_agent_enabled = requested_personal_agents
    policy.service_api_enabled = service_api_enabled
    policy.agent_enabled = agent_enabled
    policy.workflow_enabled = workflow_enabled
    policy.mcp_enabled = mcp_enabled
    policy.revision += 1
    policy.updated_by_account_id = actor_account_id
    revision.external_access_epoch += 1
    disabled_callers = tuple(
        caller_kind
        for caller_kind, was_enabled in previous_channels.items()
        if was_enabled and not requested_channels[caller_kind]
    )
    if disabled_callers:
        revocations.enqueue_control_space_grants(
            session=session,
            locked=locked,
            tenant_id=tenant_id,
            control_space_id=control_space_id,
            reason_code="external_access_revoked",
            caller_kinds=disabled_callers,
        )
    session.flush()
    return policy


def upgrade_access_migrated(tenant_ids: Sequence[str]) -> sa.ColumnElement[bool]:
    """Keep everyone except the owner out until the upgrade's durable access checkpoint.

    Old workers enabled the policy at creation. A job may have stopped after recording
    its target and may never run again, so authorization cannot depend on worker repair.
    """
    # Collect pending targets once for the requested workspaces. A NULL target
    # would make NOT IN reject unrelated spaces before record_space commits.
    job = KnowledgeFSUpgradeJob
    pending = sa.select(job.tenant_id, job.new_control_space_id).where(
        job.tenant_id.in_(tenant_ids),
        job.new_control_space_id.is_not(None),
        job.stage.not_in((KnowledgeFSUpgradeStage.FINALIZING, KnowledgeFSUpgradeStage.COMPLETED)),
    )
    # Creation and record_space commit separately. Before the second commit the
    # provision command's stable identity is the only durable link to the upgrade.
    command = KnowledgeFSLifecycleOutbox
    unrecorded = (
        sa.select(command.id)
        .join(
            job,
            sa.and_(
                job.tenant_id == command.tenant_id,
                command.idempotency_key == sa.literal("upgrade:") + sa.cast(job.id, sa.String(36)) + ":space",
            ),
        )
        .where(
            command.tenant_id == KnowledgeFSControlSpace.tenant_id,
            command.control_space_id == KnowledgeFSControlSpace.id,
            command.operation == KnowledgeFSLifecycleOperation.PROVISION,
            command.idempotency_key.like("upgrade:%:space"),
            job.new_control_space_id.is_(None),
            job.stage == KnowledgeFSUpgradeStage.VALIDATING,
        )
        .correlate(KnowledgeFSControlSpace)
        .exists()
    )
    target = sa.tuple_(KnowledgeFSControlSpace.tenant_id, KnowledgeFSControlSpace.id)
    return sa.and_(target.not_in(pending), ~unrecorded)


def external_policy_for_space(tenant_id: str) -> sa.ColumnElement[bool]:
    return sa.and_(
        KnowledgeFSExternalAccessPolicy.tenant_id == KnowledgeFSControlSpace.tenant_id,
        KnowledgeFSExternalAccessPolicy.control_space_id == KnowledgeFSControlSpace.id,
        upgrade_access_migrated([tenant_id]),
    )


def _require_owner(session: Session, space: KnowledgeFSControlSpace, actor_account_id: str) -> None:
    """With the space locked, reject deletion or loss of the actor's active owner grant."""
    if space.state in (KnowledgeFSControlSpaceState.DELETING, KnowledgeFSControlSpaceState.DELETED):
        raise AccessChangedError("KnowledgeFS access changed during authorization")
    if space.owner_account_id != actor_account_id:
        grant = KnowledgeFSControlSpacePermission
        role = session.scalar(
            sa.select(grant.role)
            .where(
                grant.tenant_id == space.tenant_id,
                grant.control_space_id == space.id,
                grant.account_id == actor_account_id,
                grant.status == KnowledgeFSControlSpacePermissionStatus.ACTIVE,
            )
            .with_for_update()
        )
        if role is not KnowledgeFSControlSpacePermissionRole.OWNER:
            raise AccessChangedError("KnowledgeFS access changed during authorization")


def _permissions(
    session: Session, tenant_id: str, control_space_id: str
) -> Sequence[KnowledgeFSControlSpacePermission]:
    grant = KnowledgeFSControlSpacePermission
    return session.scalars(
        sa.select(grant)
        .where(grant.tenant_id == tenant_id, grant.control_space_id == control_space_id)
        .order_by(grant.account_id)
    ).all()


def _active_members(
    permissions: Sequence[KnowledgeFSControlSpacePermission], owner_id: str
) -> dict[str, KnowledgeFSControlSpacePermissionRole]:
    return {
        grant.account_id: grant.role
        for grant in permissions
        if grant.account_id != owner_id and grant.status is KnowledgeFSControlSpacePermissionStatus.ACTIVE
    }


def _permission_list(
    permissions: Sequence[KnowledgeFSControlSpacePermission],
) -> KnowledgeFSPermissionListResponse:
    return KnowledgeFSPermissionListResponse(
        data=[
            KnowledgeFSPermissionResponse(
                account_id=p.account_id, role=p.role, status=p.status.value, revision=p.revision
            )
            for p in permissions
        ],
    )


class SQLAlchemyControlSpaceAccess:
    def __init__(
        self,
        session_maker: sessionmaker[Session],
        members: KnowledgeFSWorkspaceMemberPort,
        revocations: KnowledgeFSRevocationCommandPort,
    ) -> None:
        self._session_maker = session_maker
        self._members = members
        self._revocations = revocations

    def list_permissions(self, tenant_id: str, control_space_id: str) -> KnowledgeFSPermissionListResponse:
        with self._session_maker() as session:
            return _permission_list(_permissions(session, tenant_id, control_space_id))

    def replace_members(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
        actor_account_id: str,
        members: Sequence[KnowledgeFSMemberBindingPayload],
        visibility: KnowledgeFSControlSpaceVisibility | None = None,
    ) -> KnowledgeFSPermissionListResponse:
        desired = {member.account_id: member.role for member in members}
        with self._session_maker.begin() as session:
            locked = lock_space_access(session, tenant_id=tenant_id, control_space_id=control_space_id)
            control_space, revision = locked
            _require_owner(session, control_space, actor_account_id)
            final_visibility = visibility if visibility is not None else control_space.visibility
            validate_member_account_ids(
                owner_account_id=control_space.owner_account_id,
                account_ids=tuple(member.account_id for member in members),
            )
            selected = set(desired)
            if not self._members.are_active_members(
                session=session,
                tenant_id=tenant_id,
                account_ids=tuple(desired),
            ):
                raise KnowledgeFSControlPlaneInvariantError("Every KnowledgeFS member must belong to the workspace")
            permissions = _permissions(session, tenant_id, control_space_id)
            if final_visibility is control_space.visibility and desired == _active_members(
                permissions, control_space.owner_account_id
            ):
                return _permission_list(permissions)
            existing = {p.account_id: p for p in permissions if p.account_id != control_space.owner_account_id}
            now = naive_utc_now()
            revoke_reasons_by_account: dict[str, str] = {}
            for account_id, permission in existing.items():
                role = desired.pop(account_id, None)
                if role is None:
                    if permission.status is KnowledgeFSControlSpacePermissionStatus.ACTIVE:
                        permission.status = KnowledgeFSControlSpacePermissionStatus.REVOKED
                        permission.revision += 1
                        permission.revoked_at = now
                        permission.revoked_by_account_id = actor_account_id
                        revoke_reasons_by_account[account_id] = "permission_revoked"
                elif (
                    permission.role is not role
                    or permission.status is not KnowledgeFSControlSpacePermissionStatus.ACTIVE
                ):
                    previous_role = permission.role
                    was_active = permission.status is KnowledgeFSControlSpacePermissionStatus.ACTIVE
                    permission.role = role
                    permission.status = KnowledgeFSControlSpacePermissionStatus.ACTIVE
                    permission.revision += 1
                    permission.revoked_at = None
                    permission.revoked_by_account_id = None
                    if was_active and _permission_role_is_narrower(previous_role, role):
                        revoke_reasons_by_account[account_id] = "permission_role_narrowed"
            for account_id, role in desired.items():
                session.add(
                    KnowledgeFSControlSpacePermission(
                        tenant_id=tenant_id,
                        control_space_id=control_space_id,
                        account_id=account_id,
                        role=role,
                        granted_by_account_id=actor_account_id,
                    )
                )
            revision.space_acl_epoch += 1
            for reason_code in sorted(set(revoke_reasons_by_account.values())):
                self._revocations.enqueue_control_space_grants(
                    session=session,
                    locked=locked,
                    tenant_id=tenant_id,
                    control_space_id=control_space_id,
                    included_subjects=tuple(
                        f"dify-account:{key}"
                        for key, value in revoke_reasons_by_account.items()
                        if value == reason_code
                    ),
                    reason_code=reason_code,
                    caller_kinds=("interactive",),
                )

            session.flush()
            if final_visibility is not control_space.visibility:
                self._apply_visibility(
                    session, locked, final_visibility, selected, already_revoked=set(revoke_reasons_by_account)
                )
            return _permission_list(_permissions(session, tenant_id, control_space_id))

    def update_visibility(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
        actor_account_id: str,
        visibility: KnowledgeFSControlSpaceVisibility,
    ) -> None:
        with self._session_maker.begin() as session:
            locked = lock_space_access(session, tenant_id=tenant_id, control_space_id=control_space_id)
            control_space, revision = locked
            _require_owner(session, control_space, actor_account_id)
            selected = set(
                _active_members(_permissions(session, tenant_id, control_space_id), control_space.owner_account_id)
            )
            if control_space.visibility is visibility:
                return
            if visibility is KnowledgeFSControlSpaceVisibility.PARTIAL_MEMBERS and not self._members.are_active_members(
                session=session, tenant_id=tenant_id, account_ids=tuple(selected)
            ):
                raise KnowledgeFSControlPlaneInvariantError("Every KnowledgeFS member must belong to the workspace")
            revision.space_acl_epoch += 1
            self._apply_visibility(session, locked, visibility, selected, already_revoked=set())

    def _apply_visibility(
        self,
        session: Session,
        locked: LockedAccess,
        visibility: KnowledgeFSControlSpaceVisibility,
        selected: set[str],
        *,
        already_revoked: set[str],
    ) -> None:
        control_space, _ = locked
        tenant_id, control_space_id = control_space.tenant_id, control_space.id
        previous_visibility = control_space.visibility
        control_space.visibility = visibility
        control_space.resource_version += 1
        if _visibility_is_narrower(previous_visibility, visibility):
            active_member_subjects = {f"dify-account:{id_}" for id_ in selected - already_revoked}
            if previous_visibility is KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS:
                allowed_subjects = {f"dify-account:{control_space.owner_account_id}"} | {
                    f"dify-account:{id_}" for id_ in already_revoked
                }
                if visibility is KnowledgeFSControlSpaceVisibility.PARTIAL_MEMBERS:
                    allowed_subjects.update(active_member_subjects)
                self._revocations.enqueue_control_space_grants(
                    session=session,
                    locked=locked,
                    tenant_id=tenant_id,
                    control_space_id=control_space_id,
                    reason_code="visibility_narrowed",
                    caller_kinds=("interactive",),
                    excluded_subjects=tuple(sorted(allowed_subjects)),
                )
            elif active_member_subjects:
                self._revocations.enqueue_control_space_grants(
                    session=session,
                    locked=locked,
                    tenant_id=tenant_id,
                    control_space_id=control_space_id,
                    included_subjects=tuple(active_member_subjects),
                    reason_code="visibility_narrowed",
                    caller_kinds=("interactive",),
                )

    def update_icon_background(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
        icon_background: str,
    ) -> None:
        with self._session_maker.begin() as session:
            control_space = session.scalar(
                sa.select(KnowledgeFSControlSpace)
                .where(
                    KnowledgeFSControlSpace.tenant_id == tenant_id,
                    KnowledgeFSControlSpace.id == control_space_id,
                )
                .with_for_update()
            )
            if control_space is None:
                raise KnowledgeFSControlPlaneInvariantError("Control-space disappeared during icon background update")
            if control_space.icon_background == icon_background:
                return
            control_space.icon_background = icon_background
            control_space.resource_version += 1

    def advance_knowledge_space_revision(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
        knowledge_space_id: str,
        revision: int,
    ) -> None:
        """Persist an authoritative KFS revision without allowing it to move backwards."""

        if revision < 1:
            raise KnowledgeFSControlPlaneInvariantError("KnowledgeFS Space revision must be positive")
        with self._session_maker.begin() as session:
            control_space = session.scalar(
                sa.select(KnowledgeFSControlSpace)
                .where(
                    KnowledgeFSControlSpace.tenant_id == tenant_id,
                    KnowledgeFSControlSpace.id == control_space_id,
                )
                .with_for_update()
            )
            if control_space is None:
                raise KnowledgeFSControlPlaneInvariantError("Control-space disappeared during revision update")
            if (
                control_space.state is not KnowledgeFSControlSpaceState.ACTIVE
                or control_space.knowledge_space_id != knowledge_space_id
            ):
                raise KnowledgeFSControlPlaneInvariantError("Control-space registration changed during revision update")
            if revision <= control_space.knowledge_space_revision:
                return
            control_space.knowledge_space_revision = revision
            control_space.resource_version += 1
            control_space.last_synced_at = naive_utc_now()

    def workflow_enabled_ids(self, tenant_id: str, control_space_ids: Sequence[str]) -> set[str]:
        with self._session_maker() as session:
            return set(
                session.scalars(
                    sa.select(KnowledgeFSControlSpace.id)
                    .join(KnowledgeFSExternalAccessPolicy, external_policy_for_space(tenant_id))
                    .where(
                        KnowledgeFSControlSpace.tenant_id == tenant_id,
                        KnowledgeFSControlSpace.id.in_(control_space_ids),
                        KnowledgeFSExternalAccessPolicy.workflow_enabled.is_(True),
                    )
                )
            )

    def get_external_access(self, tenant_id: str, control_space_id: str) -> KnowledgeFSExternalAccessResponse:
        with self._session_maker() as session:
            policy = session.scalar(
                # Settings show the saved configuration. Admission additionally requires access migration.
                sa.select(KnowledgeFSExternalAccessPolicy).where(
                    KnowledgeFSExternalAccessPolicy.tenant_id == tenant_id,
                    KnowledgeFSExternalAccessPolicy.control_space_id == control_space_id,
                )
            )
        return _external_access_response(policy)

    def update_external_access(
        self, *, tenant_id: str, control_space_id: str, actor_account_id: str, payload: KnowledgeFSExternalAccessPayload
    ) -> KnowledgeFSExternalAccessResponse:
        with self._session_maker.begin() as session:
            policy = set_external_access(
                session,
                tenant_id=tenant_id,
                control_space_id=control_space_id,
                actor_account_id=actor_account_id,
                service_api_enabled=payload.service_api_enabled,
                agent_enabled=payload.agent_enabled,
                workflow_enabled=payload.workflow_enabled,
                mcp_enabled=payload.mcp_enabled,
                personal_agent_enabled=payload.personal_agent_enabled,
                revocations=self._revocations,
            )
            return _external_access_response(policy)


def _permission_role_is_narrower(
    previous: KnowledgeFSControlSpacePermissionRole,
    current: KnowledgeFSControlSpacePermissionRole,
) -> bool:
    rank = {
        KnowledgeFSControlSpacePermissionRole.VIEWER: 0,
        KnowledgeFSControlSpacePermissionRole.EDITOR: 1,
        KnowledgeFSControlSpacePermissionRole.OWNER: 2,
    }
    return rank[current] < rank[previous]


def _visibility_is_narrower(
    previous: KnowledgeFSControlSpaceVisibility,
    requested: KnowledgeFSControlSpaceVisibility,
) -> bool:
    return (
        previous is KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS
        and requested
        in {
            KnowledgeFSControlSpaceVisibility.PARTIAL_MEMBERS,
            KnowledgeFSControlSpaceVisibility.ONLY_ME,
        }
    ) or (
        previous is KnowledgeFSControlSpaceVisibility.PARTIAL_MEMBERS
        and requested is KnowledgeFSControlSpaceVisibility.ONLY_ME
    )


def _external_access_response(policy: KnowledgeFSExternalAccessPolicy | None) -> KnowledgeFSExternalAccessResponse:
    return KnowledgeFSExternalAccessResponse(
        service_api_enabled=policy.service_api_enabled if policy else False,
        agent_enabled=policy.agent_enabled if policy else False,
        workflow_enabled=policy.workflow_enabled if policy else False,
        mcp_enabled=policy.mcp_enabled if policy else False,
        personal_agent_enabled=policy.personal_agent_enabled if policy else True,
        revision=policy.revision if policy else 0,
    )
