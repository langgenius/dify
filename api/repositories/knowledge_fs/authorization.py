"""Read the same Space and channel facts for admission and final grant issuance."""

from collections.abc import Callable
from datetime import datetime
from typing import cast

import sqlalchemy as sa
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session, sessionmaker

from enums.knowledge_fs import KnowledgeFSAppSpaceJoinStatus, KnowledgeFSAppSpaceJoinType
from models.enums import ApiTokenType
from models.knowledge_fs import (
    AppKnowledgeFSSpaceJoin,
    KnowledgeFSAuthorizationRevision,
    KnowledgeFSControlSpace,
    KnowledgeFSControlSpaceState,
    KnowledgeFSExternalAccessPolicy,
    KnowledgeFSUpgradeDocument,
    KnowledgeFSUpgradeJob,
)
from models.model import ApiToken
from repositories.knowledge.api_keys import dataset_api_key_bindings
from repositories.knowledge_fs.access import external_policy_for_space, lock_space_access
from repositories.sqlalchemy_knowledge_fs_capability_issuance_reservation_repository import (
    SQLAlchemyKnowledgeFSCapabilityIssuanceReservationRepository,
)
from services.knowledge_fs.authorization import (
    AppAccess,
    AuthorizationRevision,
    ExternalAccessFacts,
    GrantTarget,
    KnowledgeFSAppPrincipalProfile,
    KnowledgeFSServiceApiProfile,
    ServiceAccess,
)
from services.knowledge_fs.errors import KnowledgeFSOperationUnavailableError, KnowledgeFSProductNotFoundError
from services.knowledge_fs.workspace_members import KnowledgeFSControlPlaneInvariantError
from services.knowledge_fs_capability import CapabilityIssueRequest


def space_with_revision(
    session: Session, tenant_id: str, control_space_id: str
) -> tuple[KnowledgeFSControlSpace, KnowledgeFSAuthorizationRevision | None]:
    space = KnowledgeFSControlSpace
    rev = KnowledgeFSAuthorizationRevision
    row = session.execute(
        sa.select(space, rev)
        .outerjoin(rev, sa.and_(rev.tenant_id == space.tenant_id, rev.control_space_id == space.id))
        .where(space.tenant_id == tenant_id, space.id == control_space_id)
    ).one_or_none()
    if row is None:
        raise KnowledgeFSProductNotFoundError("KnowledgeFS space was not found")
    return row[0], row[1]


def authorization_revision(row: KnowledgeFSAuthorizationRevision) -> AuthorizationRevision:
    return AuthorizationRevision(
        row.membership_epoch, row.space_acl_epoch, row.external_access_epoch, row.content_policy_revision
    )


def _target(space: KnowledgeFSControlSpace, rev: KnowledgeFSAuthorizationRevision) -> GrantTarget:
    if space.state != KnowledgeFSControlSpaceState.ACTIVE or space.knowledge_space_id is None:
        raise KnowledgeFSProductNotFoundError("KnowledgeFS space was not found")
    return GrantTarget(
        space.knowledge_space_id,
        space.knowledge_space_revision,
        space.resource_version,
        space.owner_account_id,
        authorization_revision(rev),
    )


def _access(
    space: KnowledgeFSControlSpace, enabled: bool | None, revision: KnowledgeFSAuthorizationRevision | None
) -> ExternalAccessFacts:
    return ExternalAccessFacts(
        space.state,
        space.knowledge_space_id,
        space.knowledge_space_revision,
        enabled,
        authorization_revision(revision) if revision else None,
    )


def _space_access(
    tenant_id: str, control_space_id: str
) -> sa.Select[tuple[KnowledgeFSControlSpace, KnowledgeFSExternalAccessPolicy, KnowledgeFSAuthorizationRevision]]:
    space = KnowledgeFSControlSpace
    rev = KnowledgeFSAuthorizationRevision
    return (
        sa.select(space, KnowledgeFSExternalAccessPolicy, rev)
        .select_from(space)
        .execution_options(populate_existing=True)
        .outerjoin(KnowledgeFSExternalAccessPolicy, external_policy_for_space(tenant_id))
        .outerjoin(rev, sa.and_(rev.tenant_id == space.tenant_id, rev.control_space_id == space.id))
        .where(space.tenant_id == tenant_id, space.id == control_space_id)
    )


def app_access(
    session: Session, tenant_id: str, control_space_id: str, app_id: str, caller_kind: KnowledgeFSAppSpaceJoinType
) -> AppAccess | None:
    binding = AppKnowledgeFSSpaceJoin
    row = session.execute(
        _space_access(tenant_id, control_space_id)
        .add_columns(binding.id)
        .join(
            binding,
            sa.and_(
                binding.tenant_id == KnowledgeFSControlSpace.tenant_id,
                binding.control_space_id == KnowledgeFSControlSpace.id,
            ),
        )
        .where(
            binding.app_id == app_id,
            binding.join_type == caller_kind,
            binding.status == KnowledgeFSAppSpaceJoinStatus.ACTIVE,
        )
    ).one_or_none()
    if row is None:
        return None
    space, policy, revision, join_id = row
    enabled = (
        None
        if policy is None
        else (policy.agent_enabled if caller_kind is KnowledgeFSAppSpaceJoinType.AGENT else policy.workflow_enabled)
    )
    return AppAccess(join_id, _access(space, enabled, revision))


def service_access(session: Session, tenant_id: str, control_space_id: str, api_token_id: str) -> ServiceAccess | None:
    row = session.execute(
        _space_access(tenant_id, control_space_id)
        .join(ApiToken, ApiToken.tenant_id == KnowledgeFSControlSpace.tenant_id)
        .where(ApiToken.id == api_token_id, ApiToken.type == ApiTokenType.DATASET)
    ).one_or_none()
    if row is None:
        return None
    space, policy, revision = row
    return ServiceAccess(
        dataset_api_key_bindings.get_key_scope(session, api_token_id),
        _access(space, policy.service_api_enabled if policy else None, revision),
    )


class SQLAlchemyKnowledgeFSAuthorization:
    def __init__(self, session_maker: sessionmaker[Session]) -> None:
        self._session_maker = session_maker

    def app_access(
        self, tenant_id: str, control_space_id: str, app_id: str, caller_kind: KnowledgeFSAppSpaceJoinType
    ) -> AppAccess | None:
        with self._session_maker() as session:
            return app_access(session, tenant_id, control_space_id, app_id, caller_kind)

    def service_access(self, tenant_id: str, control_space_id: str, api_token_id: str) -> ServiceAccess | None:
        with self._session_maker() as session:
            return service_access(session, tenant_id, control_space_id, api_token_id)

    def interactive_targets(self, tenant_id: str, control_space_ids: tuple[str, ...]) -> dict[str, GrantTarget]:
        space = KnowledgeFSControlSpace
        revision = KnowledgeFSAuthorizationRevision
        with self._session_maker() as session:
            rows = session.execute(
                sa.select(space, revision)
                .join(revision, sa.and_(revision.tenant_id == space.tenant_id, revision.control_space_id == space.id))
                .where(
                    space.tenant_id == tenant_id,
                    space.id.in_(control_space_ids),
                    space.state == KnowledgeFSControlSpaceState.ACTIVE,
                    space.knowledge_space_id.is_not(None),
                )
            )
            return {row.id: _target(row, rev) for row, rev in rows}

    def interactive_target(self, tenant_id: str, control_space_id: str) -> GrantTarget:
        """Read before product authorization and release the connection before external RBAC."""
        with self._session_maker() as session:
            space, revision = space_with_revision(session, tenant_id, control_space_id)
            if revision is None:
                raise KnowledgeFSOperationUnavailableError("KnowledgeFS authorization revision is missing")
            return _target(space, revision)

    def reserve(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
        principal: GrantTarget | KnowledgeFSAppPrincipalProfile | KnowledgeFSServiceApiProfile,
        require_available: bool,
        build: Callable[[GrantTarget, AppAccess | ServiceAccess | None], CapabilityIssueRequest],
    ) -> tuple[CapabilityIssueRequest, GrantTarget]:
        """Lock Space then revision, validate the caller and persist the reservation before signing."""
        with self._session_maker.begin() as session:
            try:
                space, revision = lock_space_access(session, tenant_id=tenant_id, control_space_id=control_space_id)
            except KnowledgeFSControlPlaneInvariantError as error:
                raise KnowledgeFSOperationUnavailableError(str(error)) from error
            if require_available:
                _check_availability(session, tenant_id, control_space_id)
            facts: AppAccess | ServiceAccess | None = None
            if isinstance(principal, KnowledgeFSAppPrincipalProfile):
                facts = app_access(session, tenant_id, control_space_id, principal.app_id, principal.caller_kind)
            elif isinstance(principal, KnowledgeFSServiceApiProfile):
                facts = service_access(session, tenant_id, control_space_id, principal.api_token_id)
            target = _target(space, revision)
            if isinstance(principal, GrantTarget) and principal != target:
                raise KnowledgeFSOperationUnavailableError("KnowledgeFS authorization revision changed during issuance")
            request = build(target, facts)
            _check_revision(session, revision)
            SQLAlchemyKnowledgeFSCapabilityIssuanceReservationRepository(session).reserve(request)
            return request, target

    def mark_issued(self, *, tenant_id: str, grant_id: str, issued_at: datetime, token_expires_at: datetime) -> None:
        with self._session_maker.begin() as session:
            SQLAlchemyKnowledgeFSCapabilityIssuanceReservationRepository(session).mark_issued(
                tenant_id=tenant_id, grant_id=grant_id, issued_at=issued_at, token_expires_at=token_expires_at
            )

    def mark_failed(self, *, tenant_id: str, grant_id: str, failed_at: datetime, failure_code: str) -> None:
        with self._session_maker.begin() as session:
            SQLAlchemyKnowledgeFSCapabilityIssuanceReservationRepository(session).mark_failed(
                tenant_id=tenant_id, grant_id=grant_id, failed_at=failed_at, failure_code=failure_code
            )


def _check_availability(session: Session, tenant_id: str, control_space_id: str) -> None:
    pending = session.scalar(
        sa.select(KnowledgeFSUpgradeDocument.id)
        .join(KnowledgeFSUpgradeJob, KnowledgeFSUpgradeJob.id == KnowledgeFSUpgradeDocument.job_id)
        .where(
            KnowledgeFSUpgradeJob.tenant_id == tenant_id,
            KnowledgeFSUpgradeJob.new_control_space_id == control_space_id,
            KnowledgeFSUpgradeDocument.tenant_id == tenant_id,
            KnowledgeFSUpgradeDocument.desired_enabled.is_(False),
            KnowledgeFSUpgradeDocument.availability_reconciled_at.is_(None),
        )
        .limit(1)
    )
    if pending is not None:
        raise KnowledgeFSOperationUnavailableError("KnowledgeFS upgrade document availability is still pending")


def _check_revision(session: Session, revision: KnowledgeFSAuthorizationRevision) -> None:
    result = session.execute(
        sa.update(KnowledgeFSAuthorizationRevision)
        .where(
            KnowledgeFSAuthorizationRevision.id == revision.id,
            KnowledgeFSAuthorizationRevision.membership_epoch == revision.membership_epoch,
            KnowledgeFSAuthorizationRevision.space_acl_epoch == revision.space_acl_epoch,
            KnowledgeFSAuthorizationRevision.external_access_epoch == revision.external_access_epoch,
            KnowledgeFSAuthorizationRevision.content_policy_revision == revision.content_policy_revision,
            KnowledgeFSAuthorizationRevision.revoke_sequence == revision.revoke_sequence,
        )
        .values({KnowledgeFSAuthorizationRevision.updated_at: sa.func.current_timestamp()})
    )
    if cast(CursorResult[tuple[object, ...]], result).rowcount != 1:
        raise KnowledgeFSOperationUnavailableError("KnowledgeFS authorization revision changed during issuance")
