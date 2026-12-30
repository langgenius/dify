"""Deterministic feature-gated backend selection and InvokeRequest assembly."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from typing import Any

from dify_app_proto.application.v1 import application_pb2 as pb
from dify_app_proto.routing.v1 import routing_pb2 as routing
from dify_runner_core.constants import (
    CUSTOM_NOTE_NODE_TYPE,
    FILE_START_VARIABLE_TYPES,
    SCALAR_START_VARIABLE_TYPES,
    SINGLE_CONTAINER_EXECUTION_MODES,
    RuntimeBackend,
    RuntimeExecutionMode,
)
from dify_runner_core.node_factory import prune_single_container_graph
from dify_runner_core.triggers import is_trigger_node_type
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from context.connection_execution import ConnectionExecutionContext
from core.app.apps.advanced_chat.app_config_manager import AdvancedChatAppConfigManager
from core.app.apps.advanced_chat.app_generator import AdvancedChatAppGenerator
from core.app.apps.base_app_generator import BaseAppGenerator
from core.app.apps.workflow.app_config_manager import WorkflowAppConfigManager
from core.app.apps.workflow.app_generator import WorkflowAppGenerator
from core.app.entities.app_invoke_entities import InvokeFrom
from core.db.session_factory import get_session_maker
from core.app.app_config.features.file_upload.manager import FileUploadConfigManager
from core.helper.trace_id_helper import (
    extract_external_trace_id_from_args,
    extract_parent_trace_context_from_args,
    extract_trace_session_id_from_args,
)
from enums import WorkflowKind
from factories import file_factory
from graphon.enums import BuiltinNodeTypes
from graphon.file import File
from models.account import Account
from models.enums import EndUserType
from models.model import App, AppMode, EndUser
from models.workflow import Workflow, WorkflowType
from repositories.workflow_run_route_repository import has_pinned_workflow_tools
from services.app_runtime.admission import (
    has_enabled_tracing_config,
    has_unsupported_env_vars,
    has_unsupported_features,
    is_admitted_graph,
)
from services.app_runtime.policy import runtime_policy_from_config

from .embedded_application import (
    _encode_files_json,
    chatflow_request,
    draft_workflow_request,
    trigger_workflow_request,
    workflow_request,
)


def _admitted_published_actor(*, user: Account | EndUser, invoke_from: InvokeFrom) -> bool:
    if invoke_from == InvokeFrom.SERVICE_API:
        return isinstance(user, EndUser) and user.type in (EndUserType.SERVICE_API, EndUserType.MCP)
    if invoke_from == InvokeFrom.WEB_APP:
        return isinstance(user, EndUser) and user.type == EndUserType.BROWSER
    if invoke_from == InvokeFrom.EXPLORE:
        return isinstance(user, Account)
    if invoke_from == InvokeFrom.OPENAPI:
        return isinstance(user, Account) or (
            isinstance(user, EndUser)
            and user.type in (EndUserType.OPENAPI, EndUserType.SERVICE_API, EndUserType.BROWSER)
        )
    return False


def _encode_extras_json(args: Mapping[str, Any], *, is_chat: bool = False) -> bytes:
    extras: dict[str, Any] = {
        **extract_external_trace_id_from_args(args),
        **extract_trace_session_id_from_args(args),
    }
    parent_ctx = extract_parent_trace_context_from_args(args)
    if "parent_trace_context" in parent_ctx:
        val = parent_ctx["parent_trace_context"]
        extras["parent_trace_context"] = val.model_dump(mode="json") if hasattr(val, "model_dump") else val
    if is_chat:
        extras["auto_generate_name"] = bool(args.get("auto_generate_name", True))
    if args.get("capture_agent_evaluation_trace"):
        extras["capture_agent_evaluation_trace"] = True
    return json.dumps(extras, ensure_ascii=False, allow_nan=False).encode() if extras else b""


def _encode_connection_context_json(connection_context: ConnectionExecutionContext | None) -> bytes:
    if connection_context is None:
        return b""
    return connection_context.model_dump_json().encode()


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


def _file_scope(
    generator: Any,
    *,
    tenant_id: str,
    user: Account | EndUser,
    invoke_from: InvokeFrom,
) -> AbstractContextManager[None]:
    binder = getattr(generator, "_bind_file_access_scope", None)
    if callable(binder):
        return binder(tenant_id=tenant_id, user=user, invoke_from=invoke_from)
    return nullcontext()


def _prepare_top_level_files(
    *,
    generator: BaseAppGenerator,
    app: App,
    workflow: Workflow,
    raw_files: Any,
    invoke_from: InvokeFrom,
    is_chat: bool,
) -> list[File]:
    if not raw_files:
        return []
    if not isinstance(raw_files, Sequence) or isinstance(raw_files, (str, bytes)):
        raise ValueError("files must be a list")
    file_extra_config = FileUploadConfigManager.convert(workflow.features_dict, is_vision=False)
    if is_chat and not file_extra_config:
        return []
    return list(
        file_factory.build_from_mappings(
            mappings=raw_files,
            tenant_id=app.tenant_id,
            config=file_extra_config,
            strict_type_validation=invoke_from == InvokeFrom.SERVICE_API and not is_chat,
            access_controller=generator._file_access_controller,
        )
    )


def _valid_top_level_files_arg(raw_files: Any, workflow: Workflow, *, require_feature: bool) -> bool:
    if not raw_files:
        return True
    if not isinstance(raw_files, Sequence) or isinstance(raw_files, (str, bytes)):
        return False
    if require_feature and FileUploadConfigManager.convert(workflow.features_dict, is_vision=False) is None:
        return False
    return all(
        isinstance(item, Mapping) and item.get("transfer_method") in {"local_file", "remote_url", "tool_file"}
        for item in raw_files
    )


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
    raw_files = args.get("files")
    if (
        (bool(raw_files) and (not policy.allow_uploads or not _valid_top_level_files_arg(raw_files, workflow, require_feature=validate_start)))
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
            sessions,
            tenant_id=app.tenant_id,
            workflow_id=workflow.id,
            providers=providers,
            root_graph_json=workflow.graph,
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
        or not app.workflow_id
        or getattr(workflow, "tenant_id", app.tenant_id) != app.tenant_id
        or getattr(workflow, "app_id", app.id) != app.id
        or workflow.version == Workflow.VERSION_DRAFT
        or (invoke_from in {InvokeFrom.WEB_APP, InvokeFrom.EXPLORE} and workflow.id != app.workflow_id)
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
    connection_context: ConnectionExecutionContext | None = None,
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
    generator = generator_factory()
    with _file_scope(generator, tenant_id=app.tenant_id, user=user, invoke_from=invoke_from):
        system_files = _prepare_top_level_files(
            generator=generator,
            app=app,
            workflow=workflow,
            raw_files=args.get("files"),
            invoke_from=invoke_from,
            is_chat=False,
        )
        prepared = generator.prepare_runner_inputs(app, workflow, inputs)
    return workflow_request(
        app=app,
        workflow=workflow,
        user=user,
        args={"inputs": prepared},
        run_id=run_id,
        root_node_id=None,
        call_depth=0,
        invoke_from=invoke_from,
        files_json=_encode_files_json(system_files),
        connection_context_json=_encode_connection_context_json(connection_context),
        extras_json=_encode_extras_json(args, is_chat=False),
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
    connection_context: ConnectionExecutionContext | None = None,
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
    generator = generator_factory()
    with _file_scope(generator, tenant_id=app.tenant_id, user=user, invoke_from=invoke_from):
        system_files = _prepare_top_level_files(
            generator=generator,
            app=app,
            workflow=workflow,
            raw_files=args.get("files"),
            invoke_from=invoke_from,
            is_chat=True,
        )
        prepared = generator._prepare_user_inputs(
            user_inputs=inputs, variables=app_config.variables, tenant_id=app.tenant_id
        )
    req_args = dict(args)
    req_args.pop("files", None)
    req_args["inputs"] = prepared
    req_args["query"] = query
    return chatflow_request(
        app=app,
        workflow=workflow,
        user=user,
        args=req_args,
        run_id=run_id,
        invoke_from=invoke_from,
        files_json=_encode_files_json(system_files),
        connection_context_json=_encode_connection_context_json(connection_context),
        extras_json=_encode_extras_json(args, is_chat=True),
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
    connection_context: ConnectionExecutionContext | None = None,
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
    raw_files = prepared_args.pop("files", None)
    files_json = b""
    generator = generator_factory()
    with _file_scope(generator, tenant_id=app.tenant_id, user=account, invoke_from=InvokeFrom.DEBUGGER):
        if raw_files:
            system_files = _prepare_top_level_files(
                generator=generator,
                app=app,
                workflow=workflow,
                raw_files=raw_files,
                invoke_from=InvokeFrom.DEBUGGER,
                is_chat=app.mode == AppMode.ADVANCED_CHAT,
            )
            files_json = _encode_files_json(system_files)
        if root_node_id is None:
            manager = AdvancedChatAppConfigManager if app.mode == AppMode.ADVANCED_CHAT else WorkflowAppConfigManager
            config = manager.get_app_config(app_model=app, workflow=workflow)
            prepared = generator._prepare_user_inputs(
                user_inputs=inputs, variables=config.variables, tenant_id=app.tenant_id, strict_type_validation=True
            )
            prepared_args["inputs"] = prepared
    return draft_workflow_request(
        app=app,
        workflow=workflow,
        account=account,
        args=prepared_args,
        run_id=run_id,
        root_node_id=root_node_id,
        files_json=files_json,
        connection_context_json=_encode_connection_context_json(connection_context),
        extras_json=_encode_extras_json(args, is_chat=app.mode == AppMode.ADVANCED_CHAT),
    )


def selected_single_container_request(
    *,
    app: App,
    workflow: Workflow,
    account: Account,
    node_id: str,
    args: Any,
    run_id: str,
    execution_mode: str,
) -> pb.InvokeRequest | None:
    """Build an InvokeRequest for Studio single_iteration or single_loop debugging."""
    if (
        dify_config.WORKFLOW_RUNTIME_BACKEND != RuntimeBackend.APP_RUNNER
        or execution_mode not in SINGLE_CONTAINER_EXECUTION_MODES
        or workflow.version != Workflow.VERSION_DRAFT
        or app.mode not in {AppMode.WORKFLOW, AppMode.ADVANCED_CHAT}
        or not node_id
    ):
        return None
    raw_inputs = args.get("inputs") if isinstance(args, Mapping) else getattr(args, "inputs", None)
    if not isinstance(raw_inputs, Mapping):
        raise ValueError("Invalid container inputs")
    expected_type = (
        BuiltinNodeTypes.ITERATION
        if execution_mode == RuntimeExecutionMode.SINGLE_ITERATION
        else BuiltinNodeTypes.LOOP
    )
    try:
        pruned_graph, _ = prune_single_container_graph(workflow.graph_dict, node_id)
    except ValueError:
        return None
    target_nodes = [
        n
        for n in pruned_graph.get("nodes", [])
        if isinstance(n, Mapping) and n.get("id") == node_id and isinstance(n.get("data"), Mapping)
    ]
    if not target_nodes or target_nodes[0]["data"].get("type") != expected_type:
        return None
    policy = runtime_policy_from_config()
    pruned_graph_json = json.dumps(pruned_graph)
    if (
        has_unsupported_env_vars(workflow._environment_variables, pruned_graph)
        or not is_admitted_graph(
            app_id=app.id,
            app_mode=str(app.mode),
            workflow_type=str(workflow.type),
            is_draft=True,
            is_standard_kind=workflow.resolved_kind == WorkflowKind.STANDARD,
            graph_json=pruned_graph_json,
            env_vars_json=workflow._environment_variables,
            policy=policy,
            workflow_tools_pinned=lambda providers: has_pinned_workflow_tools(
                get_session_maker,
                tenant_id=app.tenant_id,
                workflow_id=workflow.id,
                providers=providers,
                root_graph_json=pruned_graph_json,
            ),
        )
    ):
        return None
    trace_args: Mapping[str, Any] = (
        args if isinstance(args, Mapping) else {"trace_session_id": getattr(args, "trace_session_id", None)}
    )
    return draft_workflow_request(
        app=app,
        workflow=workflow,
        account=account,
        args={"inputs": dict(raw_inputs)},
        run_id=run_id,
        root_node_id=node_id,
        execution_mode=execution_mode,
        allow_pause=False,
        extras_json=_encode_extras_json(trace_args, is_chat=False),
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
    return trigger_workflow_request(
        app=app,
        workflow=workflow,
        user=user,
        args={"inputs": inputs, "files": args.get("files")},
        run_id=run_id,
        root_node_id=root_node_id,
        trigger_delivery_id=trigger_delivery_id,
    )
