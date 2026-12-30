"""Runner execution for plugin strategies, native agents and external A2A."""

from __future__ import annotations

import json
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from functools import singledispatchmethod
from typing import Any, Literal, override

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.engine_events import NodeEvent
from graphon.entities.base_node_data import BaseNodeData
from graphon.entities.pause_reason import ExternalWait
from graphon.enums import (
    BuiltinNodeTypes,
    NodeExecutionType,
    NodeType,
    WorkflowNodeExecutionStatus,
)
from graphon.file import File, FileTransferMethod
from graphon.model_runtime.entities.llm_entities import LLMUsage
from graphon.node_events import (
    NodeEventPayload,
    NodeRunResult,
    RunRetrieverResourceEvent,
    StreamChunkEvent,
    StreamCompletedEvent,
)
from graphon.node_events.node import PauseRequestedEvent
from graphon.nodes.base.node import Node
from graphon.runtime.container_state import IterationFrameState, IterationRunState
from graphon.runtime.execution import ROOT_FRAME_ID, GraphExecution
from graphon.variables import SecretVariable, build_segment
from pydantic import Field, model_validator

from ..file_runtime import (
    FileGrantInfo,
    HostFileReferenceFactory,
    HostWorkflowFileRuntime,
    hydrate_runtime_value,
)
from ..host_chat import _parse_usage
from ..host_tool import _encode_tool_param_value

AgentNodeStreamRpc = Callable[[rt.InvokeAgentNodeRequest], Iterable[rt.AgentNodeEvent]]


class HostAgentLogPayload(NodeEventPayload):
    """Node-level payload carrying one Agent activity log event."""

    message_id: str
    label: str
    parent_id: str | None = None
    error: str | None = None
    status: str
    data: Mapping[str, Any]
    metadata: Mapping[str, Any] = Field(default_factory=dict)


class HostAgentLogEngineEvent(NodeEvent):
    """Graphon engine event emitted for Agent tool/activity logs."""

    message_id: str
    label: str
    node_execution_id: str
    parent_id: str | None = None
    error: str | None = None
    status: str
    data: Mapping[str, Any]
    metadata: Mapping[str, Any] = Field(default_factory=dict)


class HostedAgentData(BaseNodeData):
    type: NodeType = BuiltinNodeTypes.AGENT
    version: str = "2"
    agent_node_kind: Literal["plugin", "dify_agent", "external_a2a"]
    branch_mode: bool = False
    variable_selectors: list[list[str]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_kind(self) -> HostedAgentData:
        expected = "1" if self.agent_node_kind == "plugin" else "2"
        if self.version != expected or (
            self.branch_mode and self.agent_node_kind != "dify_agent"
        ):
            raise ValueError("Invalid hosted Agent version or branch mode")
        return self


def _collect_file_grants_from_value(
    val: object,
    upload_ids: set[str],
    tool_ids: set[str],
) -> None:
    if isinstance(val, File):
        if val.related_id:
            if val.transfer_method == FileTransferMethod.TOOL_FILE:
                tool_ids.add(val.related_id)
            else:
                upload_ids.add(val.related_id)
    elif isinstance(val, (list, tuple)):
        for item in val:
            _collect_file_grants_from_value(item, upload_ids, tool_ids)
    elif isinstance(val, Mapping):
        for v in val.values():
            _collect_file_grants_from_value(v, upload_ids, tool_ids)


FAILURE_METADATA = "__runner_agent_failure_metadata"


def preserve_failure_metadata(result: NodeRunResult) -> NodeRunResult:
    """Graphon retains process data but replaces metadata when routing a handled failure."""
    if result.status == WorkflowNodeExecutionStatus.FAILED and result.metadata:
        return result.model_copy(
            update={
                "process_data": {
                    **(result.process_data or {}),
                    FAILURE_METADATA: dict(result.metadata),
                }
            }
        )
    return result


class HostAgentNode(Node[HostedAgentData]):
    """Stream authenticated Agent operations through RuntimeHost.InvokeAgentNode."""

    node_type = BuiltinNodeTypes.AGENT

    def __init__(
        self,
        *args: Any,
        stream_agent_node: AgentNodeStreamRpc,
        path: tuple[str, ...] = (),
        file_runtime: HostWorkflowFileRuntime | None = None,
        file_reference_factory: HostFileReferenceFactory | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        if self.node_data.branch_mode:
            self.execution_type = NodeExecutionType.BRANCH
        self._stream_agent_node = stream_agent_node
        self._path = path
        self._file_runtime = file_runtime or HostWorkflowFileRuntime()
        self._file_ref_factory = file_reference_factory or HostFileReferenceFactory(
            self._file_runtime
        )

    @classmethod
    @override
    def version(cls) -> str:
        return "2"

    @override
    def populate_start_event(self, event: Any) -> None:
        event.extras["agent_node"] = {
            "version": self.node_data.version,
            "agent_node_kind": self.node_data.agent_node_kind,
        }

    @override
    @singledispatchmethod
    def _dispatch(self, event: NodeEventPayload) -> NodeEvent:
        return super()._dispatch(event)

    @_dispatch.register
    def _dispatch_agent_log(
        self, event: HostAgentLogPayload
    ) -> HostAgentLogEngineEvent:
        return HostAgentLogEngineEvent(
            id=self.execution_id,
            node_id=self.id,
            node_type=self.node_type,
            message_id=event.message_id,
            label=event.label,
            node_execution_id=self.execution_id,
            parent_id=event.parent_id,
            error=event.error,
            status=event.status,
            data=event.data,
            metadata=event.metadata,
        )

    def _resolve_frame_and_branch_path(self) -> tuple[str, list[list[Any]]]:
        execution = self.runtime_state.graph_execution
        if not isinstance(execution, GraphExecution):
            return ROOT_FRAME_ID, []
        frame_id = next(
            (
                frame
                for (frame, node_id), state in execution.node_executions.copy().items()
                if node_id == self.id and state.execution_id == self.execution_id
            ),
            ROOT_FRAME_ID,
        )
        if frame_id == ROOT_FRAME_ID:
            return ROOT_FRAME_ID, []
        frames = {f.frame_id: f for f in self.runtime_state.container_frames()}
        runs = {r.invocation_id: r for r in self.runtime_state.container_runs()}
        branches: list[list[Any]] = []
        cur = frame_id
        visited: set[str] = set()
        while cur != ROOT_FRAME_ID and cur not in visited and cur in frames:
            visited.add(cur)
            frame = frames[cur]
            run = runs.get(frame.parent_invocation_id)
            if run is None:
                break
            if isinstance(run, IterationRunState) and isinstance(
                frame, IterationFrameState
            ):
                branches.append([run.node_id, frame.index])
            cur = run.frame_id
        branches.reverse()
        return frame_id, branches

    def _collect_variables(self) -> tuple[list[list[Any]], set[str], set[str]]:
        pool = self.runtime_state.variable_pool
        entries: list[list[Any]] = []
        seen: set[tuple[str, ...]] = set()
        upload_ids: set[str] = set()
        tool_ids: set[str] = set()

        def _add_sel(sel: Sequence[str]) -> None:
            if len(sel) < 2:
                return
            base = (str(sel[0]), str(sel[1]))
            if base in seen:
                return
            seg = pool.get(base)
            if seg is None:
                return
            seen.add(base)
            raw_val = seg.value
            _collect_file_grants_from_value(raw_val, upload_ids, tool_ids)
            is_secret = isinstance(seg, SecretVariable)
            entries.append([list(base), _encode_tool_param_value(raw_val), is_secret])

        for sys_key in (
            "query",
            "files",
            "conversation_id",
            "workflow_run_id",
            "app_id",
            "workflow_id",
            "user_id",
            "dialogue_count",
        ):
            _add_sel(("sys", sys_key))

        for ns in ("env", "conversation"):
            ns_dict = pool.variable_dictionary.get(ns, {})
            for var in ns_dict.values():
                if len(var.selector) >= 2:
                    _add_sel(var.selector)

        for sel in self.node_data.variable_selectors:
            _add_sel(sel)

        return entries, upload_ids, tool_ids

    @override
    def _run(self) -> Generator[NodeEventPayload, None, None]:
        frame_id, branch_path = self._resolve_frame_and_branch_path()
        entries, upload_ids, tool_ids = self._collect_variables()
        for fid, grant in self._file_runtime.known_files.items():
            if grant.transfer_method == "tool_file":
                tool_ids.add(fid)
            else:
                upload_ids.add(fid)

        req = rt.InvokeAgentNodeRequest(
            node_id=self.id,
            node_execution_id=self.execution_id,
            frame_id=frame_id,
            iteration_branch_path_json=json.dumps(branch_path).encode()
            if branch_path
            else b"",
            workflow_tool_path=self._path,
            resolved_variables_json=json.dumps(
                {"entries": entries}, ensure_ascii=False, allow_nan=False
            ).encode(),
            granted_upload_file_ids=sorted(upload_ids),
            granted_tool_file_ids=sorted(tool_ids),
        )

        completed_seen = False
        unfinalized_selectors: dict[tuple[str, ...], list[str]] = {}
        try:
            for ev in self._stream_agent_node(req):
                payload: dict[str, Any] = (
                    json.loads(ev.payload_json) if ev.payload_json else {}
                )
                if ev.event_type == "text_chunk":
                    selector = payload.get("selector")
                    if not isinstance(selector, list) or not selector:
                        selector = [self.id, str(payload.get("output_name") or "text")]
                    sel_list = [str(s) for s in selector]
                    is_final = bool(payload.get("is_final", False))
                    if is_final:
                        unfinalized_selectors.pop(tuple(sel_list), None)
                    else:
                        unfinalized_selectors[tuple(sel_list)] = sel_list
                    yield StreamChunkEvent(
                        selector=sel_list,
                        chunk=ev.text,
                        is_final=is_final,
                    )
                elif ev.event_type == "agent_log":
                    yield HostAgentLogPayload(
                        message_id=str(
                            payload.get("message_id") or payload.get("id") or ""
                        ),
                        label=str(payload.get("label") or ""),
                        parent_id=payload.get("parent_id")
                        if isinstance(payload.get("parent_id"), str)
                        else None,
                        error=payload.get("error")
                        if isinstance(payload.get("error"), str)
                        else None,
                        status=str(payload.get("status") or "succeeded"),
                        data=payload.get("data")
                        if isinstance(payload.get("data"), dict)
                        else {},
                        metadata=payload.get("metadata")
                        if isinstance(payload.get("metadata"), dict)
                        else {},
                    )
                elif ev.event_type == "retriever_resources":
                    resources = payload.get("retriever_resources")
                    yield RunRetrieverResourceEvent(
                        retriever_resources=resources
                        if isinstance(resources, list)
                        else [],
                        context=str(payload.get("context") or ""),
                    )
                elif ev.event_type == "pause_requested":
                    reason = ExternalWait.model_validate(payload)
                    if (
                        reason.node_id != self.id
                        or reason.node_execution_id != self.execution_id
                    ):
                        raise ValueError(
                            "External wait does not belong to this execution"
                        )
                    yield PauseRequestedEvent(reason=reason)
                    return
                elif ev.event_type == "completed":
                    completed_seen = True
                    for pending_sel in list(unfinalized_selectors.values()):
                        yield StreamChunkEvent(
                            selector=pending_sel,
                            chunk="",
                            is_final=True,
                        )
                    unfinalized_selectors.clear()
                    for fg in payload.get("file_grants") or ():
                        if isinstance(fg, dict) and fg.get("file_id"):
                            self._file_runtime.register_grant(
                                FileGrantInfo(
                                    file_id=str(fg["file_id"]),
                                    size_bytes=int(fg.get("size_bytes", -1)),
                                    filename=str(fg.get("filename") or ""),
                                    mime_type=str(fg.get("mime_type") or ""),
                                    extension=str(fg.get("extension") or ""),
                                    signed_url=str(fg.get("signed_url") or ""),
                                    transfer_method=str(
                                        fg.get("transfer_method") or "tool_file"
                                    ),
                                    file_type=str(fg.get("file_type") or ""),
                                )
                            )
                    raw_outputs = payload.get("outputs")
                    outputs: dict[str, Any] = {}
                    if isinstance(raw_outputs, dict):
                        for k, v in raw_outputs.items():
                            hydrated = hydrate_runtime_value(v, self._file_ref_factory)
                            outputs[str(k)] = build_segment(hydrated)
                    raw_usage = payload.get("llm_usage")
                    usage = (
                        _parse_usage(json.dumps(raw_usage).encode())
                        if isinstance(raw_usage, dict)
                        else None
                    ) or LLMUsage.empty_usage()
                    status_str = str(payload.get("status") or "succeeded")
                    status = (
                        WorkflowNodeExecutionStatus.SUCCEEDED
                        if status_str == WorkflowNodeExecutionStatus.SUCCEEDED
                        else WorkflowNodeExecutionStatus.FAILED
                    )
                    edge_handle = payload.get("edge_source_handle")
                    yield StreamCompletedEvent(
                        node_run_result=preserve_failure_metadata(
                            NodeRunResult(
                                status=status,
                                inputs=payload.get("inputs")
                                if isinstance(payload.get("inputs"), dict)
                                else {},
                                process_data=payload.get("process_data")
                                if isinstance(payload.get("process_data"), dict)
                                else {},
                                outputs=outputs,
                                metadata=payload.get("metadata")
                                if isinstance(payload.get("metadata"), dict)
                                else {},
                                edge_source_handle=str(edge_handle)
                                if isinstance(edge_handle, str) and edge_handle
                                else "source",
                                error=str(payload.get("error") or ""),
                                error_type=str(payload.get("error_type") or ""),
                                llm_usage=usage,
                            )
                        )
                    )
        except Exception as exc:  # noqa: BLE001
            yield StreamCompletedEvent(
                node_run_result=NodeRunResult(
                    status=WorkflowNodeExecutionStatus.FAILED,
                    inputs={},
                    outputs={},
                    error=str(exc) or "Hosted Agent node failed",
                    error_type="agent_workflow_node_runtime_error",
                )
            )
            return

        if not completed_seen:
            yield StreamCompletedEvent(
                node_run_result=NodeRunResult(
                    status=WorkflowNodeExecutionStatus.FAILED,
                    inputs={},
                    outputs={},
                    error="Hosted Agent stream ended without completion",
                    error_type="agent_workflow_node_runtime_error",
                )
            )


class HostPluginAgentNode(HostAgentNode):
    @classmethod
    @override
    def version(cls) -> str:
        return "1"
