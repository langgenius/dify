"""Chat input ownership checks for log deletion."""

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from enums.creator import CreatorUserRole
from graphon.file import FileTransferMethod, FileType
from models import MessageFile
from models.enums import ConversationFromSource
from repositories.conversation import upload_file_references
from repositories.conversation.upload_file_references import _bounded_inputs, get_log_deletion_file_reference_ids
from repositories.file import reference_queries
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


def test_input_scan_checks_time_after_parsing_the_last_page(monkeypatch: pytest.MonkeyPatch) -> None:
    """A final page that used the remaining budget must not signal a complete scan."""
    elapsed = 0.0
    monkeypatch.setattr(reference_queries, "monotonic", lambda: elapsed)
    inputs = _bounded_inputs([[{"file": {}}]], deadline=30.0)
    assert next(inputs) == {"file": {}}
    elapsed = 30.0
    with pytest.raises(TimeoutError):
        next(inputs)


@pytest.mark.parametrize(("group_deadline", "elapsed_at_timeout"), [(None, 56), (60, 56), (20, 28)])
def test_input_scan_checks_time_after_an_empty_final_query(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch, group_deadline: float | None, elapsed_at_timeout: int
) -> None:
    """Even with no rows, stop after the read that exhausts the earlier budget."""
    sqlite_session.add(make_app())
    sqlite_session.flush()
    elapsed = 0.0
    monkeypatch.setattr(upload_file_references, "monotonic", lambda: elapsed)
    monkeypatch.setattr(reference_queries, "monotonic", lambda: elapsed)
    if group_deadline is not None:
        reference_queries.FileReclamationContext("tenant-1", "task-1", group_deadline).bind(sqlite_session)

    @event.listens_for(sqlite_session.connection(), "after_cursor_execute")
    def charge_read(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        """Advance only the elapsed time of real input queries."""
        nonlocal elapsed
        if "SELECT conversations.inputs" in statement or "SELECT messages.inputs" in statement:
            elapsed += 28

    candidate = UploadFileReferenceCandidate(id="candidate", key="")
    with pytest.raises(TimeoutError):
        get_log_deletion_file_reference_ids(sqlite_session, tenant_id="tenant-1", candidates=[candidate])
    assert elapsed == elapsed_at_timeout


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


# spec: app-log-deletion/keep-a-file-used-elsewhere
def test_log_deletion_checks_file_fields_without_a_transfer_method(sqlite_session: Session) -> None:
    """Single-field input mappings must reach the parser even without another file marker in the row."""
    sqlite_session.add(make_app())
    for field in ("reference", "related_id"):
        sqlite_session.add(
            make_conversation(
                conversation_id=field,
                from_source=ConversationFromSource.API,
                inputs={"doc": {field: f"file-{field}"}},
            )
        )
    sqlite_session.flush()

    candidates = [UploadFileReferenceCandidate(id=f"file-{field}", key="") for field in ("reference", "related_id")]
    assert get_log_deletion_file_reference_ids(sqlite_session, tenant_id="tenant-1", candidates=candidates) == {
        "file-reference",
        "file-related_id",
    }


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
