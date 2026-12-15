"""The gray image supports both sides of the External Agent migration."""

from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session, sessionmaker

from enums.creator import CreatorUserRole
from graphon.enums import WorkflowExecutionStatus
from libs.datetime_utils import naive_utc_now
from models.base import TypeBase
from models.enums import ConversationFromSource, WorkflowRunTriggeredFrom
from models.external_agent import ExternalAgentFileLease
from models.model import AppMode
from models.workflow import WorkflowRun, WorkflowType
from repositories.log_deletion import delete_conversations_batch_in_session
from repositories.log_deletion.gray_schema import external_agent_tables_available
from services.file_adapters import build_log_deletion_file_reclaimer
from tests.helpers.unit.model_factories import make_conversation, make_message, make_upload_file


def test_gray_chatflow_cascade_without_external_agent_tables(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Delete the conversation, exclusive run and unowned upload on the 1.20 schema."""
    tenant_id, app_id, owner_id = str(uuid4()), str(uuid4()), str(uuid4())
    conversation = make_conversation(
        conversation_id=None, app_id=app_id, mode=AppMode.ADVANCED_CHAT, from_source=ConversationFromSource.API
    )
    run = WorkflowRun(
        tenant_id=tenant_id,
        app_id=app_id,
        workflow_id=str(uuid4()),
        type=WorkflowType.CHAT,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version="1",
        status=WorkflowExecutionStatus.SUCCEEDED,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=owner_id,
    )
    upload = make_upload_file(tenant_id=tenant_id, created_by=owner_id)
    with sqlite_session_factory.begin() as session:
        session.add_all([conversation, run, upload])
        session.flush()
        conversation_id, run_id, upload_id = conversation.id, run.id, upload.id
        session.add(
            make_message(
                message_id=None,
                app_id=app_id,
                conversation_id=conversation_id,
                workflow_run_id=run_id,
                from_source=ConversationFromSource.API,
                query="hello",
                message=[],
                answer="world",
            )
        )

    with sqlite_session_factory.begin() as session:
        connection = session.connection()
        for name, table in TypeBase.metadata.tables.items():
            if name.startswith("external_agent_") or name == "external_workflow_budgets":
                table.drop(connection)
        connection.exec_driver_sql("ALTER TABLE workflow_runs DROP COLUMN connection_context")
        connection.exec_driver_sql("ALTER TABLE agents DROP COLUMN difyctl_pat_id")
        connection.exec_driver_sql("ALTER TABLE agents DROP COLUMN difyctl_pat_encrypted")
        connection.exec_driver_sql("ALTER TABLE workflow_agent_node_bindings DROP COLUMN external_job_config")
        with patch("repositories.log_deletion.gray_schema.inspect", wraps=inspect) as schema_probe:
            result = delete_conversations_batch_in_session(
                session,
                tenant_id=tenant_id,
                app_id=app_id,
                conversation_ids=[conversation_id],
                upper_bound=naive_utc_now() + timedelta(minutes=1),
            )
            schema_probe.assert_called_once_with(connection)
        assert result.deleted_conversations == result.deleted_messages == 1
        assert session.scalar(select(WorkflowRun.id).where(WorkflowRun.id == run_id)) is None

    reclaimer = build_log_deletion_file_reclaimer(session_factory=sqlite_session_factory)
    reclaimed = reclaimer.delete_unreferenced_files(
        tenant_id=tenant_id, file_ids=[upload_id], delete_blob=lambda _key: None
    )
    assert reclaimed == (upload_id,)


def test_partial_external_agent_migration_stops_cleanup(sqlite_session: Session) -> None:
    """A prior successful check must not hide a missing lease table in a later transaction."""
    assert external_agent_tables_available(sqlite_session)
    sqlite_session.commit()
    TypeBase.metadata.tables[ExternalAgentFileLease.__tablename__].drop(sqlite_session.connection())
    with pytest.raises(RuntimeError, match="external_agent_file_leases"):
        external_agent_tables_available(sqlite_session)


def test_gray_reclaimer_preserves_only_same_tenant_leases(sqlite_session_factory: sessionmaker[Session]) -> None:
    """Keep the original lease semantics once External Agent is installed."""
    tenant_id, owner_id = str(uuid4()), str(uuid4())
    with sqlite_session_factory.begin() as session:
        files = [make_upload_file(tenant_id=tenant_id, created_by=owner_id, key=str(uuid4())) for _ in range(2)]
        session.add_all(files)
        protected_id, other_id = (file.id for file in files)
        for file_id, lease_tenant in ((protected_id, tenant_id), (other_id, str(uuid4()))):
            session.add(
                ExternalAgentFileLease(
                    id=str(uuid4()),
                    tenant_id=lease_tenant,
                    file_id=file_id,
                    owner_id=owner_id,
                    purpose="input",
                    write_state="committed",
                    expires_at=naive_utc_now() + timedelta(hours=1),
                )
            )

    reclaimer = build_log_deletion_file_reclaimer(session_factory=sqlite_session_factory)
    reclaimed = reclaimer.delete_unreferenced_files(
        tenant_id=tenant_id, file_ids=[protected_id, other_id], delete_blob=lambda _key: None
    )
    assert reclaimed == (other_id,)
