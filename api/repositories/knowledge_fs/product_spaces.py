"""KnowledgeFS product-space reads and serialized tag replacement."""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from enums.knowledge_fs import KnowledgeFSControlSpacePermissionRole
from models.enums import TagType
from models.knowledge_fs import (
    AppKnowledgeFSSpaceJoin,
    KnowledgeFSAppSpaceJoinStatus,
    KnowledgeFSControlSpace,
    KnowledgeFSControlSpaceState,
    KnowledgeFSSpaceTagBinding,
)
from models.model import Tag
from repositories.knowledge_fs.access import lock_space_access
from repositories.knowledge_fs.authorization import authorization_revision, space_with_revision
from repositories.sqlalchemy_knowledge_fs_control_space_repository import (
    resolve_local_role,
    resolve_local_roles,
    visible_control_space_statement,
)
from services.knowledge_fs.authorization import AuthorizationRevision, AuthorizedKnowledgeFSControlSpace, ProductSpace
from services.knowledge_fs.errors import KnowledgeFSSpaceTagValidationError
from services.knowledge_fs.product_dto import KnowledgeFSSpaceTagResponse
from services.knowledge_fs.workspace_members import AccessChangedError, KnowledgeFSControlPlaneInvariantError


def product_space_snapshot(row: KnowledgeFSControlSpace) -> ProductSpace:
    """Detach local authorization facts while the control space is loaded."""
    return ProductSpace(
        id=row.id,
        tenant_id=row.tenant_id,
        owner_account_id=row.owner_account_id,
        knowledge_space_id=row.knowledge_space_id,
        provisioning_key=row.provisioning_key,
        icon_background=row.icon_background,
        state=row.state,
        visibility=row.visibility,
        resource_version=row.resource_version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class SQLAlchemyProductSpaces:
    def __init__(self, session_maker: sessionmaker[Session]) -> None:
        self._session_maker = session_maker

    def candidates(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_ids: list[str] | None,
        creator_ids: list[str] | None,
        tag_ids: list[str] | None,
    ) -> tuple[tuple[ProductSpace, ...], dict[str, KnowledgeFSControlSpacePermissionRole | None]]:
        with self._session_maker() as session:
            statement = visible_control_space_statement(tenant_id=tenant_id, account_id=account_id)
            if control_space_ids is not None:
                statement = statement.where(KnowledgeFSControlSpace.id.in_(control_space_ids))
            if creator_ids:
                statement = statement.where(KnowledgeFSControlSpace.owner_account_id.in_(creator_ids))
            if tag_ids:
                statement = statement.where(
                    sa.exists().where(
                        KnowledgeFSSpaceTagBinding.tenant_id == KnowledgeFSControlSpace.tenant_id,
                        KnowledgeFSSpaceTagBinding.control_space_id == KnowledgeFSControlSpace.id,
                        KnowledgeFSSpaceTagBinding.tag_id.in_(tag_ids),
                    )
                )
            statement = statement.order_by(KnowledgeFSControlSpace.created_at.desc(), KnowledgeFSControlSpace.id.desc())
            candidates = tuple(session.scalars(statement))
            roles = resolve_local_roles(session, control_spaces=candidates, account_id=account_id)
            return tuple(product_space_snapshot(row) for row in candidates), roles

    def local_access(
        self, tenant_id: str, account_id: str, control_space_id: str
    ) -> tuple[ProductSpace, KnowledgeFSControlSpacePermissionRole | None, AuthorizationRevision | None]:
        with self._session_maker() as session:
            space, revision = space_with_revision(session, tenant_id, control_space_id)
            role = resolve_local_role(session, control_space=space, account_id=account_id)
            return product_space_snapshot(space), role, authorization_revision(revision) if revision else None

    def page_details(
        self, tenant_id: str, control_space_ids: tuple[str, ...]
    ) -> tuple[dict[str, int], dict[str, list[KnowledgeFSSpaceTagResponse]]]:
        with self._session_maker() as session:
            return _active_app_counts(
                session, tenant_id=tenant_id, control_space_ids=control_space_ids
            ), load_space_tags(session, tenant_id=tenant_id, control_space_ids=control_space_ids)

    def list_tags(self, tenant_id: str, control_space_id: str) -> list[KnowledgeFSSpaceTagResponse]:
        with self._session_maker() as session:
            return load_space_tags(session, tenant_id=tenant_id, control_space_ids=(control_space_id,))[
                control_space_id
            ]

    def replace_tags(
        self, authorized: AuthorizedKnowledgeFSControlSpace, account_id: str, requested_tag_ids: tuple[str, ...]
    ) -> list[KnowledgeFSSpaceTagResponse]:
        expected = authorized.control_space
        tenant_id, control_space_id = expected.tenant_id, expected.id
        with self._session_maker.begin() as session:
            try:
                space, revision = lock_space_access(session, tenant_id=tenant_id, control_space_id=control_space_id)
            except KnowledgeFSControlPlaneInvariantError as error:
                raise AccessChangedError("Tag authorization is no longer valid") from error
            if (
                space.state in (KnowledgeFSControlSpaceState.DELETING, KnowledgeFSControlSpaceState.DELETED)
                or space.state != expected.state
                or space.owner_account_id != expected.owner_account_id
                or space.resource_version != expected.resource_version
                or authorization_revision(revision) != authorized.revision
            ):
                raise AccessChangedError("Tag authorization changed during the request")
            tags = tuple(
                session.scalars(
                    sa.select(Tag).where(
                        Tag.id.in_(requested_tag_ids),
                        Tag.tenant_id == tenant_id,
                        Tag.type == TagType.KNOWLEDGE,
                    )
                )
            )
            if len(tags) != len(requested_tag_ids):
                raise KnowledgeFSSpaceTagValidationError(
                    "Every tag must exist in the current workspace and have type knowledge"
                )

            existing_tag_ids = set(
                session.scalars(
                    sa.select(KnowledgeFSSpaceTagBinding.tag_id).where(
                        KnowledgeFSSpaceTagBinding.tenant_id == tenant_id,
                        KnowledgeFSSpaceTagBinding.control_space_id == control_space_id,
                    )
                )
            )
            requested_tag_id_set = set(requested_tag_ids)
            removed_tag_ids = existing_tag_ids - requested_tag_id_set
            if removed_tag_ids:
                session.execute(
                    sa.delete(KnowledgeFSSpaceTagBinding).where(
                        KnowledgeFSSpaceTagBinding.tenant_id == tenant_id,
                        KnowledgeFSSpaceTagBinding.control_space_id == control_space_id,
                        KnowledgeFSSpaceTagBinding.tag_id.in_(removed_tag_ids),
                    )
                )
            for tag_id in requested_tag_id_set - existing_tag_ids:
                session.add(
                    KnowledgeFSSpaceTagBinding(
                        tenant_id=tenant_id,
                        control_space_id=control_space_id,
                        tag_id=tag_id,
                        created_by=account_id,
                    )
                )

            tags_by_id = {tag.id: tag for tag in tags}
            return [
                KnowledgeFSSpaceTagResponse(id=tag_id, name=tags_by_id[tag_id].name) for tag_id in requested_tag_ids
            ]


def load_space_tags(
    session: Session,
    *,
    tenant_id: str,
    control_space_ids: tuple[str, ...],
) -> dict[str, list[KnowledgeFSSpaceTagResponse]]:
    """Load one page of control-space tags in one query."""
    result: dict[str, list[KnowledgeFSSpaceTagResponse]] = {
        control_space_id: [] for control_space_id in control_space_ids
    }
    if not control_space_ids:
        return result
    rows = session.execute(
        sa.select(KnowledgeFSSpaceTagBinding.control_space_id, Tag.id, Tag.name)
        .join(Tag, Tag.id == KnowledgeFSSpaceTagBinding.tag_id)
        .where(
            KnowledgeFSSpaceTagBinding.tenant_id == tenant_id,
            KnowledgeFSSpaceTagBinding.control_space_id.in_(control_space_ids),
            Tag.tenant_id == tenant_id,
            Tag.type == TagType.KNOWLEDGE,
        )
        .order_by(Tag.created_at.desc(), Tag.id)
    )
    for control_space_id, tag_id, name in rows:
        result[control_space_id].append(KnowledgeFSSpaceTagResponse(id=tag_id, name=name))
    return result


def _active_app_counts(
    session: Session,
    *,
    tenant_id: str,
    control_space_ids: tuple[str, ...],
) -> dict[str, int]:
    if not control_space_ids:
        return {}
    rows = session.execute(
        sa.select(
            AppKnowledgeFSSpaceJoin.control_space_id,
            sa.func.count(sa.distinct(AppKnowledgeFSSpaceJoin.app_id)),
        )
        .where(
            AppKnowledgeFSSpaceJoin.tenant_id == tenant_id,
            AppKnowledgeFSSpaceJoin.control_space_id.in_(control_space_ids),
            AppKnowledgeFSSpaceJoin.status == KnowledgeFSAppSpaceJoinStatus.ACTIVE,
        )
        .group_by(AppKnowledgeFSSpaceJoin.control_space_id)
    )
    return dict(rows.tuples().all())
