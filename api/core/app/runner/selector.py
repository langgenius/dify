"""Migration policy for new requests only. Existing runs always follow their persisted owner."""

import json
from collections.abc import Callable, Mapping
from typing import Any

from dify_app_proto.application.v1 import application_pb2 as pb

from configs import dify_config
from core.app.apps.workflow.app_generator import WorkflowAppGenerator
from core.app.runner.embedded import workflow_request
from models.enums import EndUserType
from models.model import App, EndUser
from models.workflow import Workflow
from services.app_runtime import UnsupportedWorkflowError, published_dsl


def selected_request(
    *,
    app: App,
    workflow: Workflow,
    user: EndUser,
    args: Mapping[str, Any],
    run_id: str,
    generator_factory: Callable[[], WorkflowAppGenerator],
) -> pb.InvokeRequest | None:
    """Given an authorized Service API request, build a generator only for eligible remote inputs.

    Return None for local execution without dispatching work. Invalid remote inputs raise before admission.
    """
    if (
        dify_config.WORKFLOW_RUNTIME_BACKEND != "apprunner"
        or (app.tenant_id, app.id, workflow.id) not in dify_config.APP_RUNNER_ROUTES
        or workflow.id != app.workflow_id
        or workflow.version == Workflow.VERSION_DRAFT
        or user.type != EndUserType.SERVICE_API
        or args.get("files")
        or (workflow.features_dict.get("sensitive_word_avoidance") or {}).get("enabled")
        or json.loads(workflow._environment_variables or "{}")
    ):
        return None
    try:
        published_dsl(workflow.graph)
    except UnsupportedWorkflowError:
        return None
    starts = [n["data"] for n in workflow.graph_dict["nodes"] if n["data"]["type"] == "start"]
    if len(starts) != 1 or any(
        v.get("type") not in {"text-input", "paragraph", "number", "select", "checkbox"}
        for v in starts[0].get("variables", [])
    ):
        return None
    inputs = args.get("inputs")
    if not isinstance(inputs, Mapping):
        raise ValueError("Invalid workflow inputs")
    prepared = generator_factory().prepare_runner_inputs(app, workflow, inputs)
    return workflow_request(
        app=app, workflow=workflow, user=user, args={"inputs": prepared}, run_id=run_id, root_node_id=None, call_depth=0
    )
