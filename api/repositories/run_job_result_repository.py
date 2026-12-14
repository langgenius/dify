"""Read stored app run results and pending human input forms for run jobs."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from types import MappingProxyType
from typing import Final

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from core.app.entities.task_entities import HumanInputRequiredResponse
from core.workflow.human_input_policy import HumanInputSurface
from factories.file_url_factory import re_sign_file_urls
from graphon.enums import WorkflowExecutionStatus
from libs.stream import close_stream
from models.enums import MessageStatus
from models.model import AppMode, Message
from repositories.tools.provider_repository import ToolProviderRepository
from repositories.workflow.factory import WorkflowRepositoryFactory
from services.run_job import RUN_STATUS_TO_JOB_STATUS, JobStatus, MessageResult, RunResult, pending_form
from services.workflow_event_snapshot_service import build_workflow_event_stream

PENDING_FORM_IDLE_TIMEOUT_SECONDS: Final = 2

STORED_STATUS_TO_JOB_STATUS: Final[Mapping[WorkflowExecutionStatus, JobStatus]] = MappingProxyType(
    {
        **RUN_STATUS_TO_JOB_STATUS,
        WorkflowExecutionStatus.RUNNING: JobStatus.RUNNING,
        WorkflowExecutionStatus.PAUSED: JobStatus.PAUSED,
    }
)


def _answer_saved(status: MessageStatus, latency: float) -> bool:
    """Report whether core finished writing a chatflow message's answer.

    Core creates a message with latency 0 and writes the latency only when it saves the answer
    (AdvancedChatAppGenerateTaskPipeline._save_message); a save at a pause marks the message PAUSED until the resumed
    run saves it again; a failed run marks it ERROR with its error and no answer to save.
    Postcondition: true for ERROR, and for NORMAL with a positive latency; false otherwise.
    """
    if status is MessageStatus.ERROR:
        return True
    if status is not MessageStatus.NORMAL:
        return False
    return latency > 0


class SQLAlchemyRunResultReader:
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        """Create the reader.

        Precondition: session_factory opens sessions on the application database.
        Postcondition: no session is held.
        """
        self._session_factory = session_factory
        self._runs = WorkflowRepositoryFactory.create_api_workflow_run_repository(session_factory)

    def run(self, *, tenant_id: str, run_id: str) -> RunResult | None:
        """Read the stored result of a run from its row alone.

        Postcondition: the run's job status, outputs and error; for a running run its created_at (core writes the row
        when the run starts); for a final run its finished_at (core writes it with the final status). None when the
        run is not stored for the tenant or its stored status has no job status. One query.
        """
        row = self._runs.get_workflow_run_by_id_and_tenant_id(tenant_id=tenant_id, run_id=run_id)
        if row is None:
            return None
        status = STORED_STATUS_TO_JOB_STATUS.get(row.status)
        if status is None:
            return None
        started_at = row.created_at if status is JobStatus.RUNNING else None
        finished_at = row.finished_at if status.is_final else None
        return RunResult(
            status=status, outputs=row.outputs_dict, error=row.error, started_at=started_at, finished_at=finished_at
        )

    def running_since(self, *, run_id: str, started_at: datetime) -> datetime | None:
        """Read when a running run started or last resumed.

        Precondition: the run is running and started at started_at.
        Postcondition: started_at when the run has no pause row; the pause row's resumed_at when it has one (core keeps
        a run's latest pause row until the resumed run ends, and its time limit restarts at the resume); None for a
        pause row not marked resumed, as the time is then not known. One query.
        """
        pause = self._runs.get_workflow_pause(run_id)
        if pause is None:
            return started_at
        return pause.resumed_at

    def message(self, *, app_id: str, message_id: str) -> MessageResult | None:
        """Read a message by its id.

        Precondition: ownership of the message was proven by the job that points at it.
        Postcondition: the message, with its answer's file links re-signed; None when no message has that id in the
        app. The session is closed.
        """
        return self._message_where(Message.app_id == app_id, Message.id == message_id)

    def message_of_run(self, *, app_id: str, run_id: str) -> MessageResult | None:
        """Read the chatflow message a run answers.

        Precondition: ownership of the run was proven by the job that points at it.
        Postcondition: the message core linked to the run when the run started, as message does; None when there is
        none.
        """
        return self._message_where(Message.app_id == app_id, Message.workflow_run_id == run_id)

    def _message_where(self, *conditions: sa.ColumnElement[bool]) -> MessageResult | None:
        """Postcondition: the first message matching conditions, or None; the session is closed."""
        stmt = sa.select(
            Message.id,
            Message.conversation_id,
            Message.answer,
            Message.status,
            Message.provider_response_latency,
        ).where(*conditions)
        with self._session_factory() as session:
            row = session.execute(stmt.limit(1)).one_or_none()
        if row is None:
            return None
        return MessageResult(
            message_id=row.id,
            conversation_id=row.conversation_id,
            answer=re_sign_file_urls(row.answer),
            saved=_answer_saved(row.status, row.provider_response_latency),
        )

    def pending_form(
        self, *, tenant_id: str, app_id: str, run_id: str, mode: AppMode
    ) -> HumanInputRequiredResponse | None:
        """Read the human input form a paused run waits on.

        Precondition: the run is paused; mode is a graph mode.
        Postcondition: the last human_input_required event of the run's snapshot, or None when the run is absent or
        no longer paused, or no form is pending. The snapshot stream is closed.
        """
        row = self._runs.get_workflow_run_by_id_and_tenant_id(tenant_id=tenant_id, run_id=run_id)
        if row is None:
            return None
        if row.status is not WorkflowExecutionStatus.PAUSED:
            return None
        source = build_workflow_event_stream(
            tool_providers=ToolProviderRepository(self._session_factory),
            app_mode=mode,
            workflow_run=row,
            tenant_id=tenant_id,
            app_id=app_id,
            session_maker=self._session_factory,
            human_input_surface=HumanInputSurface.OPENAPI,
            close_on_pause=True,
            idle_timeout=PENDING_FORM_IDLE_TIMEOUT_SECONDS,
        )
        try:
            return pending_form(source)
        finally:
            close_stream(source)
