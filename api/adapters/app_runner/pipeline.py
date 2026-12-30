"""Translate authorized RAG Pipeline executions into Runner requests."""

from collections.abc import Mapping
from typing import Any
from uuid import uuid4

from dify_app_proto.application.v1 import application_pb2 as pb
from dify_runner_core.constants import DEFAULT_ENVIRONMENT_ID, RunnerInvokeFrom, RuntimeExecutionMode

from core.app.entities.app_invoke_entities import InvokeFrom, RagPipelineGenerateEntity, UserFrom
from models.workflow import Workflow, WorkflowType

from .remote_application import dispatch_remote
from .requests import _encode_inputs_json


def pipeline_request(
    workflow: Workflow,
    *,
    user_id: str,
    node_id: str,
    inputs: Mapping[str, Any],
    context: Mapping[str, Any],
    mode: RuntimeExecutionMode,
    run_id: str = "",
) -> pb.InvokeRequest:
    if (
        workflow.type != WorkflowType.RAG_PIPELINE
        or not node_id
        or (mode == RuntimeExecutionMode.NORMAL) == (workflow.version == Workflow.VERSION_DRAFT)
    ):
        raise ValueError("Invalid pipeline revision or entry point")
    step = mode == RuntimeExecutionMode.SINGLE_STEP
    return pb.InvokeRequest(
        app_id=workflow.app_id,
        revision_id=workflow.id,
        run_id=run_id or str(uuid4()),
        actor=pb.ActorContext(
            tenant_id=workflow.tenant_id,
            environment_id=DEFAULT_ENVIRONMENT_ID,
            user_id=user_id,
            user_from=UserFrom.ACCOUNT,
            invoke_from=RunnerInvokeFrom.PIPELINE,
        ),
        execution_mode=mode,
        root_node_id="" if step else node_id,
        target_node_id=node_id if step else "",
        detail_view=True,
        inputs_json=_encode_inputs_json(inputs),
        extras_json=_encode_inputs_json(context),
    )


def dispatch_pipeline(workflow: Workflow, entity: RagPipelineGenerateEntity, streaming: bool):
    mode = RuntimeExecutionMode.DRAFT if workflow.version == Workflow.VERSION_DRAFT else RuntimeExecutionMode.NORMAL
    container = entity.single_iteration_run or entity.single_loop_run
    if container:
        mode = RuntimeExecutionMode.SINGLE_LOOP if entity.single_loop_run else RuntimeExecutionMode.SINGLE_ITERATION
    if entity.user_from != UserFrom.ACCOUNT:
        raise ValueError("Pipeline execution requires a workspace account")
    request = pipeline_request(
        workflow,
        user_id=entity.user_id,
        node_id=container.node_id if container else entity.start_node_id or "",
        inputs=container.inputs if container else entity.inputs,
        mode=mode,
        run_id=entity.workflow_execution_id,
        context={
            "dataset_id": entity.dataset_id,
            "document_id": entity.document_id,
            "original_document_id": entity.original_document_id,
            "batch": entity.batch,
            "datasource_type": entity.datasource_type,
            "datasource_info": entity.datasource_info,
            "credential_actor": entity.use_account_credentials,
            "preview": entity.invoke_from == InvokeFrom.DEBUGGER,
        },
    )
    return dispatch_remote(request, streaming=streaming)
