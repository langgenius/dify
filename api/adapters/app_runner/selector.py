"""Deterministic feature-gated backend selection and InvokeRequest assembly."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from dify_app_proto.application.v1 import application_pb2 as pb
from dify_app_proto.routing.v1 import routing_pb2 as routing
from dify_runner_core.constants import (
    CUSTOM_NOTE_NODE_TYPE,
    FILE_START_VARIABLE_TYPES,
    SCALAR_START_VARIABLE_TYPES,
    RuntimeBackend,
)
from dify_runner_core.triggers import is_trigger_node_type
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.app.apps.advanced_chat.app_config_manager import AdvancedChatAppConfigManager
from core.app.apps.advanced_chat.app_generator import AdvancedChatAppGenerator
from core.app.apps.workflow.app_config_manager import WorkflowAppConfigManager
from core.app.apps.workflow.app_generator import WorkflowAppGenerator
from core.app.entities.app_invoke_entities import InvokeFrom
from core.db.session_factory import get_session_maker
from enums import WorkflowKind
from graphon.enums import BuiltinNodeTypes
from models.account import Account
from models.enums import EndUserType
from models.model import App, AppMode, EndUser
from models.workflow import Workflow, WorkflowType
from repositories.workflow_run_route_repository import has_pinned_workflow_tools
from services.app_runtime.admission import (
    has_enabled_tracing_config,
    has_remote_url_file_inputs,
    has_unsupported_env_vars,
    has_unsupported_features,
    is_admitted_graph,
)
from services.app_runtime.policy import runtime_policy_from_config

from .embedded_application import (
    chatflow_request,
    draft_workflow_request,
    trigger_workflow_request,
    workflow_request,
)


def _admitted_published_actor(*, user: Account | EndUser, invoke_from: InvokeFrom) -> bool:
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


def _valid_start_variables(workflow: Workflow, *, allow_uploads: bool) -> bool:
    starts = [
        n["data"]
        for n in workflow.graph_dict.get("nodes", [])
        if isinstance(n, dict)
        and n.get("type") != CUSTOM_NOTE_NODE_TYPE
        and isinstance(n.get("data"), dict)
        and n["data"].get("type") == BuiltinNodeTypes.START
    ]
    allowed_var_types = set(SCALAR_START_VARIABLE_TYPES)
    if allow_uploads:
        allowed_var_types.update(FILE_START_VARIABLE_TYPES)
    return len(starts) == 1 and all(v.get("type") in allowed_var_types for v in starts[0].get("variables", []))


def _eligible_for_runner(
    app: App,
    workflow: Workflow,
    args: Mapping[str, Any],
    *,
    validate_start: bool,
    session_factory: sessionmaker[Session] | Callable[[], sessionmaker[Session]] | None = None,
) -> bool:
    """Check shared feature and graph restrictions before preparing inputs or invoking any node."""
    policy = runtime_policy_from_config()
    if (
        args.get("files")
        or has_remote_url_file_inputs(args.get("inputs"))
        or has_enabled_tracing_config(getattr(app, "tracing", None))
        or has_unsupported_features(workflow.features_dict)
        or has_unsupported_env_vars(workflow._environment_variables, workflow.graph_dict)
        or (validate_start and not _valid_start_variables(workflow, allow_uploads=policy.allow_uploads))
    ):
        return False
    sessions = session_factory if session_factory is not None else get_session_maker
    return is_admitted_graph(
        app_id=app.id,
        app_mode=str(app.mode),
        workflow_type=str(workflow.type),
        is_draft=workflow.version == Workflow.VERSION_DRAFT,
        is_standard_kind=workflow.resolved_kind == WorkflowKind.STANDARD,
        graph_json=workflow.graph,
        env_vars_json=workflow._environment_variables,
        policy=policy,
        workflow_tools_pinned=lambda providers: has_pinned_workflow_tools(
            sessions, tenant_id=app.tenant_id, workflow_id=workflow.id, providers=providers
        ),
    )


def select_backend(
    *,
    app: App,
    workflow: Workflow,
    user: Account | EndUser,
    args: Mapping[str, Any],
    invoke_from: InvokeFrom = InvokeFrom.SERVICE_API,
    session_factory: sessionmaker[Session] | Callable[[], sessionmaker[Session]] | None = None,
) -> routing.BackendKind.ValueType:
    """Choose embedded or standalone backend for a new published request, falling back on gated features."""
    if (
        dify_config.WORKFLOW_RUNTIME_BACKEND != RuntimeBackend.APP_RUNNER
        or workflow.id != app.workflow_id
        or workflow.version == Workflow.VERSION_DRAFT
        or (
            app.mode == AppMode.ADVANCED_CHAT
            and not args.get("conversation_id")
            and args.get("auto_generate_name", True)
        )
        or not _admitted_published_actor(user=user, invoke_from=invoke_from)
        or not _eligible_for_runner(app, workflow, args, validate_start=True, session_factory=session_factory)
    ):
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
    session_factory: sessionmaker[Session] | Callable[[], sessionmaker[Session]] | None = None,
) -> pb.InvokeRequest | None:
    """Build an InvokeRequest only when standalone backend is selected, or None for embedded fallback."""
    if (
        select_backend(
            app=app,
            workflow=workflow,
            user=user,
            args=args,
            invoke_from=invoke_from,
            session_factory=session_factory,
        )
        != routing.BACKEND_KIND_STANDALONE
    ):
        return None
    inputs = args.get("inputs")
    if not isinstance(inputs, Mapping):
        raise ValueError("Invalid workflow inputs")
    prepared = generator_factory().prepare_runner_inputs(app, workflow, inputs)
    if has_remote_url_file_inputs(prepared):
        return None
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
    session_factory: sessionmaker[Session] | Callable[[], sessionmaker[Session]] | None = None,
) -> pb.InvokeRequest | None:
    """Build an InvokeRequest for an admitted published Chatflow, or None for embedded fallback."""
    if app.mode != AppMode.ADVANCED_CHAT or workflow.type != WorkflowType.CHAT:
        return None
    if (
        select_backend(
            app=app,
            workflow=workflow,
            user=user,
            args=args,
            invoke_from=invoke_from,
            session_factory=session_factory,
        )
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
    if has_remote_url_file_inputs(prepared):
        return None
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
    generator_factory: Callable[[], WorkflowAppGenerator | AdvancedChatAppGenerator],
) -> pb.InvokeRequest | None:
    """Build an InvokeRequest for an opted-in Studio Draft debugging run, or None for embedded fallback."""
    inputs = args.get("inputs")
    if (
        dify_config.WORKFLOW_RUNTIME_BACKEND != RuntimeBackend.APP_RUNNER
        or workflow.version != Workflow.VERSION_DRAFT
        or app.mode not in {AppMode.WORKFLOW, AppMode.ADVANCED_CHAT}
        or not _eligible_for_runner(app, workflow, args, validate_start=root_node_id is None)
    ):
        return None
    if not isinstance(inputs, Mapping):
        raise ValueError("Invalid workflow inputs")
    prepared_args: dict[str, Any] = dict(args)
    if root_node_id is None:
        generator = generator_factory()
        manager = AdvancedChatAppConfigManager if app.mode == AppMode.ADVANCED_CHAT else WorkflowAppConfigManager
        config = manager.get_app_config(app_model=app, workflow=workflow)
        prepared = generator._prepare_user_inputs(
            user_inputs=inputs, variables=config.variables, tenant_id=app.tenant_id, strict_type_validation=True
        )
        if has_remote_url_file_inputs(prepared):
            return None
        prepared_args["inputs"] = prepared
    return draft_workflow_request(
        app=app,
        workflow=workflow,
        account=account,
        args=prepared_args,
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
    session_factory: sessionmaker[Session] | Callable[[], sessionmaker[Session]] | None = None,
) -> pb.InvokeRequest | None:
    """Build an InvokeRequest for an opted-in async trigger workflow, or None for embedded fallback."""
    if (
        dify_config.WORKFLOW_RUNTIME_BACKEND != RuntimeBackend.APP_RUNNER
        or app.mode != AppMode.WORKFLOW
        or workflow.type != WorkflowType.WORKFLOW
        or workflow.version == Workflow.VERSION_DRAFT
        or not root_node_id
        or not trigger_delivery_id
        or not _eligible_for_runner(app, workflow, args, validate_start=False, session_factory=session_factory)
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
    if has_remote_url_file_inputs(inputs):
        return None
    return trigger_workflow_request(
        app=app,
        workflow=workflow,
        user=user,
        args={"inputs": inputs},
        run_id=run_id,
        root_node_id=root_node_id,
        trigger_delivery_id=trigger_delivery_id,
    )
