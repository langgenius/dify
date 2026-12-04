"""Bind one private API launch reference to its actual native runner."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from models.agent_call import AgentCallParentRun
from models.workflow import WorkflowRun
from repositories.agent_calls.repository import _scope_from_row
from services.agent_calls.contracts import CallNotFoundError, ParentScope


class AgentCallRuntimeRegistration:
    """Resolve a Parent only after the adapter verifies its launch capability."""

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def find_deadline(self, launch_id: str) -> datetime | None:
        """Preserve the original admission deadline across a keyed launch retry."""
        with self._sessions() as session:
            return session.scalar(select(AgentCallParentRun.deadline_at).where(AgentCallParentRun.id == launch_id))

    def workflow_started_at(self, *, tenant_id: str, app_id: str, workflow_run_id: str) -> datetime | None:
        """Resolve the actual root run's creation time for its existing time bound."""
        with self._sessions() as session:
            return session.scalar(
                select(WorkflowRun.created_at).where(
                    WorkflowRun.id == workflow_run_id,
                    WorkflowRun.tenant_id == tenant_id,
                    WorkflowRun.app_id == app_id,
                )
            )

    def bind_native_run(self, launch_id: str, native_run_id: str) -> ParentScope:
        """Claim the launch for the first trusted native run and reject substitutions."""
        try:
            with self._sessions.begin() as session:
                parent = session.scalar(
                    select(AgentCallParentRun).where(AgentCallParentRun.id == launch_id).with_for_update()
                )
                if parent is None or parent.native_run_id not in (None, native_run_id):
                    raise CallNotFoundError("parent_unavailable")
                if parent.native_run_id is None:
                    parent.native_run_id = native_run_id
                return _scope_from_row(parent)
        except IntegrityError as exc:
            raise CallNotFoundError("parent_unavailable") from exc
