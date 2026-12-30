"""Bind route and approval adapters without loading the internal gRPC server."""

import grpc
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from extensions.ext_storage import storage
from services.app_runtime.ports import Router, Scheduler
from services.human_input_v2.resume import StandaloneApproval


def build_runner_routes(session_maker: sessionmaker[Session]) -> tuple[Router, Scheduler]:
    """Bind reconnect and resume lookups to the caller's database and the same route owner."""
    from adapters.app_runner.local_router import LocalRouter
    from adapters.app_runner.local_scheduler import LocalScheduler

    router = LocalRouter(session_factory=session_maker)
    return router, LocalScheduler(router=router)


def dispatch_settled(
    run_id: str, target: StandaloneApproval | None, form_ids: frozenset[str], *, session_factory: sessionmaker[Session]
) -> None:
    """Never transfer a decision to a different checkpoint, including a later pause of the same run."""
    if target is not None and target.run_id == run_id:
        dispatch_approval(target, form_ids, session_factory=session_factory)


def dispatch_approval(
    target: StandaloneApproval, form_ids: frozenset[str], *, session_factory: sessionmaker[Session]
) -> None:
    """After a form commit, reject unrelated decisions and dispatch only a settled checkpoint."""
    _dispatch_checkpoint(target, form_ids, session_factory=session_factory)


def _dispatch_checkpoint(
    target: StandaloneApproval, form_ids: frozenset[str] | None, *, session_factory: sessionmaker[Session]
) -> None:
    """None denotes an external wake. Read the pinned snapshot once and leave incomplete barriers paused."""
    from dify_runner_core.constants import PauseType
    from sqlalchemy import select

    from adapters.app_runner.grpc_client import _ResumeHeader, resume_checkpoint
    from core.workflow.nodes.human_input.enums import HumanInputFormStatus
    from graphon.runtime import RuntimeState
    from models.human_input_v2 import HumanInputForm as HumanInputV2Form
    from repositories.app_runtime.pauses import _external_waits, external_waits_ready
    from repositories.entities.standalone_checkpoint import StandaloneCheckpoint

    checkpoint = StandaloneCheckpoint.model_validate_json(storage.load(target.checkpoint_key))
    header = _ResumeHeader.model_validate(checkpoint, from_attributes=True)
    expected = frozenset(header.form_ids or ([header.form_id] if header.form_id else []))
    if form_ids is not None and not form_ids.intersection(expected):
        raise ValueError("Approval does not match the settled form")
    waits = _external_waits(RuntimeState.from_snapshot(checkpoint.serialized_graph_runtime_state))
    if form_ids is None and not waits:
        return
    with session_factory() as session:
        if not external_waits_ready(
            session,
            waits,
            tenant_id=target.tenant_id,
            app_id=target.app_id,
            run_id=target.run_id,
            user_id=target.end_user_id,
        ):
            return
        if expected:
            settled_ids = frozenset(
                session.scalars(
                    select(HumanInputV2Form.id).where(
                        HumanInputV2Form.tenant_id == target.tenant_id,
                        HumanInputV2Form.app_id == target.app_id,
                        HumanInputV2Form.workflow_run_id == target.run_id,
                        HumanInputV2Form.id.in_(expected),
                        HumanInputV2Form.status.in_((HumanInputFormStatus.SUBMITTED, HumanInputFormStatus.TIMEOUT)),
                    )
                ).all()
            )
            if settled_ids != expected:
                return

    router, scheduler = build_runner_routes(session_factory)

    def send(endpoint: str, _: frozenset[str]) -> None:
        """Request admission for this exact pause. The Host revalidates ownership before claiming."""
        resume_checkpoint(
            endpoint=endpoint,
            key=dify_config.INNER_API_KEY or "",
            header=header,
            pause_type=PauseType.HITL_REQUIRED if expected else PauseType.SCHEDULED_PAUSE,
            tenant_id=target.tenant_id,
            app_id=target.app_id,
            revision_id=target.revision_id,
            run_id=target.run_id,
            pause_id=target.pause_id,
            end_user_id=target.end_user_id,
        )

    def retryable(exc: Exception) -> bool:
        """Classify temporary runner admission failures without exposing the checkpoint."""
        return isinstance(exc, grpc.RpcError) and exc.code() in (
            grpc.StatusCode.UNAVAILABLE,
            grpc.StatusCode.DEADLINE_EXCEEDED,
            grpc.StatusCode.RESOURCE_EXHAUSTED,
        )

    target.dispatch(expected, router=router, scheduler=scheduler, send=send, retryable=retryable)


def dispatch_external_wait(workflow_run_id: str, *, sessions: sessionmaker[Session]) -> None:
    """For a paused run, route a durable wake through the same barrier as the last form submission."""
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from models.workflow import WorkflowRun

    with sessions.begin() as session:
        row = session.scalar(
            select(WorkflowRun)
            .options(selectinload(WorkflowRun.pause))
            .where(WorkflowRun.id == workflow_run_id)
            .with_for_update()
        )
        if not row or row.status != "paused" or row.stop_requested_at:
            return
        target = StandaloneApproval.from_locked_run(row)
    if target is not None:
        _dispatch_checkpoint(target, None, session_factory=sessions)
