"""Standalone Application calls for authorized Service API workflows."""

from collections.abc import Generator
from typing import Any

from dify_app_proto.application.v1 import application_pb2 as pb

from configs import dify_config
from core.app.router.local import resolve_endpoint
from core.app.runner.application import blocking_response, render_events
from core.app.runner.runtime import runner_application
from core.app.scheduler.local import require_serving_epoch
from models.workflow import WorkflowRun


def dispatch(request: pb.InvokeRequest, *, streaming: bool) -> dict[str, Any] | Generator[dict[str, Any] | str]:
    """Invoke once after API policy checks. Keep the channel open for exactly the stream's lifetime."""
    endpoint, key = resolve_endpoint(), dify_config.INNER_API_KEY or ""

    def stream() -> Generator[dict[str, Any] | str]:
        with runner_application(endpoint, key) as application:
            yield from render_events(application.invoke_stream(request))

    if streaming:
        return stream()
    with runner_application(endpoint, key) as application:
        return blocking_response(application.invoke(request))


def stop_remote(run: WorkflowRun) -> bool:
    """Stop only the authorized active attempt; reject a replaced task or process."""
    with runner_application(resolve_endpoint(), dify_config.INNER_API_KEY or "") as application:
        epoch = require_serving_epoch(application)
        status = application.get_run_status(pb.GetRunStatusRequest(app_id=run.app_id, run_id=run.id))
        if status.task_id != run.task_id or status.workflow_id != run.workflow_id:
            return False
        return application.stop(pb.StopRequest(app_id=run.app_id, run_id=run.id, expected_runner_epoch=epoch)).accepted


def replay_remote(run: WorkflowRun) -> Generator[dict[str, Any] | str]:
    """Replay a previously authorized CE run without issuing a second invocation."""
    with runner_application(resolve_endpoint(), dify_config.INNER_API_KEY or "") as application:
        status = application.get_run_status(pb.GetRunStatusRequest(app_id=run.app_id, run_id=run.id))
        if status.task_id != run.task_id or status.workflow_id != run.workflow_id:
            raise ValueError("Runner attempt mismatch")
        yield from render_events(
            application.attach_event_stream(pb.AttachStreamRequest(app_id=run.app_id, run_id=run.id))
        )
