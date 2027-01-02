"""Fences around detached native and temporary child workspace allocation."""

import logging
from collections.abc import Callable, Generator
from contextlib import contextmanager

from dify_agent.protocol import (
    CreateExecutionBindingRequest,
    CreateExecutionBindingResponse,
    DestroyExecutionBindingRequest,
)
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from libs.datetime_utils import naive_utc_now
from models.agent import AgentWorkspaceBinding
from repositories.agent_calls.repository import (
    _call,
    _effective_call_deadline,
    _require_active,
    _require_claim,
    _require_dispatch,
    _workflow_root_is_active,
)
from services.agent.workspace_service import PreparedBinding
from services.agent_calls.contracts import AgentCallError, CallStatus, DispatchInput
from services.agent_calls.native_execution import NativeChildUnavailableError

logger = logging.getLogger(__name__)


def lock_live_dispatch(session: Session, attempt: DispatchInput) -> None:
    """Lock the admitted owner chain in dispatch order before attaching an allocation.

    The caller owns a short transaction. A stop, lease expiry, claimed successor
    or changed target during allocation disqualifies this permit for staging.
    """
    permit = attempt.permit
    if not _workflow_root_is_active(session, attempt.scope, lock=True):
        raise NativeChildUnavailableError("parent_not_active")
    try:
        parent, call, context = _call(session, attempt.scope, permit.call_id, lock=True)
        now = naive_utc_now()
        _require_active(parent, now)
        _require_dispatch(call, permit.dispatch_token)
        _require_claim(call, context)
    except AgentCallError as exc:
        raise NativeChildUnavailableError("dispatch_not_active") from exc
    if (
        context is None
        or context.id != permit.context_id
        or context.generation != attempt.context_generation
        or context.snapshot_id != permit.snapshot_id
        or call.snapshot_id != permit.snapshot_id
        or call.target_kind != permit.target.kind
        or call.target_id != permit.target.id
        or call.execution_ref is not None
        or call.status != CallStatus.DISPATCHING
        or call.stop_requested_at is not None
        or call.terminal_at is not None
        or now >= _effective_call_deadline(parent, call)
        or (call.dispatch_lease_until is not None and now >= call.dispatch_lease_until)
    ):
        raise NativeChildUnavailableError("dispatch_not_active")


@contextmanager
def allocate_child_binding(
    plan: PreparedBinding,
    sessions: sessionmaker[Session],
    allocate: Callable[[CreateExecutionBindingRequest], CreateExecutionBindingResponse],
    destroy: Callable[[DestroyExecutionBindingRequest], None],
) -> Generator[CreateExecutionBindingResponse]:
    """Allocate with no open owner session. The caller must commit the staged binding before returning.

    On failure, reclaim only a confirmed uncommitted binding, preserving any reused
    Workspace. An uncertain commit or cleanup error must not mask the original failure.
    """
    allocation = allocate(plan.request())
    try:
        yield allocation
    except Exception:
        try:
            with sessions() as session:
                recorded = session.scalar(
                    select(AgentWorkspaceBinding.id).where(
                        AgentWorkspaceBinding.id == plan.binding_id,
                        AgentWorkspaceBinding.tenant_id == plan.scope.tenant_id,
                    )
                )
            if recorded is None:
                new_workspace = plan.target.existing_workspace_ref is None
                destroy(
                    DestroyExecutionBindingRequest(
                        binding_ref=allocation.binding_ref,
                        workspace_ref=allocation.workspace_ref if new_workspace else None,
                        destroy_workspace=new_workspace,
                    )
                )
        except Exception:
            logger.warning(
                "Agent Call allocation cleanup could not be confirmed", extra={"binding_id": plan.binding_id}
            )
        raise
