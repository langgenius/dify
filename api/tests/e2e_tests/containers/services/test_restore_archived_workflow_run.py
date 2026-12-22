"""
Testcontainers integration tests for workflow run restore functionality.
"""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from models.workflow import WorkflowPause, WorkflowRun
from services.retention.workflow_run.restore_archived_workflow_run import WorkflowRunRestore


class TestWorkflowRunRestore:
    """Tests for the WorkflowRunRestore class."""

    def test_restore_initialization(self) -> None:
        """Restore service should respect dry_run flag."""
        restore = WorkflowRunRestore(dry_run=True)

        assert restore.dry_run is True

    def test_convert_datetime_fields(self) -> None:
        """ISO datetime strings should be converted to datetime objects."""
        record = {
            "id": "test-id",
            "created_at": "2024-01-01T12:00:00",
            "finished_at": "2024-01-01T12:05:00",
            "name": "test",
        }

        restore = WorkflowRunRestore()
        result = restore._convert_datetime_fields(record, WorkflowRun)

        assert isinstance(result["created_at"], datetime)
        assert result["created_at"].year == 2024
        assert result["created_at"].month == 1
        assert result["name"] == "test"

    def test_restore_table_records_returns_rowcount(self, db_session_with_containers: Session) -> None:
        """Restore should return inserted rowcount."""
        restore = WorkflowRunRestore()
        record_id = str(uuid4())
        records = [
            {
                "id": record_id,
                "workflow_id": str(uuid4()),
                "workflow_run_id": str(uuid4()),
                "state_object_key": f"workflow-state-{uuid4()}.json",
                "created_at": "2024-01-01T00:00:00",
                "updated_at": "2024-01-01T00:00:00",
            }
        ]

        restored = restore._restore_table_records(
            db_session_with_containers,
            "workflow_pauses",
            records,
            schema_version="1.0",
        )

        assert restored == 1
        restored_pause = db_session_with_containers.scalar(select(WorkflowPause).where(WorkflowPause.id == record_id))
        assert restored_pause is not None

    def test_restore_table_records_unknown_table(self, db_session_with_containers: Session) -> None:
        """Unknown table names should be ignored gracefully."""
        restore = WorkflowRunRestore()

        restored = restore._restore_table_records(
            db_session_with_containers,
            "unknown_table",
            [{"id": str(uuid4())}],
            schema_version="1.0",
        )

        assert restored == 0


class _FakeArchiveStorage:
    """Plain fake returning a fixed archive bundle for any key."""

    def __init__(self, data: bytes) -> None:
        self._data = data

    def get_object(self, _key: str) -> bytes:
        return self._data


def test_restore_secondary_unique_conflict_rolls_back_and_keeps_archive_log(
    db_session_with_containers: Session,
) -> None:
    """A secondary unique-key conflict must roll back the restore and keep the archive log."""
    import io
    import json
    import zipfile
    from unittest.mock import patch

    from sqlalchemy.orm import sessionmaker

    from enums.creator import CreatorUserRole
    from graphon.enums import WorkflowExecutionStatus
    from models.enums import ExecutionOffLoadType, WorkflowRunTriggeredFrom
    from models.workflow import WorkflowArchiveLog, WorkflowNodeExecutionOffload

    session = db_session_with_containers
    tenant_id = str(uuid4())
    app_id = str(uuid4())
    run_id = str(uuid4())
    node_execution_id = str(uuid4())
    existing_offload_id = str(uuid4())
    archived_offload_id = str(uuid4())

    archive_log = WorkflowArchiveLog(
        tenant_id=tenant_id,
        app_id=app_id,
        workflow_id=str(uuid4()),
        workflow_run_id=run_id,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=str(uuid4()),
        log_id=None,
        log_created_at=None,
        log_created_from=None,
        run_version="1.0.0",
        run_status=WorkflowExecutionStatus.SUCCEEDED,
        run_triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        run_error=None,
        run_elapsed_time=0.0,
        run_total_tokens=0,
        run_total_steps=0,
        run_created_at=datetime(2024, 1, 1, 12, 0, 0),
        run_finished_at=None,
        run_exceptions_count=0,
        trigger_metadata=None,
    )
    session.add(archive_log)

    existing_offload = WorkflowNodeExecutionOffload(
        tenant_id=tenant_id,
        app_id=app_id,
        node_execution_id=node_execution_id,
        type_=ExecutionOffLoadType.INPUTS,
        file_id=str(uuid4()),
    )
    existing_offload.id = existing_offload_id
    session.add(existing_offload)
    session.commit()

    manifest = {
        "schema_version": "1.0",
        "tables": {
            "workflow_runs": {"row_count": 1},
            "workflow_node_execution_offload": {"row_count": 1},
        },
    }
    tables_data = {
        "workflow_runs": [
            {
                "id": run_id,
                "tenant_id": tenant_id,
                "app_id": app_id,
                "workflow_id": archive_log.workflow_id,
                "type": "workflow",
                "triggered_from": "app-run",
                "version": "1.0.0",
                "status": "succeeded",
                "created_by_role": "account",
                "created_by": archive_log.created_by,
            }
        ],
        # Conflicts with the seeded offload on the (node_execution_id, type)
        # unique key under a DIFFERENT id — must raise, not skip.
        "workflow_node_execution_offload": [
            {
                "id": archived_offload_id,
                "tenant_id": tenant_id,
                "app_id": app_id,
                "node_execution_id": node_execution_id,
                "type": ExecutionOffLoadType.INPUTS.value,
                "file_id": str(uuid4()),
            }
        ],
    }
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        zip_file.writestr("manifest.json", json.dumps(manifest))
        for table_name, records in tables_data.items():
            zip_file.writestr(f"{table_name}.jsonl", "\n".join(json.dumps(record) for record in records))
    archive_data = zip_buffer.getvalue()

    restore = WorkflowRunRestore()
    session_maker = sessionmaker(bind=session.get_bind(), expire_on_commit=False)
    with patch(
        "services.retention.workflow_run.restore_archived_workflow_run.get_archive_storage",
        return_value=_FakeArchiveStorage(archive_data),
    ):
        result = restore._restore_from_run(archive_log, session_maker=session_maker)

    assert result.success is False
    assert result.error is not None
    assert "duplicate" in result.error.lower()
    # workflow_runs was inserted before the offload conflict, so its absence
    # below proves the earlier write rolled back.
    assert result.restored_counts.get("workflow_runs") == 1
    assert "workflow_node_execution_offload" not in result.restored_counts

    session.expire_all()
    assert session.scalar(select(WorkflowRun).where(WorkflowRun.id == run_id)) is None
    assert (
        session.scalar(
            select(WorkflowNodeExecutionOffload).where(WorkflowNodeExecutionOffload.id == archived_offload_id)
        )
        is None
    )
    persisted_offload = session.scalar(
        select(WorkflowNodeExecutionOffload).where(WorkflowNodeExecutionOffload.id == existing_offload_id)
    )
    assert persisted_offload is not None
    assert persisted_offload.node_execution_id == node_execution_id
    assert persisted_offload.type_ == ExecutionOffLoadType.INPUTS
    assert session.scalar(select(WorkflowArchiveLog).where(WorkflowArchiveLog.workflow_run_id == run_id)) is not None
