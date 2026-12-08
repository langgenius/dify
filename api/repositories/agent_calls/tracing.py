"""Bind a Call to its root capture snapshot and record once-per-execution usage."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from urllib.parse import urlsplit
from uuid import UUID, uuid5

from dify_agent.layers.execution_context import ApplicationTracingContext
from dify_agent.protocol.schemas import AgentRunUsage
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from models.agent_call import AgentCall, AgentCallExecutionUsage, AgentCallParentRun
from models.application_trace import ApplicationTraceInvocation, ApplicationTraceRun
from models.model import App
from repositories.app.tracing_config_repository import trace_settings_from_column
from services.agent_calls.contracts import DispatchInput, ParentScope, ParentSurface, TargetKind
from services.agent_calls.trace_facts import AgentCallTraceLink, AgentCallUsageView

from .repository import _call, _parent


@dataclass(frozen=True, slots=True)
class BoundCallTrace:
    run_id: str
    parent_invocation_id: str
    started_at: datetime


@dataclass(frozen=True, slots=True)
class AcceptedCallTrace:
    link: AgentCallTraceLink
    root_app_id: str
    root_agent_id: str | None


def _uuid(value: str | None) -> str | None:
    try:
        return str(UUID(value)) if value else None
    except ValueError:
        return None


def usage_id(tenant_id: str, kind: TargetKind, execution_id: str) -> str:
    """Identify an execution without turning its private runtime key into a download address."""
    return sha256(f"{tenant_id}:{kind.value}:{execution_id}".encode()).hexdigest()


class AgentCallTraceRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def bind_parent(self, scope: ParentScope, context: ApplicationTracingContext | None) -> None:
        """Freeze a real Parent's first trace policy and verify its issued runtime invocation."""
        with self._sessions.begin() as session:
            parent = _parent(session, scope, lock=True)
            if parent.trace_capture_agent is not None:
                return
            if parent.parent_call_id is not None:
                original = session.scalar(
                    select(AgentCallParentRun)
                    .join(AgentCall, AgentCall.parent_run_id == AgentCallParentRun.id)
                    .where(
                        AgentCall.id == parent.parent_call_id,
                        AgentCall.target_kind == TargetKind.DIFY.value,
                        AgentCall.target_id == parent.parent_agent_id,
                        AgentCall.tenant_id == parent.tenant_id,
                        AgentCall.root_run_id == parent.root_run_id,
                        AgentCallParentRun.tenant_id == parent.tenant_id,
                        AgentCallParentRun.root_run_id == parent.root_run_id,
                    )
                )
                parent.trace_capture_agent = original is not None and original.trace_capture_agent is True
                parent.trace_capture_content = original is not None and original.trace_capture_content is True
                if original is not None and original.trace_run_id is not None:
                    self._bind_context(session, parent, context, original.trace_run_id)
                return

            source_kind = "message" if scope.surface == ParentSurface.AGENT_APP else "workflow"
            source_id = parent.source_message_id if scope.surface == ParentSurface.AGENT_APP else parent.workflow_run_id
            run = (
                session.scalar(
                    select(ApplicationTraceRun).where(
                        ApplicationTraceRun.tenant_id == parent.tenant_id,
                        ApplicationTraceRun.app_id == parent.app_id,
                        ApplicationTraceRun.source_kind == source_kind,
                        ApplicationTraceRun.source_id == source_id,
                    )
                )
                if source_id is not None
                else None
            )
            if run is not None:
                parent.trace_capture_agent = (
                    run.call_capture_enabled if run.call_capture_enabled is not None else run.capture_agent
                )
                parent.trace_capture_content = (
                    run.call_capture_content if run.call_capture_content is not None else run.capture_content
                )
                self._bind_context(session, parent, context, run.id)
            else:
                app = session.scalar(select(App).where(App.tenant_id == parent.tenant_id, App.id == parent.app_id))
                policy = trace_settings_from_column(app.tracing if app is not None else None)
                parent.trace_capture_agent = policy.enabled and policy.capture_agent
                parent.trace_capture_content = parent.trace_capture_agent and policy.capture_content

    @staticmethod
    def _bind_context(
        session: Session, parent: AgentCallParentRun, context: ApplicationTracingContext | None, run_id: str
    ) -> None:
        if context is None or str(context.run_id) != run_id:
            return
        invocation = session.scalar(
            select(ApplicationTraceInvocation).where(
                ApplicationTraceInvocation.id == str(context.invocation_id),
                ApplicationTraceInvocation.run_id == run_id,
                ApplicationTraceInvocation.agent_id == parent.parent_agent_id,
                ApplicationTraceInvocation.span_id == context.parent_span_id,
                ApplicationTraceInvocation.agent_call_id == parent.parent_call_id,
            )
        )
        if invocation is not None:
            parent.trace_run_id = run_id
            parent.trace_invocation_id = invocation.id

    def bound(self, attempt: DispatchInput) -> BoundCallTrace | None:
        """Read correlation only after matching the exact Call permit and persisted Parent."""
        with self._sessions() as session:
            parent, call, _ = _call(session, attempt.scope, attempt.permit.call_id, lock=False)
            if (
                call.dispatch_token != attempt.permit.dispatch_token
                or not parent.trace_capture_agent
                or parent.trace_run_id is None
                or parent.trace_invocation_id is None
            ):
                return None
            return BoundCallTrace(parent.trace_run_id, parent.trace_invocation_id, call.created_at)

    def record_native_usage(self, attempt: DispatchInput, native_run_id: str, usage: AgentRunUsage | None) -> None:
        """Record the first authoritative usage for the accepted native execution, with no metering side effect."""
        canonical = _uuid(native_run_id)
        if (
            canonical is None
            or usage is None
            or min(usage.prompt_tokens, usage.completion_tokens, usage.total_tokens) < 0
        ):
            return
        with self._sessions.begin() as session:
            _, call, _ = _call(session, attempt.scope, attempt.permit.call_id, lock=True)
            if (
                call.dispatch_token != attempt.permit.dispatch_token
                or call.target_kind not in (TargetKind.DIFY, TargetKind.TEMPORARY)
                or _uuid(call.execution_ref) != canonical
                or session.get(AgentCallExecutionUsage, (call.tenant_id, canonical)) is not None
            ):
                return
            cost = _known_cost(usage)
            try:
                with session.begin_nested():
                    session.add(
                        AgentCallExecutionUsage(
                            tenant_id=call.tenant_id,
                            execution_id=canonical,
                            call_id=call.id,
                            prompt_tokens=usage.prompt_tokens,
                            completion_tokens=usage.completion_tokens,
                            total_tokens=usage.total_tokens,
                            cost=cost,
                            currency=usage.currency if cost is not None else None,
                        )
                    )
                    session.flush()
            except IntegrityError:
                return

    def execution_key(self, scope: ParentScope, call_id: str) -> str | None:
        """Resolve one verified execution identity without treating a missing receipt as a run."""
        with self._sessions() as session:
            _, call, _ = _call(session, scope, call_id, lock=False)
            canonical = _uuid(call.execution_ref)
            return usage_id(call.tenant_id, TargetKind(call.target_kind), canonical) if canonical is not None else None

    def native_usage(self, scope: ParentScope, call_id: str) -> AgentCallUsageView | None:
        """Use the same stored observation for both Parent and acknowledged Native asset views."""
        with self._sessions() as session:
            _, call, _ = _call(session, scope, call_id, lock=False)
            canonical = _uuid(call.execution_ref)
            kind = TargetKind(call.target_kind)
            if canonical is None or kind not in (TargetKind.DIFY, TargetKind.TEMPORARY):
                return None
            value = session.get(AgentCallExecutionUsage, (call.tenant_id, canonical))
            if value is None or value.call_id != call.id:
                return None
            return native_usage_view(value, kind)

    def link(self, scope: ParentScope, call_id: str) -> AcceptedCallTrace | None:
        """Expose only the actual accepted span location for this retained Call."""
        with self._sessions() as session:
            parent, _, _ = _call(session, scope, call_id, lock=False)
            if parent.trace_run_id is None:
                return None
            run = session.scalar(
                select(ApplicationTraceRun).where(
                    ApplicationTraceRun.id == parent.trace_run_id,
                    ApplicationTraceRun.tenant_id == scope.tenant_id,
                    ApplicationTraceRun.state == "accepted",
                )
            )
            if run is None:
                return None
            invocation_id = str(uuid5(UUID(run.id), f"agent-call:{call_id}"))
            invocation = session.scalar(
                select(ApplicationTraceInvocation).where(
                    ApplicationTraceInvocation.id == invocation_id,
                    ApplicationTraceInvocation.run_id == run.id,
                    ApplicationTraceInvocation.agent_call_id == call_id,
                    ApplicationTraceInvocation.finalized.is_(True),
                )
            )
            if invocation is None:
                return None
            url = run.span_urls.get(invocation.span_id)
            if not _safe_provider_url(url):
                return None
            assert url is not None
            root_agent_id = None
            if run.source_kind == "message":
                root_agent_id = session.scalar(
                    select(AgentCallParentRun.parent_agent_id).where(
                        AgentCallParentRun.id == scope.root_run_id,
                        AgentCallParentRun.tenant_id == scope.tenant_id,
                        AgentCallParentRun.root_run_id == scope.root_run_id,
                        AgentCallParentRun.app_id == run.app_id,
                        AgentCallParentRun.source_message_id == run.source_id,
                        AgentCallParentRun.parent_call_id.is_(None),
                    )
                )
                if root_agent_id is None:
                    return None
            return AcceptedCallTrace(AgentCallTraceLink(url=url, span_id=invocation.span_id), run.app_id, root_agent_id)


def native_usage_view(fact: AgentCallExecutionUsage, kind: TargetKind) -> AgentCallUsageView:
    """Project a fact after the requested Call or Native target execution is authorized."""
    return AgentCallUsageView(
        usage_id=usage_id(fact.tenant_id, kind, fact.execution_id),
        source=kind,
        total_tokens=fact.total_tokens,
        prompt_tokens=fact.prompt_tokens,
        completion_tokens=fact.completion_tokens,
        cost=fact.cost,
        currency=fact.currency,
    )


def _safe_provider_url(value: str | None) -> bool:
    if not value:
        return False
    try:
        target = urlsplit(value)
        return (
            target.scheme == "https" and bool(target.hostname) and target.username is None and target.password is None
        )
    except ValueError:
        return False


def _known_cost(usage: AgentRunUsage) -> Decimal | None:
    """A default zero on a count-only Native terminal is not a price report."""
    cost = usage.total_price
    if not cost.is_finite() or cost < 0 or not usage.currency or len(usage.currency) > 16:
        return None
    return cost if cost > 0 or usage.prompt_unit_price > 0 or usage.completion_unit_price > 0 else None
