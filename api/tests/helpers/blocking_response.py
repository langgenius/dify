"""Workflow request builders and response conversion."""

from __future__ import annotations

import json

from dify_app_proto.application.v1 import application_pb2 as pb

from core.app.entities.task_entities import (
    WorkflowAppBlockingResponse,
    WorkflowAppPausedBlockingResponse,
)
from services.app_runtime.events import (
    run_state,
)


def invoke_response(response: WorkflowAppBlockingResponse | WorkflowAppPausedBlockingResponse) -> pb.InvokeResponse:
    """Preserve task identity, timing, explicit empty outputs and the complete pause payload."""
    data = response.data
    result = pb.InvokeResponse(
        run_id=response.workflow_run_id,
        task_id=response.task_id,
        workflow_id=data.workflow_id,
        status=data.status.name,
        state=run_state(data.status),
        error=data.error or "",
        elapsed_time=data.elapsed_time,
        total_tokens=data.total_tokens,
        total_steps=data.total_steps,
        created_at=data.created_at,
        finished_at=data.finished_at,
    )
    if data.outputs is not None:
        result.outputs_json = json.dumps(data.outputs, ensure_ascii=False, allow_nan=False).encode()
    if isinstance(response, WorkflowAppPausedBlockingResponse):
        result.paused_nodes.extend(response.data.paused_nodes)
        for reason in response.data.reasons:
            result.pause_reasons.add(
                pause_type=reason.get("type") or reason.get("TYPE") or "",
                node_id=reason.get("node_id") or "",
                expire_at_unix=reason.get("expiration_time") or 0,
                payload_json=json.dumps(reason, ensure_ascii=False, allow_nan=False).encode(),
            )
    return result
