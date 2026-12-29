"""Migration policy for new requests only. Existing runs always follow their persisted owner."""

import json
from collections.abc import Callable, Mapping
from typing import Any

from dify_app_proto.application.v1 import application_pb2 as pb
from dify_app_proto.routing.v1 import routing_pb2 as routing

from configs import dify_config
from core.app.apps.workflow.app_generator import WorkflowAppGenerator
from core.app.runner.embedded import workflow_request
from models.enums import EndUserType
from models.model import App, EndUser
from models.workflow import Workflow
from services.app_runtime import UnsupportedWorkflowError, published_dsl


def select_backend(
    *,
    app: App,
    workflow: Workflow,
    user: EndUser,
    args: Mapping[str, Any],
) -> routing.BackendKind.ValueType:
    """Choose embedded or standalone backend for a new Service API request without selecting a runner instance."""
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
        return routing.BACKEND_KIND_EMBEDDED
    try:
        published_dsl(
            workflow.graph,
            allow_sandbox=dify_config.APP_RUNTIME_SANDBOX_ENABLED,
            allow_http=dify_config.APP_RUNTIME_HTTP_ENABLED,
        )
    except UnsupportedWorkflowError:
        return routing.BACKEND_KIND_EMBEDDED
    starts = [n["data"] for n in workflow.graph_dict["nodes"] if n["data"]["type"] == "start"]
    if len(starts) != 1 or any(
        v.get("type") not in {"text-input", "paragraph", "number", "select", "checkbox"}
        for v in starts[0].get("variables", [])
    ):
        return routing.BACKEND_KIND_EMBEDDED
    return routing.BACKEND_KIND_STANDALONE


def selected_request(
    *,
    app: App,
    workflow: Workflow,
    user: EndUser,
    args: Mapping[str, Any],
    run_id: str,
    generator_factory: Callable[[], WorkflowAppGenerator],
) -> pb.InvokeRequest | None:
    """Given an authorized Service API request, build an InvokeRequest only when standalone backend is selected.

    Return None for local execution without dispatching work. Invalid remote inputs raise before admission.
    """
    if select_backend(app=app, workflow=workflow, user=user, args=args) != routing.BACKEND_KIND_STANDALONE:
        return None
    inputs = args.get("inputs")
    if not isinstance(inputs, Mapping):
        raise ValueError("Invalid workflow inputs")
    prepared = generator_factory().prepare_runner_inputs(app, workflow, inputs)
    return workflow_request(
        app=app, workflow=workflow, user=user, args={"inputs": prepared}, run_id=run_id, root_node_id=None, call_depth=0
    )
