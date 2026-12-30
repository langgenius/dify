"""Variable storage and preparation for isolated debug executions."""

import json
from collections.abc import Mapping, Sequence
from typing import Any

from dify_runner_core.node_factory import is_start_node_type, prune_single_container_graph, single_step_graph
from sqlalchemy.orm import Session

from graphon.runtime import VariablePool
from graphon.variables import SecretSegment
from models.workflow import (
    Workflow,
)
from repositories.workflow.draft_variable_repository import draft_variables_in_session
from services.app_runtime import (
    SecretHandleFn,
    UnsupportedWorkflowError,
)

from .scope import _draft_secret_key


def resolve_debug_variables(
    session: Session,
    workflow: Workflow,
    user_id: str,
    container_node_id: str,
    user_inputs: dict[str, Any],
    *,
    single_step: bool,
    reject_unread_inputs: bool,
    issue_handle: SecretHandleFn | None,
) -> tuple[bytes, set[str]]:
    """Resolve debug inputs for an authorized draft node; reject unknown keys before execution when requested."""
    from core.workflow.system_variables import (
        inject_default_system_variable_mappings,
    )
    from graphon.variable_loader import DUMMY_VARIABLE_LOADER
    from services.workflow.node_schemas import resolve_workflow_node_class
    from services.workflow_debug_graph import (
        _WorkflowGraphConfig,
        _WorkflowGraphNodeConfig,
    )
    from services.workflow_draft_variable_service import WorkflowDraftVariableService
    from services.workflow_node_variables import load_additional_node_variables, map_debug_inputs
    from services.workflow_node_variables import reject_unread_inputs as validate_inputs

    WorkflowDraftVariableService(session).prefill_conversation_variable_default_values(workflow, user_id=user_id)
    if single_step:
        pruned_raw = single_step_graph(workflow.graph_dict, container_node_id)
    else:
        pruned_raw, _ = prune_single_container_graph(workflow.graph_dict, container_node_id)
    source_graph = _WorkflowGraphConfig.model_validate(pruned_raw)
    selected_nodes = [_WorkflowGraphNodeConfig.model_validate(n) for n in pruned_raw["nodes"]]
    graph_config = {
        **source_graph.to_graph_config(),
        "nodes": [n.to_graph_node_config() for n in selected_nodes],
        "edges": [e.model_dump(mode="python", exclude_unset=True) for e in source_graph.edges],
    }
    target_node = next((n for n in selected_nodes if n.id == container_node_id), None)
    if target_node is None:
        raise UnsupportedWorkflowError("Container node unavailable")
    node_type = target_node.data.type
    if single_step and is_start_node_type(node_type):
        return b"", set()
    node_cls = resolve_workflow_node_class(
        node_type=node_type, node_version=str(target_node.data.version), node_data=target_node.data
    )
    variable_pool = _debug_pool(session, workflow, user_id, issue_handle)
    try:
        variable_mapping: dict[str, Sequence[str]] = dict(
            node_cls.extract_variable_selector_to_variable_mapping(
                graph_config=graph_config,
                config=target_node.to_typed_node_config(),
            )
        )
    except NotImplementedError:
        variable_mapping = {}
    variable_mapping = dict(
        inject_default_system_variable_mappings(
            node_id=target_node.id,
            node_type=node_type,
            node_data=target_node.data,
            variable_mapping=variable_mapping,
        )
    )
    node_user_inputs = dict(user_inputs)
    variable_mapping = dict(
        load_additional_node_variables(
            node_config=target_node.to_typed_node_config(),
            graph_config=graph_config,
            variable_mapping=variable_mapping,
            variable_loader=DUMMY_VARIABLE_LOADER,
            variable_pool=variable_pool,
            user_inputs=node_user_inputs,
        )
    )
    if reject_unread_inputs:
        validate_inputs(variable_mapping, node_user_inputs)
    map_debug_inputs(
        variable_mapping=variable_mapping,
        user_inputs=node_user_inputs,
        variable_pool=variable_pool,
        tenant_id=workflow.tenant_id,
    )
    return _encode_debug_inputs(variable_pool, variable_mapping)


def _debug_pool(
    session: Session, workflow: Workflow, user_id: str, issue_handle: SecretHandleFn | None
) -> VariablePool:
    from core.workflow.system_variables import (
        build_bootstrap_variables,
        default_system_variables,
    )
    from core.workflow.variable_pool_initializer import add_variables_to_pool

    variable_pool = VariablePool()
    add_variables_to_pool(
        variable_pool,
        build_bootstrap_variables(
            system_variables=default_system_variables(),
            environment_variables=workflow.environment_variables,
        ),
    )
    draft_rows = draft_variables_in_session(
        session, tenant_id=workflow.tenant_id, app_id=workflow.app_id, workflow_id=workflow.id, user_id=user_id
    )
    for dv in draft_rows:
        value = dv.get_value(session=session)
        if isinstance(value, SecretSegment):
            if issue_handle is None:
                raise UnsupportedWorkflowError("Draft secrets require opaque handle issuance")
            value = SecretSegment(value=issue_handle(_draft_secret_key(dv)))
        variable_pool.add((dv.node_id, dv.name), value)

    return variable_pool


def _encode_debug_inputs(
    variable_pool: VariablePool, variable_mapping: Mapping[str, Sequence[str]]
) -> tuple[bytes, set[str]]:
    from graphon.file import File
    from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter

    file_ids: set[str] = set()
    converter = WorkflowRuntimeTypeConverter()

    def _encode_pool_val(val: Any) -> Any:
        if isinstance(val, File):
            ftype = val.type.value if hasattr(val.type, "value") else str(val.type)
            tm = val.transfer_method.value if hasattr(val.transfer_method, "value") else str(val.transfer_method)
            out: dict[str, Any] = {"type": ftype, "transfer_method": tm}
            if val.related_id:
                out["upload_file_id"] = val.related_id
                if tm == "local_file":
                    file_ids.add(val.related_id)
            if val.remote_url and tm == "remote_url":
                out["url"] = val.remote_url
            return out
        if isinstance(val, list):
            return [_encode_pool_val(item) for item in val]
        if isinstance(val, dict):
            return {str(k): _encode_pool_val(v) for k, v in val.items()}
        encoded = converter.to_json_encodable({"v": val})
        return encoded.get("v", val) if isinstance(encoded, dict) else val

    entries: list[list[Any]] = []
    seen_selectors: set[tuple[str, ...]] = set()
    for raw_sel in variable_mapping.values():
        if len(raw_sel) < 2 or raw_sel[0] in ("sys", "env"):
            continue
        base_sel = (str(raw_sel[0]), str(raw_sel[1]))
        if base_sel in seen_selectors:
            continue
        seg = variable_pool.get(base_sel)
        if isinstance(seg, SecretSegment) and not seg.value.startswith("__DIFY_SECRET_HANDLE__:"):
            raise UnsupportedWorkflowError("A secret draft input requires an opaque handle")
        if seg is not None:
            seen_selectors.add(base_sel)
            entries.append([list(base_sel), _encode_pool_val(seg.value)])
    return json.dumps({"entries": entries}, ensure_ascii=False, allow_nan=False).encode(), file_ids
