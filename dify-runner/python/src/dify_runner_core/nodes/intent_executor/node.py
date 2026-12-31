"""IntentExecutorNode: validates, dispatches, and records LLM tool calls inside workflows."""

from __future__ import annotations

import json
import logging
from collections.abc import Generator, Mapping
from typing import Any, override

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.enums import WorkflowNodeExecutionStatus
from graphon.file import File
from graphon.model_runtime.entities.message_entities import PromptMessageRole
from graphon.node_events.base import NodeEventPayload, NodeRunResult
from graphon.node_events.node import StreamCompletedEvent, VariableUpdatedEvent
from graphon.nodes.base.node import Node
from graphon.nodes.base.variable_template_parser import VariableTemplateParser
from graphon.variables import ObjectVariable
from jsonschema import Draft7Validator, ValidationError

from ...constants import (
    AGENT_CONTEXT_VAR_KEY,
    AGENT_LOOP_OWNER_VAR_KEY,
    AGENT_TOOLSET_VAR_KEY,
    INTENT_EXECUTOR_NODE_TYPE,
)
from ...file_runtime import (
    FileGrantInfo,
    HostFileReferenceFactory,
    HostWorkflowFileRuntime,
)
from ...host_tool import ToolStream, _encode_tool_param_value
from ..agent_loop.entities import (
    AgentContextState,
    ContextEntry,
    ToolBinding,
    ToolCallDecisionAction,
)
from .entities import (
    IntentErrorPolicy,
    IntentExecutionMode,
    IntentExecutorNodeData,
)

logger = logging.getLogger(__name__)


def _parse_tool_call_arguments(raw_args: Any) -> tuple[dict[str, Any] | None, str | None]:
    if isinstance(raw_args, Mapping):
        return dict(raw_args), None
    if raw_args is None or raw_args == "":
        return {}, None
    if isinstance(raw_args, str):
        try:
            parsed = json.loads(raw_args)
        except json.JSONDecodeError as exc:
            return None, f"Invalid JSON arguments: {exc}"
        if not isinstance(parsed, dict):
            return None, "Tool arguments must decode to a JSON object"
        return parsed, None
    return None, "Unsupported tool argument type"


def _truncate_text(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    suffix = f"\n...[truncated {len(text) - limit} chars]"
    return text[: max(0, limit - len(suffix))] + suffix


def _render_template(template: str, pool: Any) -> str:
    if not template or "{{" not in template:
        return template
    parser = VariableTemplateParser(template)
    values: dict[str, Any] = {}
    for selector in parser.extract_variable_selectors():
        seg = pool.get(selector.value_selector)
        values[selector.variable] = seg.text if seg is not None else ""
    return parser.format(values)


class IntentExecutorNode(Node[IntentExecutorNodeData]):
    """Executes (or records HITL rejection of) LLM tool calls with strict ID pairing.

    Preconditions:
    - When ``execution_mode == EXECUTE`` and external tools are called, ``tool_stream``
      is wired to RuntimeHost ``InvokeTool``.
    Postconditions:
    - Every input ``tool_call_id`` produces exactly one ``ToolPromptMessage`` result
      and (when ``auto_append_context`` is enabled inside an ``AgentLoop``) is appended
      to the enclosing ``AgentContextState`` in input call order.
    """

    node_type = INTENT_EXECUTOR_NODE_TYPE

    def __init__(
        self,
        *args: Any,
        tool_stream: ToolStream | None = None,
        path: tuple[str, ...] = (),
        file_runtime: HostWorkflowFileRuntime | None = None,
        file_reference_factory: HostFileReferenceFactory | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._tool_stream = tool_stream
        self._path = path
        self._file_runtime = file_runtime or HostWorkflowFileRuntime()
        self._file_ref_factory = file_reference_factory or HostFileReferenceFactory(
            self._file_runtime
        )

    @classmethod
    @override
    def version(cls) -> str:
        return "1"

    def _enclosing_loop_id(self) -> str:
        seg = self.runtime_state.variable_pool.get(("sys", AGENT_LOOP_OWNER_VAR_KEY))
        return seg.text if seg is not None and seg.text else ""

    def _load_enclosing_context(self, loop_id: str) -> AgentContextState | None:
        if not loop_id:
            return None
        seg = self.runtime_state.variable_pool.get((loop_id, AGENT_CONTEXT_VAR_KEY))
        if seg is None:
            return None
        raw = seg.to_object()
        return AgentContextState.model_validate(raw) if isinstance(raw, Mapping) else None

    def _resolve_tool_bindings(self, loop_id: str) -> dict[str, ToolBinding]:
        bindings: list[ToolBinding] = []
        if self.node_data.use_enclosing_toolset and loop_id:
            seg = self.runtime_state.variable_pool.get((loop_id, AGENT_TOOLSET_VAR_KEY))
            if seg is not None and isinstance(seg.to_object(), list):
                bindings.extend(
                    ToolBinding.model_validate(item) for item in seg.to_object()
                )
        bindings.extend(self.node_data.tools)
        return {binding.name: binding for binding in bindings}

    def _resolve_tool_calls(
        self, context: AgentContextState | None
    ) -> list[dict[str, Any]]:
        if self.node_data.tool_calls_selector:
            seg = self.runtime_state.variable_pool.get(self.node_data.tool_calls_selector)
            if seg is not None:
                raw = seg.to_object()
                if isinstance(raw, list):
                    return [dict(item) for item in raw if isinstance(item, Mapping)]
        if context is not None:
            return context.pending_tool_calls()
        return []

    def _resolve_decisions(self) -> dict[str, Mapping[str, Any]]:
        if not self.node_data.decisions_selector:
            return {}
        seg = self.runtime_state.variable_pool.get(self.node_data.decisions_selector)
        if seg is None:
            return {}
        raw = seg.to_object()
        if isinstance(raw, Mapping):
            return {
                str(k): v for k, v in raw.items() if isinstance(v, Mapping)
            }
        return {}

    def _extract_call_fields(self, raw_call: Mapping[str, Any]) -> tuple[str, str, Any]:
        call_id = str(raw_call.get("id") or "")
        fn = raw_call.get("function")
        if isinstance(fn, Mapping):
            name = str(fn.get("name") or raw_call.get("name") or "")
            args = fn.get("arguments", raw_call.get("arguments"))
        else:
            name = str(raw_call.get("name") or "")
            args = raw_call.get("arguments")
        return call_id, name, args

    def _register_file(self, payload: Mapping[str, Any]) -> File | None:
        file_info = payload.get("file_info")
        if isinstance(file_info, Mapping):
            tfid = str(file_info.get("tool_file_id") or "")
            if tfid:
                self._file_runtime.register_grant(
                    FileGrantInfo(
                        file_id=tfid,
                        size_bytes=int(file_info.get("size") or -1),
                        filename=str(file_info.get("filename") or tfid),
                        mime_type=str(
                            file_info.get("mime_type") or "application/octet-stream"
                        ),
                        extension=str(file_info.get("extension") or ".bin"),
                        signed_url=str(file_info.get("signed_url") or ""),
                        transfer_method="tool_file",
                        file_type=str(file_info.get("type") or ""),
                    )
                )
        raw_file = payload.get("file")
        if isinstance(raw_file, Mapping):
            return self._file_ref_factory.build_from_mapping(mapping=raw_file)
        return None

    def _invoke_binding(
        self,
        *,
        binding: ToolBinding,
        llm_args: dict[str, Any],
    ) -> tuple[str, list[dict[str, Any]], list[File]]:
        if self._tool_stream is None:
            raise ValueError("Host tool stream is not available for IntentExecutor")
        # Merge host-bound parameters without allowing LLM args to overwrite them.
        merged_params: dict[str, Any] = dict(llm_args)
        for key, value in binding.bound_parameters.items():
            if isinstance(value, str) and "{{" in value:
                merged_params[key] = _render_template(
                    value, self.runtime_state.variable_pool
                )
            else:
                merged_params[key] = value
        encoded = _encode_tool_param_value(merged_params)
        req = rt.InvokeToolRequest(
            node_id=self.id,
            workflow_tool_path=self._path,
            provider_type=binding.provider_type.value,
            provider=binding.provider_id,
            tool_name=binding.resolved_tool_name(),
            tool_binding_id=binding.id,
            parameters_json=json.dumps(
                encoded, ensure_ascii=False, allow_nan=False
            ).encode("utf-8"),
        )
        text_parts: list[str] = []
        json_parts: list[dict[str, Any]] = []
        files: list[File] = []
        for event in self._tool_stream(req):
            payload: dict[str, Any] = (
                json.loads(event.payload_json) if event.payload_json else {}
            )
            if event.event_type == "text":
                text_parts.append(event.text)
            elif event.event_type == "json" and event.payload_json:
                obj = payload.get("json_object") if isinstance(payload, dict) else payload
                if isinstance(obj, dict):
                    json_parts.append(obj)
                text_parts.append(json.dumps(obj, ensure_ascii=False))
            elif event.event_type in ("link", "image_link", "binary_link", "file"):
                if event.text:
                    text_parts.append(event.text)
                if payload:
                    maybe_file = self._register_file(payload)
                    if maybe_file is not None:
                        files.append(maybe_file)
            elif event.event_type == "variable" and event.payload_json:
                val = payload.get("variable_value")
                if val is not None:
                    text_parts.append(
                        val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)
                    )
        combined = "\n".join(part for part in text_parts if part)
        limit = min(self.node_data.max_output_chars, binding.max_output_chars)
        return _truncate_text(combined, limit), json_parts, files

    @override
    def _run(self) -> Generator[NodeEventPayload, None, None]:
        loop_id = self._enclosing_loop_id()
        context = self._load_enclosing_context(loop_id)
        bindings = self._resolve_tool_bindings(loop_id)
        tool_calls = self._resolve_tool_calls(context)
        decisions = self._resolve_decisions()
        step_index = 0
        if loop_id:
            step_seg = self.runtime_state.variable_pool.get((loop_id, "step_index"))
            if step_seg is not None and isinstance(step_seg.to_object(), int):
                step_index = int(step_seg.to_object())
        run_seg = self.runtime_state.variable_pool.get(("sys", "workflow_run_id"))
        turn_id = run_seg.text if run_seg is not None and run_seg.text else ""

        results: list[dict[str, Any]] = []
        all_files: list[File] = []
        new_entries: list[ContextEntry] = []
        all_succeeded = True
        executed_count = 0

        default_rejection = _render_template(
            self.node_data.rejection_reason_template,
            self.runtime_state.variable_pool,
        )

        for idx, raw_call in enumerate(tool_calls):
            call_id, tool_name, raw_args = self._extract_call_fields(raw_call)
            decision = decisions.get(call_id)
            action = (
                ToolCallDecisionAction(str(decision.get("action", "approve")))
                if decision is not None
                else (
                    ToolCallDecisionAction.REJECT
                    if self.node_data.execution_mode == IntentExecutionMode.REJECT_ALL
                    else ToolCallDecisionAction.APPROVE
                )
            )

            entry_id = (
                context.next_entry_id(idx) if context is not None else f"tool:{idx}"
            )

            if action == ToolCallDecisionAction.REJECT:
                reason = (
                    str(decision.get("reason") or default_rejection)
                    if decision is not None
                    else default_rejection
                )
                content_text = f"Tool call rejected: {reason}"
                all_succeeded = False
                results.append(
                    {
                        "tool_call_id": call_id,
                        "tool_name": tool_name,
                        "status": "rejected",
                        "text": content_text,
                        "error": reason,
                    }
                )
                new_entries.append(
                    ContextEntry(
                        entry_id=entry_id,
                        turn_id=turn_id,
                        step_index=step_index,
                        role=PromptMessageRole.TOOL,
                        content=content_text,
                        tool_call_id=call_id,
                        name=tool_name,
                        is_error=True,
                        metadata={"disposition": "rejected"},
                    )
                )
            else:
                binding = bindings.get(tool_name)
                effective_args = (
                    decision.get("arguments", raw_args)
                    if decision is not None and action == ToolCallDecisionAction.EDIT
                    else raw_args
                )
                parsed_args, parse_err = _parse_tool_call_arguments(effective_args)
                error_msg: str | None = None
                if binding is None:
                    error_msg = f"Tool '{tool_name}' is not registered in the active toolset."
                elif parse_err is not None or parsed_args is None:
                    error_msg = parse_err or "Invalid tool arguments"
                else:
                    try:
                        Draft7Validator(binding.llm_parameters).validate(parsed_args)
                    except ValidationError as exc:
                        error_msg = f"Invalid arguments for '{tool_name}': {exc.message}"

                if error_msg is not None:
                    all_succeeded = False
                    if self.node_data.error_policy == IntentErrorPolicy.FAIL_NODE:
                        yield StreamCompletedEvent(
                            node_run_result=NodeRunResult(
                                status=WorkflowNodeExecutionStatus.FAILED,
                                error=error_msg,
                                inputs={"tool_calls": tool_calls},
                            )
                        )
                        return
                    results.append(
                        {
                            "tool_call_id": call_id,
                            "tool_name": tool_name,
                            "status": "error",
                            "text": error_msg,
                            "error": error_msg,
                        }
                    )
                    new_entries.append(
                        ContextEntry(
                            entry_id=entry_id,
                            turn_id=turn_id,
                            step_index=step_index,
                            role=PromptMessageRole.TOOL,
                            content=error_msg,
                            tool_call_id=call_id,
                            name=tool_name,
                            is_error=True,
                        )
                    )
                else:
                    assert binding is not None and parsed_args is not None
                    try:
                        out_text, out_json, out_files = self._invoke_binding(
                            binding=binding,
                            llm_args=parsed_args,
                        )
                        executed_count += 1
                        all_files.extend(out_files)
                        results.append(
                            {
                                "tool_call_id": call_id,
                                "tool_name": tool_name,
                                "status": "succeeded",
                                "text": out_text,
                                "json": out_json,
                            }
                        )
                        new_entries.append(
                            ContextEntry(
                                entry_id=entry_id,
                                turn_id=turn_id,
                                step_index=step_index,
                                role=PromptMessageRole.TOOL,
                                content=out_text,
                                tool_call_id=call_id,
                                name=tool_name,
                                is_error=False,
                            )
                        )
                    except Exception as exc:  # noqa: BLE001 - tool errors are returned to the model when configured
                        all_succeeded = False
                        err_text = f"Tool '{tool_name}' failed: {exc}"
                        if self.node_data.error_policy == IntentErrorPolicy.FAIL_NODE:
                            yield StreamCompletedEvent(
                                node_run_result=NodeRunResult(
                                    status=WorkflowNodeExecutionStatus.FAILED,
                                    error=err_text,
                                    inputs={"tool_calls": tool_calls},
                                )
                            )
                            return
                        results.append(
                            {
                                "tool_call_id": call_id,
                                "tool_name": tool_name,
                                "status": "error",
                                "text": err_text,
                                "error": err_text,
                            }
                        )
                        new_entries.append(
                            ContextEntry(
                                entry_id=entry_id,
                                turn_id=turn_id,
                                step_index=step_index,
                                role=PromptMessageRole.TOOL,
                                content=err_text,
                                tool_call_id=call_id,
                                name=tool_name,
                                is_error=True,
                            )
                        )

        if (
            self.node_data.auto_append_context
            and loop_id
            and context is not None
            and new_entries
        ):
            updated_context = context.append_entries(new_entries)
            yield VariableUpdatedEvent(
                variable=ObjectVariable(
                    id=AGENT_CONTEXT_VAR_KEY,
                    name=AGENT_CONTEXT_VAR_KEY,
                    value=updated_context.model_dump(mode="json"),
                    selector=[loop_id, AGENT_CONTEXT_VAR_KEY],
                )
            )

        yield StreamCompletedEvent(
            node_run_result=NodeRunResult(
                status=WorkflowNodeExecutionStatus.SUCCEEDED,
                inputs={
                    "tool_calls": tool_calls,
                    "execution_mode": self.node_data.execution_mode.value,
                },
                outputs={
                    "results": results,
                    "files": all_files,
                    "all_succeeded": all_succeeded,
                    "executed_count": executed_count,
                    "tool_messages": [e.model_dump(mode="json") for e in new_entries],
                },
            )
        )
