from dataclasses import dataclass, field

import pytest
import sqlalchemy as sa
from sqlalchemy import event
from sqlalchemy.orm import Session, sessionmaker

from models.enums import TagType
from models.knowledge_fs import (
    KnowledgeFSAuthorizationRevision,
    KnowledgeFSControlSpace,
    KnowledgeFSControlSpaceState,
    KnowledgeFSControlSpaceVisibility,
    KnowledgeFSSpaceTagBinding,
)
from models.model import Tag
from repositories.knowledge_fs.product_spaces import SQLAlchemyProductSpaces
from services.knowledge_fs.authorization import AuthorizedKnowledgeFSControlSpace
from services.knowledge_fs.errors import KnowledgeFSSpaceTagValidationError
from services.knowledge_fs.operations import KnowledgeFSProductPermission
from services.knowledge_fs.space_tag_service import (
    KnowledgeFSSpaceTagService,
)


def _space() -> KnowledgeFSControlSpace:
    space = KnowledgeFSControlSpace(
        tenant_id="tenant-1",
        owner_account_id="account-1",
        provisioning_key="space-1",
        knowledge_space_id="remote-1",
        state=KnowledgeFSControlSpaceState.ACTIVE,
        visibility=KnowledgeFSControlSpaceVisibility.ONLY_ME,
    )
    space.id = "control-1"
    return space


def _tag(tag_id: str, *, tenant_id: str = "tenant-1", tag_type: TagType = TagType.KNOWLEDGE) -> Tag:
    tag = Tag(name=tag_id, type=tag_type, tenant_id=tenant_id, created_by="account-1")
    tag.id = tag_id
    return tag


@dataclass
class _RecordingAuthorization:
    store: SQLAlchemyProductSpaces
    permissions: list[KnowledgeFSProductPermission] = field(default_factory=list)

    def authorize_control_space(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        permission: KnowledgeFSProductPermission,
        require_active: bool = False,
    ) -> AuthorizedKnowledgeFSControlSpace:
        assert (tenant_id, account_id, control_space_id) == ("tenant-1", "account-1", "control-1")
        assert require_active is False
        self.permissions.append(permission)
        space, _, revision = self.store.local_access(tenant_id, account_id, control_space_id)
        return AuthorizedKnowledgeFSControlSpace(space, permission, (permission,), revision)


def _service(factory: sessionmaker[Session]) -> tuple[KnowledgeFSSpaceTagService, _RecordingAuthorization]:
    with factory.begin() as session:
        session.add(KnowledgeFSAuthorizationRevision(tenant_id="tenant-1", control_space_id="control-1"))
    store = SQLAlchemyProductSpaces(factory)
    product = _RecordingAuthorization(store)
    return KnowledgeFSSpaceTagService(store, product=product), product


def test_replace_tags_is_idempotent_and_lists_final_set(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all([_space(), _tag("tag-1"), _tag("tag-2")])
    service, product = _service(sqlite_session_factory)

    first = service.replace_tags(
        tenant_id="tenant-1",
        account_id="account-1",
        control_space_id="control-1",
        tag_ids=["tag-2", "tag-1", "tag-2"],
    )
    second = service.replace_tags(
        tenant_id="tenant-1",
        account_id="account-1",
        control_space_id="control-1",
        tag_ids=["tag-1"],
    )

    assert [tag.id for tag in first] == ["tag-2", "tag-1"]
    assert [tag.id for tag in second] == ["tag-1"]
    assert [
        tag.id for tag in service.list_tags(tenant_id="tenant-1", account_id="account-1", control_space_id="control-1")
    ] == ["tag-1"]
    with sqlite_session_factory() as session:
        assert session.scalar(sa.select(sa.func.count(KnowledgeFSSpaceTagBinding.id))) == 1
    assert product.permissions[0] is KnowledgeFSProductPermission.EDIT


@pytest.mark.parametrize(
    "invalid_tag",
    [_tag("cross-tenant", tenant_id="tenant-2"), _tag("app-tag", tag_type=TagType.APP)],
)
def test_replace_tags_rejects_cross_tenant_and_non_knowledge_tags_atomically(
    sqlite_session_factory: sessionmaker[Session], invalid_tag: Tag
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all([_space(), _tag("valid-tag"), invalid_tag])
    service, _ = _service(sqlite_session_factory)

    with pytest.raises(KnowledgeFSSpaceTagValidationError):
        service.replace_tags(
            tenant_id="tenant-1",
            account_id="account-1",
            control_space_id="control-1",
            tag_ids=["valid-tag", invalid_tag.id],
        )

    with sqlite_session_factory() as session:
        assert session.scalar(sa.select(sa.func.count(KnowledgeFSSpaceTagBinding.id))) == 0


def test_replace_empty_set_locks_space_before_reading_bindings(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all([_space(), _tag("tag-1"), _tag("tag-2")])
        engine = session.get_bind()
    service, _ = _service(sqlite_session_factory)
    args = {"tenant_id": "tenant-1", "account_id": "account-1", "control_space_id": "control-1"}
    order: list[str] = []
    competing = False

    def record(_conn: object, statement: object, *_args: object) -> None:
        nonlocal competing
        sql = str(statement)
        if "FOR UPDATE" in sql and "FROM knowledge_fs_control_spaces" in sql:
            # Both requests have been authorized on the empty set. Let the competing
            # replacement commit just before the first request acquires the parent lock.
            if not competing:
                competing = True
                service.replace_tags(**args, tag_ids=["tag-1"])
            order.append("space")
        if "FOR UPDATE" in sql and "FROM knowledge_fs_authorization_revisions" in sql:
            order.append("revision")
        if sql.startswith("SELECT") and "FROM " + KnowledgeFSSpaceTagBinding.__tablename__ in sql:
            order.append("bindings")

    event.listen(engine, "before_execute", record)
    try:
        service.replace_tags(**args, tag_ids=["tag-2"])
    finally:
        event.remove(engine, "before_execute", record)
    assert order == ["space", "revision", "bindings"] * 2
    assert [tag.id for tag in service.list_tags(**args)] == ["tag-2"]
