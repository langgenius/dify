"""Isolated node requests have no WorkflowRun. Only Agent previews have a persisted caller."""

import json
import time
from uuid import uuid4

from dify_app_proto.application.v1 import application_pb2 as pb
from dify_runner_core.constants import DEFAULT_ENVIRONMENT_ID, RunnerInvokeFrom, RuntimeExecutionMode

from core.app.entities.app_invoke_entities import UserFrom
from graphon.entities import WorkflowNodeExecution
from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionMetadataKey, WorkflowNodeExecutionStatus
from libs.datetime_utils import naive_utc_now

from .remote_application import RemoteApplication
from .requests import _encode_inputs_json


def run_preview(request: pb.InvokeRequest, execution: WorkflowNodeExecution) -> WorkflowNodeExecution:
    start = time.perf_counter()
    terminal = None
    result = None
    for event in RemoteApplication().invoke_stream(request):
        if event.HasField("node_finished") and event.node_finished.node_id == execution.node_id:
            result = event.node_finished
        elif event.HasField("workflow_finished"):
            terminal = event.workflow_finished
    if terminal is None:
        raise ValueError("Preview ended without a workflow result")
    execution.elapsed_time = time.perf_counter() - start
    if (
        result is None
        and terminal.status == "succeeded"
        and (wait := json.loads(terminal.outputs_json or "{}")).get("external_wait")
    ):
        execution.status = WorkflowNodeExecutionStatus.PAUSED
        execution.process_data = {"external_invocation_id": wait["invocation_id"]}
        execution.metadata = {WorkflowNodeExecutionMetadataKey.AGENT_LOG: wait}
        return execution
    execution.finished_at = naive_utc_now()
    if result is None:
        execution.status = WorkflowNodeExecutionStatus.FAILED
        execution.error = terminal.error or "Runner returned no node result"
        return execution
    execution.inputs = json.loads(result.inputs_json or "{}")
    execution.outputs = json.loads(result.outputs_json or "{}")
    execution.process_data = json.loads(result.process_data_json or "{}")
    execution.metadata = json.loads(result.execution_metadata_json or "{}")
    execution.status = WorkflowNodeExecutionStatus(result.status.lower())
    execution.error = result.error or None
    return execution


def run_free_node(tenant_id: str, user_id: str, node_id: str, data: dict, inputs: dict) -> WorkflowNodeExecution:
    from extensions.ext_redis import redis_client
    from repositories.preview_runtime import free_key

    if data.get("type") not in (BuiltinNodeTypes.PARAMETER_EXTRACTOR, BuiltinNodeTypes.QUESTION_CLASSIFIER):
        raise ValueError("Unsupported free node type")
    uid = str(uuid4())
    request = pb.InvokeRequest(
        app_id=uid,
        revision_id=uid,
        run_id=uid,
        execution_mode=RuntimeExecutionMode.SINGLE_STEP,
        actor=pb.ActorContext(
            tenant_id=tenant_id,
            environment_id=DEFAULT_ENVIRONMENT_ID,
            user_id=user_id,
            user_from=UserFrom.ACCOUNT,
            invoke_from=RunnerInvokeFrom.FREE_NODE,
        ),
        target_node_id=node_id,
        detail_view=True,
        inputs_json=_encode_inputs_json(inputs),
    )
    execution = WorkflowNodeExecution(
        id=uid,
        workflow_id="",
        index=1,
        node_id=node_id,
        node_type=data["type"],
        title=data.get("title", ""),
        created_at=naive_utc_now(),
    )
    key = free_key(tenant_id, uid)
    # The Host resolves only server-created configurations. Query values travel in the request.
    payload = _encode_inputs_json({"actor": user_id, "node": {"id": node_id, "data": data}})
    if not redis_client.set(key, payload, ex=300, nx=True):
        raise ValueError("Free node identity already in use")
    try:
        return run_preview(request, execution)
    finally:
        redis_client.delete(key)
