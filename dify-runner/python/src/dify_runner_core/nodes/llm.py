"""Dify-owned LLM node with polling finalization, tool registration, and AgentLoop context mode."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Generator, Mapping, Sequence
from typing import Any, override

from graphon.enums import WorkflowNodeExecutionStatus
from graphon.file import File
from graphon.model_runtime.entities.llm_entities import (
    LLMResult,
    LLMResultChunk,
    LLMStructuredOutput,
    LLMUsage,
)
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    PromptMessage,
    PromptMessageRole,
    PromptMessageTool,
)
from graphon.node_events import NodeEventPayload
from graphon.node_events.base import NodeRunResult
from graphon.node_events.node import (
    StreamChunkEvent,
    StreamCompletedEvent,
    VariableUpdatedEvent,
)
from graphon.nodes.base.variable_template_parser import VariableTemplateParser
from graphon.nodes.llm.entities import LLMNodeData
from graphon.nodes.llm.node import LLMNode
from graphon.nodes.llm.reasoning import split_reasoning
from graphon.nodes.llm.runtime_protocols import LLMPollingCapableProtocol
from graphon.variables import ObjectVariable

from ..constants import (
    AGENT_CONTEXT_VAR_KEY,
    AGENT_LOOP_OWNER_VAR_KEY,
    AGENT_TOOLSET_VAR_KEY,
)
from ..host_chat import HostChat
from .agent_loop.entities import (
    AgentContextState,
    ContextEntry,
    ToolBinding,
    canonical_prompt_tools,
)

logger = logging.getLogger(__name__)


class DifyLLMNodeData(LLMNodeData):
    """LLMNodeData extended with enclosing AgentLoop context & toolset toggles."""

    use_loop_context: bool = False
    use_loop_tools: bool = False
    tool_choice: str | None = None
    parallel_tool_calls: bool | None = None


def _accumulate_tool_calls(
    acc: list[AssistantPromptMessage.ToolCall],
    deltas: Sequence[AssistantPromptMessage.ToolCall],
) -> None:
    """Merge complete or incremental streaming tool_call deltas without duplicating entries.

    Handles both OpenAI/Anthropic chunked argument streaming (where follow-up chunks
    omit ``id``/``name`` or repeat the same ``id`` with partial ``arguments``) and
    providers that emit each completed tool call in a single chunk.
    """
    for tc in deltas:
        existing: AssistantPromptMessage.ToolCall | None = None
        if tc.id:
            existing = next((item for item in acc if item.id == tc.id), None)
        elif acc and not tc.function.name:
            existing = acc[-1]

        if existing is None:
            acc.append(tc.model_copy(deep=True))
        else:
            if tc.function.name and not existing.function.name:
                existing.function.name = tc.function.name
            if tc.type and not existing.type:
                existing.type = tc.type
            if tc.function.arguments:
                # Some providers re-send the full accumulated JSON string; avoid doubling it.
                if (
                    existing.function.arguments
                    and tc.function.arguments.startswith(existing.function.arguments)
                ):
                    existing.function.arguments = tc.function.arguments
                else:
                    existing.function.arguments += tc.function.arguments


_SANDBOX_PROMPT_MARKERS = (
    "\n\n## Sandbox Workspace\n",
    "## Sandbox Workspace\n",
    "\n\n## Available Managed Skills",
    "## Available Managed Skills",
)


def _strip_sandbox_tool_guidance(system_prompt: str) -> str:
    """Remove auto-injected sandbox/skill tool guidance when an LLM has Loop Managed Tools disabled."""
    result = system_prompt
    for marker in _SANDBOX_PROMPT_MARKERS:
        idx = result.find(marker)
        if idx != -1:
            result = result[:idx].rstrip()
    return result


def _render_template(template: str, pool: Any) -> str:
    if not template or "{{" not in template:
        return template
    parser = VariableTemplateParser(template)
    values: dict[str, Any] = {}
    for selector in parser.extract_variable_selectors():
        seg = pool.get(selector.value_selector)
        values[selector.variable] = seg.text if seg is not None else ""
    return parser.format(values)


def _format_tool_calls_summary(normalized_calls: list[dict[str, Any]]) -> str:
    """Format proposed tool calls as concise Markdown for HITL review cards."""
    if not normalized_calls:
        return ""
    lines: list[str] = []
    for call in normalized_calls:
        name = str(call.get("name") or "tool")
        tag = " [HITL]" if call.get("requires_approval") else ""
        raw_args = call.get("arguments")
        args_str = json.dumps(raw_args, ensure_ascii=False) if isinstance(raw_args, dict) else str(raw_args or "")
        if len(args_str) > 300:
            args_str = f"{args_str[:300]}…"
        lines.append(f"- `{name}`{tag}: `{args_str}`")
    return "\n".join(lines)


def _normalize_tool_call(
    tc: AssistantPromptMessage.ToolCall,
    approval_by_name: Mapping[str, bool],
) -> dict[str, Any]:
    raw_args = tc.function.arguments
    parsed_args: Any = raw_args
    if isinstance(raw_args, str) and raw_args.strip():
        try:
            parsed_args = json.loads(raw_args)
        except json.JSONDecodeError:
            parsed_args = raw_args
    return {
        "id": tc.id,
        "type": tc.type,
        "function": {
            "name": tc.function.name,
            "arguments": raw_args,
        },
        "name": tc.function.name,
        "arguments": parsed_args,
        "requires_approval": bool(approval_by_name.get(tc.function.name, False)),
    }


class DifyLLMNode(LLMNode):
    """Dify-owned LLM node lifecycle extensions shared by both runners."""

    @classmethod
    @override
    def version(cls) -> str:
        return "1"

    def __init__(
        self,
        *args: Any,
        polling_finalizer: Callable[[], None],
        agent_options: DifyLLMNodeData | None = None,
        **kwargs: Any,
    ) -> None:
        raw_data = kwargs.get("data")
        if agent_options is None and isinstance(raw_data, Mapping):
            agent_options = DifyLLMNodeData.model_validate(raw_data)
        self._agent_options = agent_options
        super().__init__(*args, **kwargs)
        self._polling_finalizer = polling_finalizer

    def _enclosing_loop_id(self) -> str:
        seg = self.runtime_state.variable_pool.get(("sys", AGENT_LOOP_OWNER_VAR_KEY))
        return seg.text if seg is not None and seg.text else ""

    def _resolve_tool_bindings(self, loop_id: str) -> list[ToolBinding]:
        opts = self._agent_options
        if opts is None or not opts.use_loop_tools or not loop_id:
            return []
        seg = self.runtime_state.variable_pool.get((loop_id, AGENT_TOOLSET_VAR_KEY))
        if seg is not None and isinstance(seg.to_object(), list):
            return [ToolBinding.model_validate(item) for item in seg.to_object()]
        return []

    def _load_agent_context(self, loop_id: str) -> AgentContextState | None:
        if not loop_id:
            return None
        seg = self.runtime_state.variable_pool.get((loop_id, AGENT_CONTEXT_VAR_KEY))
        if seg is None:
            return None
        raw = seg.to_object()
        return AgentContextState.model_validate(raw) if isinstance(raw, Mapping) else None

    @override
    def _run(self) -> Generator:
        opts = self._agent_options
        is_agentic = opts is not None and (opts.use_loop_context or opts.use_loop_tools)
        if not is_agentic:
            yield from super()._run()
            return
        yield from self._run_agentic(opts)

    def _run_agentic(
        self, opts: DifyLLMNodeData
    ) -> Generator[NodeEventPayload, None, None]:
        loop_id = self._enclosing_loop_id()
        context: AgentContextState | None = None
        cache_breakpoints: list[int] = []
        prompt_cache_key: str | None = None
        node_inputs: dict[str, Any] = {}
        usage = LLMUsage.empty_usage()

        try:
            bindings = self._resolve_tool_bindings(loop_id)
            prompt_tools: list[PromptMessageTool] = []
            if bindings:
                prompt_tools, _ = canonical_prompt_tools(bindings)
            approval_by_name = {b.name: b.requires_approval for b in bindings}

            if opts.use_loop_context:
                context = self._load_agent_context(loop_id)
                if context is None:
                    raise ValueError(
                        "LLM node with use_loop_context=True must run inside an AgentLoop"
                    )
                context = context.complete_pending_tool_calls_as_skipped()
                step_index = 0
                step_seg = self.runtime_state.variable_pool.get((loop_id, "step_index"))
                if step_seg is not None and isinstance(step_seg.to_object(), int):
                    step_index = int(step_seg.to_object())

                # On step 0 of a turn, render USER prompt(s) declared on this LLM node
                # (e.g. `{{#sys.query#}}` or `{{#start.input#}}`) into the AgentLoop context.
                if step_index == 0:
                    rendered_user_texts: list[str] = []
                    raw_templates = self.node_data.prompt_template
                    items = raw_templates if isinstance(raw_templates, list) else [raw_templates]
                    for item in items:
                        role = getattr(item, "role", None)
                        raw_text = getattr(item, "text", "") or ""
                        if role == PromptMessageRole.USER and raw_text:
                            rendered = _render_template(
                                raw_text, self.runtime_state.variable_pool
                            ).strip()
                            if rendered:
                                rendered_user_texts.append(rendered)
                    if rendered_user_texts:
                        combined_user_text = "\n\n".join(rendered_user_texts)
                        turn_id = str(
                            (self.runtime_state.variable_pool.get(("sys", "workflow_run_id")) or type("_", (), {"text": ""})()).text
                        )
                        context = context.append_entries(
                            [
                                ContextEntry(
                                    entry_id=context.next_entry_id(),
                                    turn_id=turn_id,
                                    step_index=0,
                                    role=PromptMessageRole.USER,
                                    content=combined_user_text,
                                    metadata={"node_id": self.id},
                                )
                            ]
                        )

                effective_ctx = context
                if not opts.use_loop_tools and effective_ctx.system_prompt:
                    stripped = _strip_sandbox_tool_guidance(effective_ctx.system_prompt)
                    if stripped != effective_ctx.system_prompt:
                        effective_ctx = effective_ctx.model_copy(update={"system_prompt": stripped})

                prompt_messages, cache_breakpoints = effective_ctx.build_prompt_messages(
                    validate_pairing=True
                )
                stop = self._model_instance.stop
                conv_seg = self.runtime_state.variable_pool.get(("sys", "conversation_id"))
                app_seg = self.runtime_state.variable_pool.get(("sys", "app_id"))
                scope_id = (
                    (conv_seg.text if conv_seg is not None and conv_seg.text else "")
                    or (app_seg.text if app_seg is not None and app_seg.text else "run")
                )
                prompt_cache_key = context.prompt_cache_key(scope_id=scope_id)
            else:
                prepared = yield from self._prepare_run_prompt(node_inputs=node_inputs)
                prompt_messages = list(prepared.prompt_messages)
                stop = prepared.stop

            model_instance = self._prepare_model_instance()
            invoke_kwargs: dict[str, Any] = {
                "prompt_messages": prompt_messages,
                "model_parameters": model_instance.parameters,
                "tools": prompt_tools or None,
                "stop": stop,
                "stream": True,
            }
            if isinstance(model_instance, HostChat):
                invoke_kwargs["tool_choice"] = opts.tool_choice
                invoke_kwargs["parallel_tool_calls"] = opts.parallel_tool_calls
                invoke_kwargs["prompt_cache_key"] = prompt_cache_key
                invoke_kwargs["cache_breakpoint_indices"] = cache_breakpoints

            stream_or_result = model_instance.invoke_llm(**invoke_kwargs)

            text_parts: list[str] = []
            tool_calls: list[AssistantPromptMessage.ToolCall] = []
            opaque_body: Any = None

            if isinstance(stream_or_result, LLMResult):
                raw_text = stream_or_result.message.get_text_content()
                if raw_text:
                    text_parts.append(raw_text)
                    yield StreamChunkEvent(
                        selector=[self.id, "text"],
                        chunk=raw_text,
                        is_final=False,
                    )
                tool_calls.extend(stream_or_result.message.tool_calls)
                opaque_body = stream_or_result.message.opaque_body
                if stream_or_result.usage is not None:
                    usage = stream_or_result.usage
            else:
                for chunk in stream_or_result:
                    if not isinstance(chunk, LLMResultChunk):
                        continue
                    delta_msg = chunk.delta.message
                    piece = delta_msg.get_text_content()
                    if piece:
                        text_parts.append(piece)
                        yield StreamChunkEvent(
                            selector=[self.id, "text"],
                            chunk=piece,
                            is_final=False,
                        )
                    if delta_msg.tool_calls:
                        _accumulate_tool_calls(tool_calls, delta_msg.tool_calls)
                    if delta_msg.opaque_body is not None:
                        opaque_body = delta_msg.opaque_body
                    if chunk.delta.usage is not None:
                        usage = chunk.delta.usage

            full_raw_text = "".join(text_parts)
            if self.node_data.reasoning_format == "separated":
                clean_text, reasoning_content = split_reasoning(full_raw_text)
            else:
                clean_text, reasoning_content = full_raw_text, ""

            if text_parts:
                yield StreamChunkEvent(
                    selector=[self.id, "text"],
                    chunk="",
                    is_final=True,
                )

            normalized_calls = [
                _normalize_tool_call(tc, approval_by_name) for tc in tool_calls
            ]
            has_tool_calls = bool(normalized_calls)
            requires_approval = any(
                bool(tc.get("requires_approval")) for tc in normalized_calls
            )
            tool_calls_summary = _format_tool_calls_summary(normalized_calls)
            finish_reason = "tool_calls" if has_tool_calls else "stop"

            if opts.use_loop_context and context is not None and loop_id:
                step_index = 0
                step_seg = self.runtime_state.variable_pool.get((loop_id, "step_index"))
                if step_seg is not None and isinstance(step_seg.to_object(), int):
                    step_index = int(step_seg.to_object())
                run_seg = self.runtime_state.variable_pool.get(("sys", "workflow_run_id"))
                turn_id = run_seg.text if run_seg is not None and run_seg.text else ""
                assistant_entry = ContextEntry(
                    entry_id=context.next_entry_id(),
                    turn_id=turn_id,
                    step_index=step_index,
                    role=PromptMessageRole.ASSISTANT,
                    content=clean_text,
                    tool_calls=tuple(tc.model_dump(mode="json") for tc in tool_calls),
                    opaque_body=opaque_body,
                    metadata={"node_id": self.id},
                )
                updated_context = context.append_entries([assistant_entry])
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
                    inputs=node_inputs,
                    outputs={
                        "text": clean_text,
                        "reasoning_content": reasoning_content,
                        "usage": usage.model_dump(),
                        "tool_calls": normalized_calls,
                        "tool_calls_summary": tool_calls_summary,
                        "has_tool_calls": has_tool_calls,
                        "requires_approval": requires_approval,
                        "finish_reason": finish_reason,
                    },
                    llm_usage=usage,
                )
            )
        except Exception as exc:
            logger.exception("Error while executing agentic LLM node")
            yield StreamCompletedEvent(
                node_run_result=NodeRunResult(
                    status=WorkflowNodeExecutionStatus.FAILED,
                    error=str(exc),
                    inputs=node_inputs,
                    error_type=type(exc).__name__,
                    llm_usage=usage,
                )
            )

    @override
    def _invoke_llm_with_polling(
        self,
        *,
        file_outputs: list[File],
        polling_model: LLMPollingCapableProtocol,
        prompt_messages: Sequence[PromptMessage],
        stop: Sequence[str] | None,
    ) -> Generator[NodeEventPayload | LLMStructuredOutput]:
        try:
            yield from super()._invoke_llm_with_polling(
                file_outputs=file_outputs,
                polling_model=polling_model,
                prompt_messages=prompt_messages,
                stop=stop,
            )
        finally:
            self._polling_finalizer()
