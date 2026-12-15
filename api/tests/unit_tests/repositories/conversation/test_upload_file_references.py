"""Chat input ownership checks for log deletion."""

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from enums.creator import CreatorUserRole
from graphon.file import FileTransferMethod, FileType
from models import MessageFile
from models.enums import ConversationFromSource
from repositories.conversation.upload_file_references import _bounded_inputs, get_log_deletion_file_reference_ids
from services.entities.upload_file import UploadFileReferenceCandidate
from tests.helpers.unit.model_factories import make_app, make_conversation, make_message


def _record_sql(session: Session) -> list[str]:
    """Collect normalized statements on the test session's current connection until it closes."""
    statements: list[str] = []

    @event.listens_for(session.connection(), "before_cursor_execute")
    def record_sql(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        """Record the SQL sent to SQLite without its bound values."""
        statements.append(" ".join(statement.lower().split()))

    return statements


def test_expired_input_scan_does_not_report_an_empty_result() -> None:
    """When a cursor fetch outlives the budget, fail the ownership check and retain all candidates."""
    with pytest.raises(TimeoutError):
        next(_bounded_inputs([[{"file": {}}]], deadline=float("-inf")))


def test_log_deletion_bounds_app_filters_and_checks_sibling_apps(sqlite_session: Session) -> None:
    """Check initial and per-turn references across app batches without reading another tenant's inputs."""
    sqlite_session.add_all(make_app(app_id=f"app-{i}") for i in range(501))
    sqlite_session.add(make_app(app_id="other", tenant_id="tenant-2"))
    for app_id, file_id in (("app-0", "initial"), ("app-500", "shared"), ("other", "foreign")):
        sqlite_session.add(
            make_conversation(
                conversation_id=app_id,
                app_id=app_id,
                from_source=ConversationFromSource.API,
                inputs={"doc": {"transfer_method": "local_file", "related_id": file_id}},
            )
        )
    sqlite_session.add(
        make_message(
            app_id="app-500",
            conversation_id="app-500",
            from_source=ConversationFromSource.API,
            query="",
            message={},
            answer="",
            inputs={"images": [{"transfer_method": "tool_file", "tool_file_id": "turn"}]},
        )
    )
    sqlite_session.flush()
    statements = _record_sql(sqlite_session)
    candidates = [UploadFileReferenceCandidate(id=name, key="") for name in ("initial", "shared", "turn", "foreign")]
    referenced = get_log_deletion_file_reference_ids(sqlite_session, tenant_id="tenant-1", candidates=candidates)

    assert referenced == {"initial", "shared", "turn"}
    assert sum("from apps " in sql for sql in statements) == 1
    for table in ("conversations", "messages"):
        queries = [sql for sql in statements if f"from {table} " in sql]
        assert len(queries) == 2
        assert all(f"{table}.app_id in (" in sql and "join apps" not in sql for sql in queries)


def test_log_deletion_skips_app_lookup_when_attachment_covers_all_candidates(sqlite_session: Session) -> None:
    """An indexed attachment match must avoid both the app lookup and input reads."""
    sqlite_session.add(
        MessageFile(
            message_id="message",
            upload_file_id="attached",
            type=FileType.IMAGE,
            transfer_method=FileTransferMethod.LOCAL_FILE,
            created_by_role=CreatorUserRole.END_USER,
            created_by="user",
        )
    )
    sqlite_session.flush()
    statements = _record_sql(sqlite_session)
    candidate = UploadFileReferenceCandidate(id="attached", key="")
    referenced = get_log_deletion_file_reference_ids(sqlite_session, tenant_id="tenant-1", candidates=[candidate])

    assert referenced == {"attached"}
    assert len(statements) == 1
    assert "message_files" in statements[0]
