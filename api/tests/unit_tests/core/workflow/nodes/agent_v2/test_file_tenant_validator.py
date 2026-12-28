"""Defensive tests for UploadFileTenantValidator (Stage 4 §5.3).

The validator must never raise on pathological inputs: the Agent backend may
hand us garbage in the ``file_id`` slot because the protocol layer only
asserts ``{"type": "string"}``. Anything that isn't a real UUID belonging to
the current tenant should simply return False.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import Engine, event
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker

from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from core.app.file_access import FileAccessScope, bind_file_access_scope
from core.workflow.file_reference import build_file_reference
from core.workflow.nodes.agent_v2.file_tenant_validator import UploadFileTenantValidator
from core.workflow.nodes.agent_v2.output_file_access import workflow_output_file_scope
from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from graphon.file import FileTransferMethod
from models import ToolFile, UploadFile

TABLES = (ToolFile, UploadFile)
TENANT_ID = "11111111-1111-1111-1111-111111111111"
OTHER_TENANT_ID = "22222222-2222-2222-2222-222222222222"
USER_ID = "33333333-3333-3333-3333-333333333333"


@pytest.fixture
def executed_statements(sqlite_engine: Engine) -> Iterator[list[str]]:
    statements: list[str] = []

    def record_statement(_connection, _cursor, statement: str, _parameters, _context, _executemany) -> None:
        statements.append(statement)

    event.listen(sqlite_engine, "before_cursor_execute", record_statement)
    try:
        yield statements
    finally:
        event.remove(sqlite_engine, "before_cursor_execute", record_statement)


def test_empty_inputs_return_false_without_db_hit(
    executed_statements: list[str], sqlite_session_factory: sessionmaker[Session]
) -> None:
    validator = UploadFileTenantValidator(sqlite_session_factory)
    assert (
        validator.is_accessible_file_mapping(
            file_id="",
            tenant_id="tenant-1",
            transfer_method=FileTransferMethod.LOCAL_FILE,
        )
        is False
    )
    assert (
        validator.is_accessible_file_mapping(
            file_id="abc",
            tenant_id="",
            transfer_method=FileTransferMethod.LOCAL_FILE,
        )
        is False
    )
    assert executed_statements == []


@pytest.mark.parametrize(
    "bad_file_id",
    [
        "not-a-uuid",
        "this-id-does-not-exist",
        "0123",
        "🤖🤖🤖",
        "../../etc/passwd",
        "550e8400-e29b-41d4-a716-446655440000-trailing",
    ],
)
def test_non_uuid_file_ids_return_false_without_db_hit(
    bad_file_id: str, executed_statements: list[str], sqlite_session_factory: sessionmaker[Session]
) -> None:
    validator = UploadFileTenantValidator(sqlite_session_factory)
    assert (
        validator.is_accessible_file_mapping(
            file_id=bad_file_id,
            tenant_id="tenant-1",
            transfer_method=FileTransferMethod.LOCAL_FILE,
        )
        is False
    )
    assert executed_statements == []


def test_db_error_swallowed_and_returns_false(
    sqlite_engine: Engine, sqlite_session_factory: sessionmaker[Session]
) -> None:
    """Any DB-level fault (timeout, dialect quirk, connection drop) must reject
    the file rather than crash the workflow node."""
    validator = UploadFileTenantValidator(sqlite_session_factory)
    valid_uuid = "550e8400-e29b-41d4-a716-446655440000"
    rollbacks: list[bool] = []

    def fail_query(*_args) -> None:
        raise SQLAlchemyError("boom")

    def record_rollback(_connection) -> None:
        rollbacks.append(True)

    event.listen(sqlite_engine, "before_cursor_execute", fail_query)
    event.listen(sqlite_engine, "rollback", record_rollback)
    try:
        assert (
            validator.is_accessible_file_mapping(
                file_id=valid_uuid,
                tenant_id="tenant-1",
                transfer_method=FileTransferMethod.LOCAL_FILE,
            )
            is False
        )
    finally:
        event.remove(sqlite_engine, "before_cursor_execute", fail_query)
        event.remove(sqlite_engine, "rollback", record_rollback)

    assert rollbacks == [True]


@pytest.mark.parametrize("sqlite_session", [TABLES], indirect=True)
def test_accessible_file_mapping_checks_transfer_method_family(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> None:
    validator = UploadFileTenantValidator(sqlite_session_factory)
    upload_file = UploadFile(
        tenant_id=TENANT_ID,
        storage_type=StorageType.LOCAL,
        key="uploads/report.pdf",
        name="report.pdf",
        size=42,
        extension="pdf",
        mime_type="application/pdf",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=USER_ID,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        used=False,
    )
    tool_file = ToolFile(
        user_id=USER_ID,
        tenant_id=TENANT_ID,
        conversation_id=None,
        file_key="tools/chart.png",
        mimetype="image/png",
        name="chart.png",
        size=99,
    )
    sqlite_session.add_all([upload_file, tool_file])
    sqlite_session.commit()

    assert validator.is_accessible_file_mapping(
        file_id=upload_file.id,
        tenant_id=TENANT_ID,
        transfer_method=FileTransferMethod.LOCAL_FILE,
    )
    assert validator.is_accessible_file_mapping(
        file_id=upload_file.id,
        tenant_id=TENANT_ID,
        transfer_method=FileTransferMethod.DATASOURCE_FILE,
    )
    assert validator.is_accessible_file_mapping(
        file_id=tool_file.id,
        tenant_id=TENANT_ID,
        transfer_method=FileTransferMethod.TOOL_FILE,
    )
    assert not validator.is_accessible_file_mapping(
        file_id=upload_file.id,
        tenant_id=OTHER_TENANT_ID,
        transfer_method=FileTransferMethod.LOCAL_FILE,
    )
    assert not validator.is_accessible_file_mapping(
        file_id=tool_file.id,
        tenant_id=OTHER_TENANT_ID,
        transfer_method=FileTransferMethod.TOOL_FILE,
    )
    assert not validator.is_accessible_file_mapping(
        file_id=upload_file.id,
        tenant_id=TENANT_ID,
        transfer_method=FileTransferMethod.TOOL_FILE,
    )
    assert not validator.is_accessible_file_mapping(
        file_id=tool_file.id,
        tenant_id=TENANT_ID,
        transfer_method=FileTransferMethod.LOCAL_FILE,
    )


@pytest.mark.parametrize("sqlite_session", [TABLES], indirect=True)
def test_output_scope_reauthorizes_only_exact_legacy_candidates(sqlite_session: Session) -> None:
    # Capture queries on this maker only, independently of the process-wide pool.
    sessions = sessionmaker(bind=sqlite_session.get_bind())
    reads: list[bool] = []

    @event.listens_for(sessions, "do_orm_execute")
    def observe(_execution: ORMExecuteState) -> None:
        reads.append(True)

    validator = UploadFileTenantValidator(sessions)
    legacy, referenced, protected, foreign, invalid = (
        ToolFile(
            user_id=USER_ID,
            tenant_id=tenant,
            conversation_id=None,
            file_key=f"files/{uuid4()}",
            mimetype="image/png",
            name="plot.png",
            size=32,
            agent_run_id=run_id,
        )
        for tenant, run_id in (
            (TENANT_ID, None),
            (TENANT_ID, None),
            (TENANT_ID, str(uuid4())),
            (OTHER_TENANT_ID, None),
            (TENANT_ID, None),
        )
    )
    sqlite_session.add_all([legacy, referenced, protected, foreign, invalid])
    sqlite_session.commit()
    ctx = DifyRunContext(
        tenant_id=TENANT_ID,
        app_id="app",
        user_id=USER_ID,
        user_from=UserFrom.ACCOUNT,
        invoke_from=InvokeFrom.DEBUGGER,
    )
    initial = FileAccessScope(
        TENANT_ID,
        USER_ID,
        UserFrom.ACCOUNT,
        InvokeFrom.DEBUGGER,
        granted_tool_file_ids=frozenset({legacy.id, referenced.id, protected.id, foreign.id, invalid.id}),
    )
    output = {
        "item": {"id": legacy.id},
        "files": [
            {"transfer_method": "tool_file", "reference": build_file_reference(record_id=referenced.id)},
            {"id": protected.id},
            {"id": foreign.id},
        ],
        "invalid": [
            {"id": invalid.id, "url": "extra"},
            {"id": 42},
            {"id": "bad-id"},
            {"transfer_method": "tool_file", "reference": invalid.id},
            {"transfer_method": "local_file", "reference": build_file_reference(record_id=invalid.id)},
            {"transfer_method": "tool_file", "reference": build_file_reference(record_id=invalid.id), "id": invalid.id},
        ],
    }
    with bind_file_access_scope(initial):
        current, grants = workflow_output_file_scope(ctx, output, None, "run", None, validator.legacy_output_grants)
    assert current.granted_tool_file_ids == frozenset({legacy.id, referenced.id})
    assert not grants
    assert reads == [True]
