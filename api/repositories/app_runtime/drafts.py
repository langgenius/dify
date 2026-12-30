"""Variable storage and preparation for isolated debug executions."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

from dify_runner_core.node_factory import is_start_node_type, prune_single_container_graph, single_step_graph
from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from graphon.variables import SecretSegment, build_segment
from models.workflow import (
    Workflow,
    WorkflowDraftVariable,
)
from models.workflow import (
    WorkflowNodeExecutionModel as NodeRow,
)
from services.app_runtime import (
    MissingPublicationError,
    Run,
    SecretHandleFn,
    UnsupportedWorkflowError,
)

from .scope import _draft_secret_key, active_snapshot


@dataclass
class SQLDraftVariableStore:
    _sessions: sessionmaker[Session]

    def resolve_debug_variables(
        self,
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
            build_bootstrap_variables,
            default_system_variables,
            inject_default_system_variable_mappings,
        )
        from core.workflow.variable_pool_initializer import add_variables_to_pool
        from graphon.file import File
        from graphon.runtime import VariablePool
        from graphon.variable_loader import DUMMY_VARIABLE_LOADER
        from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter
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
        variable_pool = VariablePool()
        add_variables_to_pool(
            variable_pool,
            build_bootstrap_variables(
                system_variables=default_system_variables(),
                environment_variables=workflow.environment_variables,
            ),
        )
        # Load any persisted draft variables directly from the caller's session so no
        # nested SQLAlchemy connection is opened inside the active StartRun transaction.
        draft_rows = session.scalars(
            select(WorkflowDraftVariable).where(
                WorkflowDraftVariable.app_id == workflow.app_id,
                WorkflowDraftVariable.user_id == user_id,
            )
        ).all()
        for dv in draft_rows:
            value = dv.get_value(session=session)
            if isinstance(value, SecretSegment):
                if issue_handle is None:
                    raise UnsupportedWorkflowError("Draft secrets require opaque handle issuance")
                value = SecretSegment(value=issue_handle(_draft_secret_key(dv)))
            variable_pool.add((dv.node_id, dv.name), value)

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

    def load_draft_variables(
        self, run: Run, node_ids: list[str], *, issue_handle: SecretHandleFn
    ) -> dict[str, dict[str, JsonValue]]:
        """Load an active draft actor's variables; only opaque references may cross the Host for secrets."""
        with self._sessions() as session:
            if run.internal_source == "preview":
                from repositories.preview_runtime import preview_owner

                preview_owner(session, run)
            elif active_snapshot(session, run).version != Workflow.VERSION_DRAFT:
                raise UnsupportedWorkflowError("Draft variables require a draft run")
            stmt = select(WorkflowDraftVariable).where(
                WorkflowDraftVariable.app_id == run.revision.app_id,
                WorkflowDraftVariable.user_id == run.end_user_id,
            )
            if node_ids:
                stmt = stmt.where(WorkflowDraftVariable.node_id.in_(node_ids))
            result: dict[str, dict[str, JsonValue]] = {}
            for draft_var in session.scalars(stmt).all():
                seg = draft_var.get_value(session=session)
                result.setdefault(draft_var.node_id, {})[draft_var.name] = (
                    issue_handle(_draft_secret_key(draft_var))
                    if isinstance(seg, SecretSegment)
                    else cast(JsonValue, seg.to_object())
                )
            return result

    def save_draft_variables(
        self, run: Run, variables_by_node: dict[str, dict[str, JsonValue]], *, secrets: Mapping[str, str]
    ) -> None:
        """Store exact active handles as typed secrets; never expand embedded references into plain outputs."""
        from services.workflow_draft_variable_service import batch_upsert_draft_variables

        with self._sessions.begin() as session:
            row = active_snapshot(session, run)
            if row.version != Workflow.VERSION_DRAFT:
                raise UnsupportedWorkflowError("Draft variables require a draft run")
            executions = dict(
                session.execute(
                    select(NodeRow.node_id, NodeRow.id)
                    .where(
                        NodeRow.workflow_run_id == run.run_id,
                        NodeRow.tenant_id == run.revision.tenant_id,
                        NodeRow.workflow_id == run.revision.revision_id,
                        NodeRow.app_id == run.revision.app_id,
                        NodeRow.node_id.in_(variables_by_node),
                    )
                    .order_by(NodeRow.index)
                )
                .tuples()
                .all()
            )
            pending: list[WorkflowDraftVariable] = []
            for node_id, values in variables_by_node.items():
                if node_id not in executions:
                    raise MissingPublicationError("Draft node execution unavailable")
                for name, raw_value in values.items():
                    if isinstance(raw_value, str) and raw_value in secrets:
                        segment = SecretSegment(value=secrets[raw_value])
                    else:
                        encoded = json.dumps(raw_value, ensure_ascii=False, allow_nan=False)
                        if "__DIFY_SECRET_HANDLE__:" in encoded:
                            for handle in secrets:
                                encoded = encoded.replace(handle, "*" * 20)
                            if "__DIFY_SECRET_HANDLE__:" in encoded:
                                raise ValueError("Unknown draft secret handle")
                            raw_value = json.loads(encoded)
                        segment = build_segment(raw_value)
                    pending.append(
                        WorkflowDraftVariable.new_node_variable(
                            app_id=run.revision.app_id,
                            user_id=run.end_user_id,
                            node_id=node_id,
                            name=name,
                            value=segment,
                            node_execution_id=executions[node_id],
                        )
                    )
            batch_upsert_draft_variables(session, pending, tenant_id=run.revision.tenant_id)
