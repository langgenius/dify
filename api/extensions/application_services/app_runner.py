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


def dispatch_approval(
    target: StandaloneApproval, form_ids: frozenset[str], *, session_factory: sessionmaker[Session]
) -> None:
    """After form commit, bind the trusted checkpoint and route; retry only transient transport errors."""
    from sqlalchemy import select

    from adapters.app_runner.grpc_client import _ResumeHeader, resume_approval
    from core.workflow.nodes.human_input.enums import HumanInputFormStatus
    from models.human_input_v2 import HumanInputForm as HumanInputV2Form

    checkpoint_bytes = storage.load(target.checkpoint_key)
    header = _ResumeHeader.model_validate_json(checkpoint_bytes)
    expected = frozenset(header.form_ids) if header.form_ids else frozenset({header.form_id})
    if not expected or not (form_ids & expected):
        raise ValueError("Approval does not match the settled form")
    if len(expected) > 1:
        with session_factory() as session:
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
        effective_form_ids = expected
    else:
        effective_form_ids = form_ids

    router, scheduler = build_runner_routes(session_factory)

    def send(endpoint: str, settled: frozenset[str]) -> None:
        """Send only the matching settled form(s) to its resolved endpoint."""
        resume_approval(
            endpoint=endpoint,
            key=dify_config.INNER_API_KEY or "",
            checkpoint=checkpoint_bytes,
            form_ids=settled,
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

    target.dispatch(effective_form_ids, router=router, scheduler=scheduler, send=send, retryable=retryable)
