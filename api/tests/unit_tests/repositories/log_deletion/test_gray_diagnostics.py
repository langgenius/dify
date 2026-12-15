"""Constrain SQL timings to gray log deletion transactions and keep payloads out of logs."""

import logging
from itertools import count
from time import monotonic

import pytest
from sqlalchemy import Engine, delete, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from models import Conversation, Message
from models.workflow import WorkflowNodeExecutionModel, WorkflowRun
from repositories.conversation.upload_file_references import get_log_deletion_file_reference_ids
from repositories.file.reference_queries import FileReclamationContext
from repositories.log_deletion import transaction
from services.entities.upload_file import UploadFileReferenceCandidate
from services.log_deletion import diagnostics
from tests.helpers.unit.model_factories import make_app


def test_only_scoped_driver_calls_are_measured(
    sqlite_engine: Engine, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A reused connection must shed listeners at transaction exit, even when the task is still running."""
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(transaction, "perf_counter", count(step=0.75).__next__)
    with sqlite_engine.connect() as conn, diagnostics.log_deletion_diagnostics("job-1") as stats:
        sessions = sessionmaker(bind=conn)
        with transaction.log_deletion_transaction(sessions) as session:
            session.execute(select(Conversation.id).where(Conversation.name == "secret-bound-value"))
            session.execute(select(Message.id).join(Conversation, Message.conversation_id == Conversation.id))
            session.execute(delete(WorkflowNodeExecutionModel))
            session.execute(delete(WorkflowRun))
            session.add(make_app())  # Include the implicit INSERT on flush.
        conn.execute(text("SELECT 'not-a-worker-call'"))
        assert stats.statements == 5
    assert "task=job-1 statements=5 sql_ms=3750.0" in caplog.text
    assert "conversation_ms=750.0 message_ms=750.0 workflow_ms=750.0 node_ms=750.0" in caplog.text
    assert "operation=SELECT table=messages elapsed_ms=750.0 failed=False" in caplog.text
    assert "operation=INSERT table=apps" in caplog.text
    assert "operation=DELETE table=workflow_runs" in caplog.text
    assert "secret-bound-value" not in caplog.text
    assert "SELECT conversations" not in caplog.text
    assert diagnostics.current_diagnostics.get() is None


def test_driver_failure_logged_once_without_sql_and_nested_context_restored(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Preserve the original driver exception. Failed statements must not contaminate the next task."""
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(transaction, "perf_counter", iter([0, 1, 2, 2.5]).__next__)
    with diagnostics.log_deletion_diagnostics("outer") as outer:
        with pytest.raises(OperationalError), diagnostics.log_deletion_diagnostics("inner"):
            with (
                transaction.log_deletion_transaction(sqlite_session_factory) as session,
                diagnostics.measure_input_scan("messages"),
            ):
                session.execute(text("SELECT secret_column FROM secret_table"))
        assert diagnostics.current_diagnostics.get() is outer
        with transaction.log_deletion_transaction(sqlite_session_factory) as session:
            session.execute(select(Message.id))
    assert caplog.text.count("Slow log deletion SQL") == 1
    assert "task=inner group=other operation=OTHER table=unknown elapsed_ms=1000.0 failed=True" in caplog.text
    assert "task=outer statements=1 sql_ms=500.0" in caplog.text
    assert "secret_" not in caplog.text
    assert "Log deletion input scans" not in caplog.text


def test_file_queries_and_streaming_costs_are_disjoint(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Capture input fetch and parsing even for empty pages without adding driver times twice."""
    caplog.set_level(logging.INFO)
    with sqlite_session_factory.begin() as session:
        session.add(make_app())
    monkeypatch.setattr(transaction, "perf_counter", count(step=0.125).__next__)
    monkeypatch.setattr(diagnostics, "perf_counter", iter([0, 1.125, 2, 2.5]).__next__)
    context = FileReclamationContext("tenant-1", "job-2", monotonic() + 30)
    with diagnostics.log_deletion_diagnostics("job-2") as stats:
        with transaction.file_reclamation_transaction(sqlite_session_factory, context) as session:
            get_log_deletion_file_reference_ids(
                session,
                tenant_id="tenant-1",
                candidates=[UploadFileReferenceCandidate(id="candidate", key="")],
            )
        assert stats.statements == 4
        assert sum(stats.sql_ms.values()) == stats.sql_ms["file"] == 500
        assert stats.scan_ms == {"conversations": 1000, "messages": 375}
    assert "Slow log deletion input scan: task=job-2 table=conversations elapsed_ms=1000.0" in caplog.text
    assert "Log deletion input scans: task=job-2 conversations_ms=1000.0 messages_ms=375.0" in caplog.text
    assert "Slow log deletion SQL" not in caplog.text
