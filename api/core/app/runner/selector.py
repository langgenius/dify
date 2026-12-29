"""Migration policy for new requests only. Existing runs always follow their persisted owner."""

import json
from collections.abc import Callable, Mapping
from typing import Any

from dify_app_proto.application.v1 import application_pb2 as pb
from dify_app_proto.routing.v1 import routing_pb2 as routing
from dify_runner_core.constants import (
    CUSTOM_NOTE_NODE_TYPE,
    ENV_VARIABLE_NAMESPACE,
    FILE_START_VARIABLE_TYPES,
    SCALAR_START_VARIABLE_TYPES,
    RuntimeBackend,
    ToolProviderKind,
)
from dify_runner_core.triggers import is_trigger_node_type

from configs import dify_config
from core.app.apps.advanced_chat.app_config_manager import AdvancedChatAppConfigManager
from core.app.apps.advanced_chat.app_generator import AdvancedChatAppGenerator
from core.app.apps.workflow.app_generator import WorkflowAppGenerator
from core.app.entities.app_invoke_entities import InvokeFrom
from core.app.runner.embedded import (
    chatflow_request,
    draft_workflow_request,
    trigger_workflow_request,
    workflow_request,
)
from core.app.runner.policy import runtime_policy_from_config
from graphon.enums import BuiltinNodeTypes
from graphon.variables.types import SegmentType
from models.account import Account
from models.enums import EndUserType
from models.model import App, AppMode, EndUser
from models.workflow import Workflow, WorkflowType
from repositories.workflow.runtime_forms import human_input_node_data
from services.app_runtime import (
    RuntimePolicy,
    UnsupportedWorkflowError,
    parse_llm_env_vars,
    published_dsl,
    text_tool,
)

_LOCAL_SECRET_BLOCKED_NODES = frozenset(
    {
        BuiltinNodeTypes.IF_ELSE,
        BuiltinNodeTypes.LOOP,
        BuiltinNodeTypes.LIST_OPERATOR,
        BuiltinNodeTypes.VARIABLE_ASSIGNER,
        BuiltinNodeTypes.VARIABLE_AGGREGATOR,
        BuiltinNodeTypes.END,
        BuiltinNodeTypes.ANSWER,
    }
)


def _node_references_secret(node_data: object, secret_names: set[str]) -> bool:
    """Return True if a runner-local node directly references any secret env var."""
    if not secret_names:
        return False
    serialized = json.dumps(node_data)
    return any(
        f'"{ENV_VARIABLE_NAMESPACE}", "{name}"' in serialized
        or f"{{{{#{ENV_VARIABLE_NAMESPACE}.{name}#}}}}" in serialized
        for name in secret_names
    )


def _has_unsupported_env_vars(workflow: Workflow) -> bool:
    """Allow plain, secret (via host opaque handles), and llm env vars; reject malformed or local-compared secrets."""
    raw = json.loads(workflow._environment_variables or "{}")
    if not raw:
        return False
    entries = raw.values() if isinstance(raw, dict) else raw if isinstance(raw, list) else ()
    secret_names: set[str] = set()
    for item in entries:
        if not isinstance(item, dict):
            return True
        vtype = item.get("value_type")
        if vtype == SegmentType.SECRET:
            name = item.get("name")
            if not isinstance(name, str) or not name:
                return True
            secret_names.add(name)
    try:
        parse_llm_env_vars(workflow._environment_variables)
    except UnsupportedWorkflowError:
        return True
    if secret_names:
        for node in workflow.graph_dict.get("nodes", []):
            if not isinstance(node, dict) or node.get("type") == CUSTOM_NOTE_NODE_TYPE:
                continue
            data = node.get("data")
            if isinstance(data, dict) and data.get("type") in _LOCAL_SECRET_BLOCKED_NODES:
                if _node_references_secret(data, secret_names):
                    return True
    return False


def _admitted_graph(app: App, workflow: Workflow, args: Mapping[str, Any], policy: RuntimePolicy) -> bool:
    """Mirror SQLRuntimeStore._publication_data admission rules across standard, HITL, knowledge, and tool graphs."""
    nodes = [
        n
        for n in workflow.graph_dict.get("nodes", [])
        if isinstance(n, dict) and n.get("type") != CUSTOM_NOTE_NODE_TYPE
    ]
    node_types = {n.get("data", {}).get("type") for n in nodes if isinstance(n.get("data"), dict)}
    if BuiltinNodeTypes.HUMAN_INPUT in node_types:
        if not policy.allow_human_input:
            return False
        for node in nodes:
            if isinstance(node.get("data"), dict) and node["data"].get("type") == BuiltinNodeTypes.HUMAN_INPUT:
                try:
                    human_input_node_data(workflow.graph, str(node["id"]))
                except UnsupportedWorkflowError:
                    return False
    if BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL in node_types and not policy.allow_knowledge:
        return False
    if BuiltinNodeTypes.TOOL in node_types:
        tool_nodes = [
            n for n in nodes if isinstance(n.get("data"), dict) and n["data"].get("type") == BuiltinNodeTypes.TOOL
        ]
        if any(n["data"].get("provider_type") == ToolProviderKind.WORKFLOW for n in tool_nodes):
            if not policy.allow_tools:
                return False
        elif not policy.allow_tools:
            if policy.read_only_tools:
                try:
                    text_tool(workflow.graph, policy.read_only_tools, app.id)
                    return True
                except UnsupportedWorkflowError:
                    return False
            return False
    try:
        llm_env_vars = parse_llm_env_vars(workflow._environment_variables)
        published_dsl(workflow.graph, policy=policy, llm_env_vars=llm_env_vars)
        return True
    except UnsupportedWorkflowError:
        return False


def _has_invalid_moderation(workflow: Workflow) -> bool:
    """Admit valid enabled moderation rules; route malformed/incomplete moderation configs to embedded."""
    rule = workflow.features_dict.get("sensitive_word_avoidance")
    if not isinstance(rule, dict) or not rule.get("enabled"):
        return False
    return not isinstance(rule.get("type"), str) or not rule["type"]


def _admitted_published_actor(*, user: Account | EndUser, invoke_from: InvokeFrom) -> bool:
    """Verify the caller identity and deployment flags for a published invocation surface."""
    if invoke_from == InvokeFrom.SERVICE_API:
        return isinstance(user, EndUser) and user.type == EndUserType.SERVICE_API
    if invoke_from == InvokeFrom.WEB_APP:
        return (
            isinstance(user, EndUser)
            and user.type == EndUserType.BROWSER
            and not dify_config.WEBAPP_ACCOUNT_PASSPORT_ENABLED
        )
    if invoke_from == InvokeFrom.EXPLORE:
        return isinstance(user, Account)
    return False


def select_backend(
    *,
    app: App,
    workflow: Workflow,
    user: Account | EndUser,
    args: Mapping[str, Any],
    invoke_from: InvokeFrom = InvokeFrom.SERVICE_API,
) -> routing.BackendKind.ValueType:
    """Choose embedded or standalone backend for a new published request without selecting a runner instance."""
    policy = runtime_policy_from_config()
    if (
        dify_config.WORKFLOW_RUNTIME_BACKEND != RuntimeBackend.APP_RUNNER
        or (app.tenant_id, app.id, workflow.id) not in dify_config.APP_RUNNER_ROUTES
        or workflow.id != app.workflow_id
        or workflow.version == Workflow.VERSION_DRAFT
        or not _admitted_published_actor(user=user, invoke_from=invoke_from)
        or bool(args.get("files"))
        or _has_invalid_moderation(workflow)
        or (workflow.features_dict.get("annotation_reply") or {}).get("enabled")
        or _has_unsupported_env_vars(workflow)
    ):
        return routing.BACKEND_KIND_EMBEDDED
    if not _admitted_graph(app, workflow, args, policy):
        return routing.BACKEND_KIND_EMBEDDED
    starts = [
        n["data"]
        for n in workflow.graph_dict.get("nodes", [])
        if isinstance(n, dict)
        and n.get("type") != CUSTOM_NOTE_NODE_TYPE
        and isinstance(n.get("data"), dict)
        and n["data"].get("type") == BuiltinNodeTypes.START
    ]
    allowed_var_types = set(SCALAR_START_VARIABLE_TYPES)
    if policy.allow_uploads:
        allowed_var_types.update(FILE_START_VARIABLE_TYPES)
    if len(starts) != 1 or any(v.get("type") not in allowed_var_types for v in starts[0].get("variables", [])):
        return routing.BACKEND_KIND_EMBEDDED
    return routing.BACKEND_KIND_STANDALONE


def selected_request(
    *,
    app: App,
    workflow: Workflow,
    user: Account | EndUser,
    args: Mapping[str, Any],
    run_id: str,
    generator_factory: Callable[[], WorkflowAppGenerator],
    invoke_from: InvokeFrom = InvokeFrom.SERVICE_API,
) -> pb.InvokeRequest | None:
    """Given an authorized published request, build an InvokeRequest only when standalone backend is selected.

    Return None for local execution without dispatching work. Invalid remote inputs raise before admission.
    """
    if (
        select_backend(app=app, workflow=workflow, user=user, args=args, invoke_from=invoke_from)
        != routing.BACKEND_KIND_STANDALONE
    ):
        return None
    inputs = args.get("inputs")
    if not isinstance(inputs, Mapping):
        raise ValueError("Invalid workflow inputs")
    prepared = generator_factory().prepare_runner_inputs(app, workflow, inputs)
    return workflow_request(
        app=app,
        workflow=workflow,
        user=user,
        args={"inputs": prepared},
        run_id=run_id,
        root_node_id=None,
        call_depth=0,
        invoke_from=invoke_from,
    )


def selected_chatflow_request(
    *,
    app: App,
    workflow: Workflow,
    user: Account | EndUser,
    args: Mapping[str, Any],
    run_id: str,
    generator_factory: Callable[[], AdvancedChatAppGenerator],
    invoke_from: InvokeFrom = InvokeFrom.SERVICE_API,
) -> pb.InvokeRequest | None:
    """Build an InvokeRequest for an admitted published Chatflow, or None for embedded."""
    if app.mode != AppMode.ADVANCED_CHAT or workflow.type != WorkflowType.CHAT:
        return None
    if (
        select_backend(app=app, workflow=workflow, user=user, args=args, invoke_from=invoke_from)
        != routing.BACKEND_KIND_STANDALONE
    ):
        return None
    query = args.get("query")
    if not isinstance(query, str) or not query:
        raise ValueError("query is required")
    inputs = args.get("inputs")
    if not isinstance(inputs, Mapping):
        raise ValueError("Invalid workflow inputs")
    app_config = AdvancedChatAppConfigManager.get_app_config(app_model=app, workflow=workflow)
    prepared = generator_factory()._prepare_user_inputs(
        user_inputs=inputs, variables=app_config.variables, tenant_id=app.tenant_id
    )
    return chatflow_request(
        app=app,
        workflow=workflow,
        user=user,
        args={
            **args,
            "inputs": prepared,
            "query": query,
        },
        run_id=run_id,
        invoke_from=invoke_from,
    )


def selected_draft_request(
    *,
    app: App,
    workflow: Workflow,
    account: Account,
    args: Mapping[str, Any],
    run_id: str,
    root_node_id: str | None = None,
) -> pb.InvokeRequest | None:
    """Build an InvokeRequest for an opted-in Studio Draft debugging run (Workflow or Chatflow), or None."""
    policy = runtime_policy_from_config()
    if (
        dify_config.WORKFLOW_RUNTIME_BACKEND != RuntimeBackend.APP_RUNNER
        or (app.tenant_id, app.id, workflow.id) not in dify_config.APP_RUNNER_ROUTES
        or workflow.version != Workflow.VERSION_DRAFT
        or app.mode not in {AppMode.WORKFLOW, AppMode.ADVANCED_CHAT}
        or (args.get("files") and not policy.allow_uploads)
        or _has_invalid_moderation(workflow)
        or (workflow.features_dict.get("annotation_reply") or {}).get("enabled")
        or _has_unsupported_env_vars(workflow)
        or not _admitted_graph(app, workflow, args, policy)
    ):
        return None
    inputs = args.get("inputs")
    if not isinstance(inputs, Mapping):
        raise ValueError("Invalid workflow inputs")
    return draft_workflow_request(
        app=app,
        workflow=workflow,
        account=account,
        args=args,
        run_id=run_id,
        root_node_id=root_node_id,
    )


def selected_trigger_request(
    *,
    app: App,
    workflow: Workflow,
    user: Account | EndUser,
    args: Mapping[str, Any],
    run_id: str,
    root_node_id: str | None,
    trigger_delivery_id: str,
) -> pb.InvokeRequest | None:
    """Build an InvokeRequest for an opted-in async trigger workflow (webhook/schedule/plugin), or None for embedded."""
    policy = runtime_policy_from_config()
    if (
        dify_config.WORKFLOW_RUNTIME_BACKEND != RuntimeBackend.APP_RUNNER
        or (app.tenant_id, app.id, workflow.id) not in dify_config.APP_RUNNER_ROUTES
        or app.mode != AppMode.WORKFLOW
        or workflow.type != WorkflowType.WORKFLOW
        or workflow.version == Workflow.VERSION_DRAFT
        or not root_node_id
        or not trigger_delivery_id
        or bool(args.get("files"))
        or _has_invalid_moderation(workflow)
        or (workflow.features_dict.get("annotation_reply") or {}).get("enabled")
        or _has_unsupported_env_vars(workflow)
        or not _admitted_graph(app, workflow, args, policy)
    ):
        return None
    node_types = {
        n.get("id"): n.get("data", {}).get("type")
        for n in workflow.graph_dict.get("nodes", [])
        if isinstance(n, dict) and n.get("type") != CUSTOM_NOTE_NODE_TYPE and isinstance(n.get("data"), dict)
    }
    root_type = node_types.get(root_node_id)
    if not isinstance(root_type, str) or not is_trigger_node_type(root_type):
        return None
    inputs = args.get("inputs")
    if not isinstance(inputs, Mapping):
        raise ValueError("Invalid workflow inputs")
    return trigger_workflow_request(
        app=app,
        workflow=workflow,
        user=user,
        args={"inputs": inputs},
        run_id=run_id,
        root_node_id=root_node_id,
        trigger_delivery_id=trigger_delivery_id,
    )
