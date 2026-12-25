"""Bind one private API launch reference to its actual native runner."""

from datetime import datetime
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from models.agent_call import AgentCall, AgentCallParentRun
from models.workflow import WorkflowRun
from repositories.agent_calls.repository import _scope_from_row
from services.agent_calls.contracts import CallNotFoundError, CallStatus, ParentScope, TargetKind
from services.agent_calls.scheduling import LOCAL_TARGETS, CallWork


def agent_call_launch_id(*parts: str) -> str:
    """Use a deterministic, surface-separated UUID for the same accepted API invocation."""
    return str(uuid5(NAMESPACE_URL, "dify:agent-call:" + ":".join(parts)))


def agent_app_call_root_id(app_id: str, message_id: str) -> str:
    """Resolve the durable Agent Call root for an Agent App message."""
    return agent_call_launch_id("app", app_id, message_id)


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

    def get_native_work(self, call_id: str) -> CallWork | None:
        """Recover local Call work from the exact durable owner."""
        return self._get_work(call_id, LOCAL_TARGETS)

    def get_external_work(self, call_id: str) -> CallWork | None:
        """Recover only External work for the External Call task."""
        return self._get_work(call_id, frozenset({TargetKind.EXTERNAL}))

    def _get_work(self, call_id: str, kinds: frozenset[TargetKind]) -> CallWork | None:
        """Resolve stored authorizations independently of broker payloads."""
        with self._sessions() as session:
            row = session.execute(
                select(
                    AgentCallParentRun,
                    AgentCall.status,
                    AgentCall.dispatch_token,
                    AgentCall.execution_ref,
                    AgentCall.target_kind,
                    AgentCall.deadline_at,
                    AgentCall.stop_requested_at,
                )
                .join(AgentCall, AgentCall.parent_run_id == AgentCallParentRun.id)
                .where(
                    AgentCall.id == call_id,
                    AgentCall.target_kind.in_(tuple(kind.value for kind in kinds)),
                    AgentCall.tenant_id == AgentCallParentRun.tenant_id,
                    AgentCall.root_run_id == AgentCallParentRun.root_run_id,
                )
            ).one_or_none()
            if row is None:
                return None
            parent, status, token, execution_ref, target_kind, deadline_at, stop_requested_at = row
            return CallWork(
                _scope_from_row(parent),
                CallStatus(status),
                token,
                execution_ref,
                TargetKind(target_kind),
                min(parent.deadline_at, deadline_at) if deadline_at is not None else parent.deadline_at,
                stop_requested_at,
            )

    def get_child_parent(self, call_id: str, native_run_id: str) -> ParentScope | None:
        """Resolve the nested Parent for a confirmed native checkpoint."""
        canonical = str(UUID(native_run_id))
        with self._sessions() as session:
            parent = session.scalar(
                select(AgentCallParentRun)
                .join(AgentCall, AgentCall.id == AgentCallParentRun.parent_call_id)
                .where(
                    AgentCallParentRun.id == call_id,
                    AgentCallParentRun.parent_call_id == call_id,
                    AgentCall.tenant_id == AgentCallParentRun.tenant_id,
                    AgentCall.root_run_id == AgentCallParentRun.root_run_id,
                    AgentCall.target_id == AgentCallParentRun.parent_agent_id,
                    AgentCall.execution_ref == native_run_id,
                    or_(AgentCallParentRun.native_run_id == canonical, AgentCallParentRun.native_run_id.is_(None)),
                )
            )
            return _scope_from_row(parent) if parent is not None else None
