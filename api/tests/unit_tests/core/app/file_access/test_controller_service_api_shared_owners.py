from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.app.file_access import DatabaseFileAccessController, FileAccessScope
from extensions.storage.storage_type import StorageType
from models import ToolFile, UploadFile
from models.base import TypeBase
from models.enums import CreatorUserRole

TENANT_ID = "11111111-1111-1111-1111-111111111111"
OTHER_TENANT_ID = "22222222-2222-2222-2222-222222222222"
END_USER_ID = "33333333-3333-3333-3333-333333333333"
SHARED_OWNER_ID = "44444444-4444-4444-4444-444444444444"
UNLISTED_END_USER_ID = "55555555-5555-5555-5555-555555555555"
ACCOUNT_ID = "66666666-6666-6666-6666-666666666666"
SHARED_UPLOAD_FILE_ID = "77777777-7777-7777-7777-777777777777"
OWN_UPLOAD_FILE_ID = "88888888-8888-8888-8888-888888888888"
UNLISTED_UPLOAD_FILE_ID = "99999999-9999-9999-9999-999999999999"
ACCOUNT_UPLOAD_FILE_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
GRANTED_UPLOAD_FILE_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
OTHER_TENANT_UPLOAD_FILE_ID = "cccccccc-cccc-cccc-cccc-cccccccccccc"
TOOL_FILE_ID = "dddddddd-dddd-dddd-dddd-dddddddddddd"

SHARED_OWNERS_CONFIG = "inner_SERVICE_API_SHARED_UPLOAD_OWNERS"


@pytest.fixture
def file_session(sqlite_engine: Engine) -> Iterator[Session]:
    tables = [TypeBase.metadata.tables[model.__tablename__] for model in (UploadFile, ToolFile)]
    TypeBase.metadata.create_all(sqlite_engine, tables=tables)
    session_maker = sessionmaker(bind=sqlite_engine, expire_on_commit=False)
    with session_maker() as session:
        add_upload_file(session, file_id=SHARED_UPLOAD_FILE_ID, created_by=SHARED_OWNER_ID)
        add_upload_file(session, file_id=OWN_UPLOAD_FILE_ID, created_by=END_USER_ID)
        add_upload_file(session, file_id=UNLISTED_UPLOAD_FILE_ID, created_by=UNLISTED_END_USER_ID)
        add_upload_file(
            session,
            file_id=ACCOUNT_UPLOAD_FILE_ID,
            created_by=ACCOUNT_ID,
            created_by_role=CreatorUserRole.ACCOUNT,
        )
        add_upload_file(session, file_id=GRANTED_UPLOAD_FILE_ID, created_by=UNLISTED_END_USER_ID)
        add_upload_file(
            session, file_id=OTHER_TENANT_UPLOAD_FILE_ID, created_by=SHARED_OWNER_ID, tenant=OTHER_TENANT_ID
        )
        add_tool_file(session, file_id=TOOL_FILE_ID, user_id=SHARED_OWNER_ID)
        session.commit()
        yield session


def add_upload_file(
    session: Session,
    *,
    file_id: str,
    created_by: str,
    tenant: str = TENANT_ID,
    created_by_role: CreatorUserRole = CreatorUserRole.END_USER,
) -> UploadFile:
    upload_file = UploadFile(
        tenant_id=tenant,
        storage_type=StorageType.LOCAL,
        key=f"upload_files/{file_id}.txt",
        name="report.txt",
        size=8,
        extension="txt",
        mime_type="text/plain",
        created_by_role=created_by_role,
        created_by=created_by,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        used=False,
    )
    upload_file.id = file_id
    session.add(upload_file)
    return upload_file


def add_tool_file(session: Session, *, file_id: str, user_id: str, tenant: str = TENANT_ID) -> ToolFile:
    tool_file = ToolFile(
        user_id=user_id,
        tenant_id=tenant,
        conversation_id=None,
        file_key=f"tools/{file_id}.txt",
        mimetype="text/plain",
        name="report.txt",
        size=8,
    )
    tool_file.id = file_id
    session.add(tool_file)
    return tool_file


def scope(
    *,
    invoke_from: InvokeFrom = InvokeFrom.SERVICE_API,
    user_id: str = END_USER_ID,
    user_from: UserFrom = UserFrom.END_USER,
    tenant_id: str = TENANT_ID,
    granted_upload_file_ids: frozenset[str] = frozenset(),
) -> FileAccessScope:
    return FileAccessScope(
        tenant_id=tenant_id,
        user_id=user_id,
        user_from=user_from,
        invoke_from=invoke_from,
        granted_upload_file_ids=granted_upload_file_ids,
    )


def _readable_file_ids(controller: DatabaseFileAccessController, session: Session, scope: FileAccessScope) -> set[str]:
    return {
        upload_file.id
        for upload_file in session.query(UploadFile).all()
        if controller.get_upload_file(session=session, file_id=upload_file.id, scope=scope) is not None
    }


@pytest.fixture
def shared_owners(config_overrides: Callable[..., None]) -> Callable[[dict[str, list[str]]], None]:
    """Enable ``SERVICE_API_SHARED_UPLOAD_OWNERS`` through the real config parsing path."""

    def enable(mapping: dict[str, list[str]]) -> None:
        config_overrides(**{SHARED_OWNERS_CONFIG: json.dumps(mapping)})

    config_overrides(**{SHARED_OWNERS_CONFIG: ""})
    return enable


def test_disabled_allowlist_keeps_per_end_user_isolation(
    file_session: Session, shared_owners: Callable[[dict[str, list[str]]], None]
) -> None:
    controller = DatabaseFileAccessController()

    # Default empty string ("") keeps strict per-end-user isolation.
    assert controller.get_upload_file(session=file_session, file_id=SHARED_UPLOAD_FILE_ID, scope=scope()) is None
    assert controller.get_upload_file(session=file_session, file_id=OWN_UPLOAD_FILE_ID, scope=scope()) is not None

    # Explicit empty JSON object ("{}") behaves identically.
    shared_owners({})
    assert controller.get_upload_file(session=file_session, file_id=SHARED_UPLOAD_FILE_ID, scope=scope()) is None
    assert controller.get_upload_file(session=file_session, file_id=OWN_UPLOAD_FILE_ID, scope=scope()) is not None


def test_service_api_can_read_allowlisted_end_user_uploads(
    file_session: Session, shared_owners: Callable[[dict[str, list[str]]], None]
) -> None:
    shared_owners({TENANT_ID: [SHARED_OWNER_ID]})
    controller = DatabaseFileAccessController()

    shared = controller.get_upload_file(session=file_session, file_id=SHARED_UPLOAD_FILE_ID, scope=scope())

    assert shared is not None
    assert shared.created_by == SHARED_OWNER_ID
    assert shared.created_by_role == CreatorUserRole.END_USER


def test_same_tenant_end_user_outside_the_allowlist_stays_private(
    file_session: Session, shared_owners: Callable[[dict[str, list[str]]], None]
) -> None:
    shared_owners({TENANT_ID: [SHARED_OWNER_ID]})
    controller = DatabaseFileAccessController()

    assert controller.get_upload_file(session=file_session, file_id=UNLISTED_UPLOAD_FILE_ID, scope=scope()) is None


def test_allowlisted_account_uploads_stay_private(
    file_session: Session, shared_owners: Callable[[dict[str, list[str]]], None]
) -> None:
    # A misconfigured account ID must not widen access to account-owned uploads.
    shared_owners({TENANT_ID: [ACCOUNT_ID]})
    controller = DatabaseFileAccessController()

    assert controller.get_upload_file(session=file_session, file_id=ACCOUNT_UPLOAD_FILE_ID, scope=scope()) is None


def test_allowlist_does_not_cross_tenant_boundaries(
    file_session: Session, shared_owners: Callable[[dict[str, list[str]]], None]
) -> None:
    shared_owners({OTHER_TENANT_ID: [SHARED_OWNER_ID]})
    controller = DatabaseFileAccessController()

    assert controller.get_upload_file(session=file_session, file_id=OTHER_TENANT_UPLOAD_FILE_ID, scope=scope()) is None
    assert (
        controller.get_upload_file(
            session=file_session,
            file_id=SHARED_UPLOAD_FILE_ID,
            scope=scope(tenant_id=OTHER_TENANT_ID),
        )
        is None
    )


@pytest.mark.parametrize(
    "invoke_from",
    [member for member in InvokeFrom if member != InvokeFrom.SERVICE_API],
)
def test_allowlist_only_applies_to_service_api(
    file_session: Session,
    shared_owners: Callable[[dict[str, list[str]]], None],
    invoke_from: InvokeFrom,
) -> None:
    shared_owners({TENANT_ID: [SHARED_OWNER_ID]})
    controller = DatabaseFileAccessController()

    assert (
        controller.get_upload_file(
            session=file_session,
            file_id=SHARED_UPLOAD_FILE_ID,
            scope=scope(invoke_from=invoke_from),
        )
        is None
    )
    assert (
        controller.get_upload_file(
            session=file_session,
            file_id=OWN_UPLOAD_FILE_ID,
            scope=scope(invoke_from=invoke_from),
        )
        is not None
    )


def test_allowlist_does_not_change_account_caller_behavior(
    file_session: Session, shared_owners: Callable[[dict[str, list[str]]], None]
) -> None:
    # Account callers are only tenant scoped today; the allowlist must not alter that either way.
    controller = DatabaseFileAccessController()
    account_scope = scope(user_id=ACCOUNT_ID, user_from=UserFrom.ACCOUNT)
    without_allowlist = _readable_file_ids(controller, file_session, account_scope)

    shared_owners({TENANT_ID: [SHARED_OWNER_ID]})

    assert _readable_file_ids(controller, file_session, account_scope) == without_allowlist
    assert ACCOUNT_UPLOAD_FILE_ID in without_allowlist
    assert OTHER_TENANT_UPLOAD_FILE_ID not in without_allowlist


def test_allowlist_keeps_granted_upload_files_alongside_shared_owners(
    file_session: Session, shared_owners: Callable[[dict[str, list[str]]], None]
) -> None:
    shared_owners({TENANT_ID: [SHARED_OWNER_ID]})
    controller = DatabaseFileAccessController()

    readable = _readable_file_ids(
        controller,
        file_session,
        scope(granted_upload_file_ids=frozenset({GRANTED_UPLOAD_FILE_ID})),
    )

    assert readable == {OWN_UPLOAD_FILE_ID, SHARED_UPLOAD_FILE_ID, GRANTED_UPLOAD_FILE_ID}


def test_granted_upload_files_and_allowlist_enforce_tenant_and_role_boundaries(
    file_session: Session, shared_owners: Callable[[dict[str, list[str]]], None]
) -> None:
    shared_owners({TENANT_ID: [SHARED_OWNER_ID, ACCOUNT_ID]})
    controller = DatabaseFileAccessController()

    readable = _readable_file_ids(
        controller,
        file_session,
        scope(granted_upload_file_ids=frozenset({GRANTED_UPLOAD_FILE_ID, OTHER_TENANT_UPLOAD_FILE_ID})),
    )

    assert readable == {OWN_UPLOAD_FILE_ID, SHARED_UPLOAD_FILE_ID, GRANTED_UPLOAD_FILE_ID}


def test_caller_listed_in_allowlist_only_reads_own_and_other_allowlisted_uploads(
    file_session: Session, shared_owners: Callable[[dict[str, list[str]]], None]
) -> None:
    controller = DatabaseFileAccessController()

    shared_owners({TENANT_ID: [END_USER_ID]})
    assert _readable_file_ids(controller, file_session, scope()) == {OWN_UPLOAD_FILE_ID}

    shared_owners({TENANT_ID: [END_USER_ID, SHARED_OWNER_ID]})
    assert _readable_file_ids(controller, file_session, scope()) == {OWN_UPLOAD_FILE_ID, SHARED_UPLOAD_FILE_ID}


def test_readable_uploads_are_bounded_to_the_allowlist(
    file_session: Session, shared_owners: Callable[[dict[str, list[str]]], None]
) -> None:
    shared_owners({TENANT_ID: [SHARED_OWNER_ID]})

    readable = _readable_file_ids(DatabaseFileAccessController(), file_session, scope())

    assert readable == {OWN_UPLOAD_FILE_ID, SHARED_UPLOAD_FILE_ID}


def test_allowlist_does_not_widen_tool_file_access(
    file_session: Session, shared_owners: Callable[[dict[str, list[str]]], None]
) -> None:
    shared_owners({TENANT_ID: [SHARED_OWNER_ID]})
    controller = DatabaseFileAccessController()

    assert controller.get_tool_file(session=file_session, file_id=TOOL_FILE_ID, scope=scope()) is None
