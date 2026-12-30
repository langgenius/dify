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
    from adapters.app_runner.grpc_client import resume_approval

    router, scheduler = build_runner_routes(session_factory)

    def send(endpoint: str, settled: frozenset[str]) -> None:
        """Send only the matching settled form to its resolved endpoint."""
        resume_approval(
            endpoint=endpoint,
            key=dify_config.INNER_API_KEY or "",
            checkpoint=storage.load(target.checkpoint_key),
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

    target.dispatch(form_ids, router=router, scheduler=scheduler, send=send, retryable=retryable)
