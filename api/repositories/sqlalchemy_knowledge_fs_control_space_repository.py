"""SQLAlchemy implementation of the KnowledgeFS control-space repository."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import cast, override

from sqlalchemy import Select, and_, case, exists, or_, select, tuple_, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from models.knowledge_fs import (
    KnowledgeFSControlSpace,
    KnowledgeFSControlSpacePermission,
    KnowledgeFSControlSpacePermissionRole,
    KnowledgeFSControlSpacePermissionStatus,
    KnowledgeFSControlSpaceState,
    KnowledgeFSControlSpaceVisibility,
)
from repositories.knowledge_fs.access import upgrade_access_migrated
from repositories.knowledge_fs_control_space_repository import (
    KnowledgeFSControlSpaceCASUpdate,
    KnowledgeFSControlSpaceRepository,
)


class SQLAlchemyKnowledgeFSControlSpaceRepository(KnowledgeFSControlSpaceRepository):
    """Caller-transaction-owned repository with tenant and CAS guards."""

    def __init__(self, session: Session):
        self._session = session

    @override
    def add(self, control_space: KnowledgeFSControlSpace) -> KnowledgeFSControlSpace:
        self._session.add(control_space)
        self._session.flush()
        return control_space

    @override
    def get(self, *, tenant_id: str, control_space_id: str, for_update: bool = False) -> KnowledgeFSControlSpace | None:
        statement = (
            select(KnowledgeFSControlSpace)
            .where(
                KnowledgeFSControlSpace.tenant_id == tenant_id,
                KnowledgeFSControlSpace.id == control_space_id,
            )
            .execution_options(populate_existing=True)
        )
        if for_update:
            statement = statement.with_for_update()
        return self._session.scalar(statement)

    @override
    def find_by_provisioning_key(self, *, provisioning_key: str) -> KnowledgeFSControlSpace | None:
        statement = (
            select(KnowledgeFSControlSpace)
            .where(KnowledgeFSControlSpace.provisioning_key == provisioning_key)
            .execution_options(populate_existing=True)
        )
        return self._session.scalar(statement)

    @override
    def find_by_knowledge_space_id(self, *, tenant_id: str, knowledge_space_id: str) -> KnowledgeFSControlSpace | None:
        statement = (
            select(KnowledgeFSControlSpace)
            .where(
                KnowledgeFSControlSpace.tenant_id == tenant_id,
                KnowledgeFSControlSpace.knowledge_space_id == knowledge_space_id,
            )
            .execution_options(populate_existing=True)
        )
        return self._session.scalar(statement)

    @override
    def list_for_tenant(self, *, tenant_id: str) -> tuple[KnowledgeFSControlSpace, ...]:
        statement = (
            select(KnowledgeFSControlSpace)
            .where(KnowledgeFSControlSpace.tenant_id == tenant_id)
            .order_by(KnowledgeFSControlSpace.created_at, KnowledgeFSControlSpace.id)
            .execution_options(populate_existing=True)
        )
        return tuple(self._session.scalars(statement).all())

    @override
    def list_for_reconciliation(self, *, limit: int) -> tuple[KnowledgeFSControlSpace, ...]:
        if limit <= 0:
            return ()
        statement = (
            select(KnowledgeFSControlSpace)
            .where(KnowledgeFSControlSpace.state != KnowledgeFSControlSpaceState.DELETED)
            .order_by(
                case(
                    (
                        KnowledgeFSControlSpace.state.in_(
                            (
                                KnowledgeFSControlSpaceState.PROVISIONING,
                                KnowledgeFSControlSpaceState.DELETING,
                                KnowledgeFSControlSpaceState.ERROR,
                            )
                        ),
                        0,
                    ),
                    else_=1,
                ),
                KnowledgeFSControlSpace.updated_at,
                KnowledgeFSControlSpace.id,
            )
            .limit(limit)
            .execution_options(populate_existing=True)
        )
        return tuple(self._session.scalars(statement).all())

    @override
    def compare_and_set_lifecycle(
        self, update_values: KnowledgeFSControlSpaceCASUpdate
    ) -> KnowledgeFSControlSpace | None:
        """Apply a guarded update and refresh the locked row without committing the caller's transaction."""
        values: dict[str, object] = {
            "state": update_values.new_state,
            "resource_version": KnowledgeFSControlSpace.resource_version + 1,
            "lifecycle_operation_id": update_values.lifecycle_operation_id,
            "last_error_code": update_values.last_error_code,
            "last_error_message": update_values.last_error_message,
        }
        if update_values.knowledge_space_id is not None:
            values["knowledge_space_id"] = update_values.knowledge_space_id
        if update_values.knowledge_space_revision is not None:
            values["knowledge_space_revision"] = update_values.knowledge_space_revision
        if update_values.attempted_at is not None:
            values["attempt_count"] = KnowledgeFSControlSpace.attempt_count + 1
            values["last_attempt_at"] = update_values.attempted_at

        statement = (
            update(KnowledgeFSControlSpace)
            .where(
                KnowledgeFSControlSpace.tenant_id == update_values.tenant_id,
                KnowledgeFSControlSpace.id == update_values.control_space_id,
                KnowledgeFSControlSpace.resource_version == update_values.expected_resource_version,
                KnowledgeFSControlSpace.state == update_values.expected_state,
            )
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        if update_values.knowledge_space_id is not None:
            statement = statement.where(
                (KnowledgeFSControlSpace.knowledge_space_id.is_(None))
                | (KnowledgeFSControlSpace.knowledge_space_id == update_values.knowledge_space_id)
            )
        if update_values.knowledge_space_revision is not None:
            statement = statement.where(
                KnowledgeFSControlSpace.knowledge_space_revision <= update_values.knowledge_space_revision
            )
        result = self._session.execute(statement)
        if cast(CursorResult[tuple[object, ...]], result).rowcount != 1:
            return None
        return self.get(tenant_id=update_values.tenant_id, control_space_id=update_values.control_space_id)

    @override
    def mark_deletion_irreversible(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
        lifecycle_operation_id: str,
        irreversible_at: datetime,
    ) -> bool:
        statement = (
            update(KnowledgeFSControlSpace)
            .where(
                KnowledgeFSControlSpace.tenant_id == tenant_id,
                KnowledgeFSControlSpace.id == control_space_id,
                KnowledgeFSControlSpace.lifecycle_operation_id == lifecycle_operation_id,
                KnowledgeFSControlSpace.state.in_(
                    (
                        KnowledgeFSControlSpaceState.DELETING,
                        KnowledgeFSControlSpaceState.ERROR,
                        KnowledgeFSControlSpaceState.DELETED,
                    )
                ),
                (KnowledgeFSControlSpace.deletion_irreversible_at.is_(None))
                | (KnowledgeFSControlSpace.deletion_irreversible_at == irreversible_at),
            )
            .values(deletion_irreversible_at=irreversible_at)
            .execution_options(synchronize_session=False)
        )
        result = self._session.execute(statement)
        return (cast(CursorResult[tuple[object, ...]], result).rowcount or 0) == 1


def visible_control_space_statement(*, tenant_id: str, account_id: str) -> Select[tuple[KnowledgeFSControlSpace]]:
    """Build the admitted tenant's lifecycle and visibility filters before pagination or any KFS request."""

    active_permission = exists().where(
        KnowledgeFSControlSpacePermission.tenant_id == KnowledgeFSControlSpace.tenant_id,
        KnowledgeFSControlSpacePermission.control_space_id == KnowledgeFSControlSpace.id,
        KnowledgeFSControlSpacePermission.account_id == account_id,
        KnowledgeFSControlSpacePermission.status == KnowledgeFSControlSpacePermissionStatus.ACTIVE,
    )
    return select(KnowledgeFSControlSpace).where(
        KnowledgeFSControlSpace.tenant_id == tenant_id,
        KnowledgeFSControlSpace.state.not_in(
            (KnowledgeFSControlSpaceState.DELETING, KnowledgeFSControlSpaceState.DELETED)
        ),
        or_(KnowledgeFSControlSpace.owner_account_id == account_id, upgrade_access_migrated([tenant_id])),
        or_(
            KnowledgeFSControlSpace.owner_account_id == account_id,
            KnowledgeFSControlSpace.visibility == KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS,
            and_(
                KnowledgeFSControlSpace.visibility == KnowledgeFSControlSpaceVisibility.PARTIAL_MEMBERS,
                active_permission,
            ),
        ),
    )


def resolve_local_role(
    session: Session,
    *,
    control_space: KnowledgeFSControlSpace,
    account_id: str,
) -> KnowledgeFSControlSpacePermissionRole | None:
    """Resolve an account's local role on an already scoped control space.

    The caller owns the session and any transaction. A missing or inactive
    explicit grant falls back to the current visibility policy. No writes occur.
    """
    return resolve_local_roles(session, control_spaces=(control_space,), account_id=account_id)[control_space.id]


def resolve_local_roles(
    session: Session,
    *,
    control_spaces: Sequence[KnowledgeFSControlSpace],
    account_id: str,
) -> dict[str, KnowledgeFSControlSpacePermissionRole | None]:
    """Return the account's local roles for the already scoped control spaces.

    The caller owns the session. Query grants in one batch, honor each space's
    visibility and return None for spaces without a role. No writes occur.
    """
    if not control_spaces:
        return {}
    space = KnowledgeFSControlSpace
    permission = KnowledgeFSControlSpacePermission
    roles: dict[str, KnowledgeFSControlSpacePermissionRole | None] = dict.fromkeys(item.id for item in control_spaces)
    rows = session.execute(
        select(space.id, space.owner_account_id, space.visibility, permission.role)
        .outerjoin(
            permission,
            and_(
                permission.tenant_id == space.tenant_id,
                permission.control_space_id == space.id,
                permission.account_id == account_id,
                permission.status == KnowledgeFSControlSpacePermissionStatus.ACTIVE,
            ),
        )
        .where(
            tuple_(space.tenant_id, space.id).in_([(item.tenant_id, item.id) for item in control_spaces]),
            or_(
                space.owner_account_id == account_id,
                upgrade_access_migrated(sorted({item.tenant_id for item in control_spaces})),
            ),
        )
    )
    for space_id, owner_id, visibility, role in rows:
        if owner_id == account_id:
            roles[space_id] = KnowledgeFSControlSpacePermissionRole.OWNER
        elif visibility is not KnowledgeFSControlSpaceVisibility.ONLY_ME:
            roles[space_id] = role or (
                KnowledgeFSControlSpacePermissionRole.VIEWER
                if visibility is KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS
                else None
            )
    return roles


__all__ = [
    "SQLAlchemyKnowledgeFSControlSpaceRepository",
    "resolve_local_role",
    "resolve_local_roles",
    "visible_control_space_statement",
]
