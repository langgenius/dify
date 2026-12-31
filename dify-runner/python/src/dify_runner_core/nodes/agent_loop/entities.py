"""Domain models and prefix-cache-optimized ContextManager for AgentLoop nodes.

Invariants:
- ``AgentContextState.entries`` is strictly append-only within an epoch; mutations return
  a new ``AgentContextState`` and never edit earlier entries in place.
- ``canonical_prompt_tools`` produces a deterministic, name-sorted tool schema list and
  SHA-256 digest so LLM prefix caches stay warm across loop steps and Chatflow turns.
- ``validate_tool_call_pairing`` guarantees every ``assistant`` tool call ID has a
  corresponding ``tool`` message before the next model request is constructed.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Any, Literal

from graphon.entities.base_node_data import BaseNodeData
from graphon.enums import NodeType
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    PromptMessage,
    PromptMessageRole,
    PromptMessageTool,
    SystemPromptMessage,
    ToolPromptMessage,
    UserPromptMessage,
)
from graphon.nodes.llm.node import split_reasoning
from graphon.utils.condition.entities import Condition
from pydantic import BaseModel, ConfigDict, Field

from ...constants import (
    AGENT_LOOP_END_NODE_TYPE,
    AGENT_LOOP_NODE_TYPE,
    AGENT_LOOP_START_NODE_TYPE,
    AGENT_SANDBOX_PROVIDER_ID,
    ToolProviderKind,
)


class SandboxLifecycleMode(StrEnum):
    """Sandbox workspace lifecycle owned by an AgentLoop."""

    EPHEMERAL = "ephemeral"
    PERSISTENT = "persistent"


class AgentSandboxConfig(BaseModel):
    """Native sandbox capability attached directly to an AgentLoop container."""

    model_config = ConfigDict(frozen=True)

    enabled: bool = False
    mode: SandboxLifecycleMode = SandboxLifecycleMode.EPHEMERAL
    idle_hibernate_seconds: int = Field(default=300, ge=10, le=86400)
    command_timeout_seconds: int = Field(default=60, ge=5, le=600)
    requires_approval: bool = False


class AgentSkillRef(BaseModel):
    """Reference to a workspace Managed Skill initialized into the sandbox on start."""

    model_config = ConfigDict(frozen=True)

    skill_id: str = Field(min_length=1)
    name: str = ""
    display_name: str = ""
    description: str = ""
    version_id: str | None = None


class ToolCallDecisionAction(StrEnum):
    """Per-call HITL disposition accepted by IntentExecutor."""

    APPROVE = "approve"
    EDIT = "edit"
    REJECT = "reject"


class ToolBinding(BaseModel):
    """Pinned tool registration splitting model-visible schema from host-bound params.

    Invariants:
    - ``llm_parameters`` defines the JSON Schema exposed to the LLM.
    - ``bound_parameters`` are injected from workflow/host scope and never overridden
      by model-generated arguments.
    """

    model_config = ConfigDict(frozen=True)

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = ""
    provider_type: ToolProviderKind = ToolProviderKind.BUILTIN
    provider_id: str = ""
    tool_name: str = ""
    llm_parameters: dict[str, Any] = Field(
        default_factory=lambda: {"type": "object", "properties": {}, "required": []}
    )
    bound_parameters: dict[str, Any] = Field(default_factory=dict)
    requires_approval: bool = False
    max_calls_per_run: int | None = Field(default=None, ge=1)
    max_output_chars: int = Field(default=16000, ge=256)

    def resolved_tool_name(self) -> str:
        """Return the underlying provider tool identifier."""
        return self.tool_name or self.name

    def to_prompt_tool(self) -> PromptMessageTool:
        """Project this binding into a canonical model-facing tool schema."""
        schema = _canonicalize_json(self.llm_parameters)
        if not isinstance(schema, dict) or schema.get("type") != "object":
            schema = {"type": "object", "properties": {}, "required": []}
        return PromptMessageTool(
            name=self.name,
            description=self.description,
            parameters=schema,
        )


def _canonicalize_json(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(k): _canonicalize_json(value[k]) for k in sorted(value.keys(), key=str)}
    if isinstance(value, list):
        return [_canonicalize_json(item) for item in value]
    return value


def canonical_prompt_tools(
    bindings: Sequence[ToolBinding],
) -> tuple[list[PromptMessageTool], str]:
    """Return deterministically sorted PromptMessageTools and their SHA-256 digest."""
    ordered = sorted(bindings, key=lambda b: (b.name, b.id))
    prompt_tools = [binding.to_prompt_tool() for binding in ordered]
    canonical_payload = json.dumps(
        [tool.model_dump(mode="json") for tool in prompt_tools],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    digest = hashlib.sha256(canonical_payload).hexdigest()
    return prompt_tools, digest


class ContextEntry(BaseModel):
    """Single immutable message entry in the AgentLoop append-only trajectory ledger."""

    model_config = ConfigDict(frozen=True)

    entry_id: str
    turn_id: str = ""
    step_index: int = 0
    role: PromptMessageRole
    content: str | list[dict[str, Any]] | None = ""
    tool_calls: tuple[dict[str, Any], ...] = ()
    tool_call_id: str | None = None
    name: str | None = None
    opaque_body: Any = None
    is_error: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)

    def to_prompt_message(self) -> PromptMessage:
        """Convert this ledger entry into a typed Graphon PromptMessage."""
        if self.role == PromptMessageRole.SYSTEM:
            return SystemPromptMessage(content=self.content or "", name=self.name)
        if self.role == PromptMessageRole.USER:
            return UserPromptMessage(content=self.content or "", name=self.name)
        if self.role == PromptMessageRole.ASSISTANT:
            calls = [
                AssistantPromptMessage.ToolCall.model_validate(tc)
                for tc in self.tool_calls
            ]
            return AssistantPromptMessage(
                content=self.content,
                name=self.name,
                tool_calls=calls,
                opaque_body=self.opaque_body,
            )
        if self.role == PromptMessageRole.TOOL:
            return ToolPromptMessage(
                content=self.content or "",
                tool_call_id=self.tool_call_id or "",
                name=self.name,
            )
        msg = f"Unsupported prompt message role: {self.role}"
        raise ValueError(msg)


def estimate_entry_tokens(entry: ContextEntry) -> int:
    """Fast deterministic token heuristic (approx. 4 chars per token)."""
    raw = json.dumps(
        {
            "role": entry.role.value,
            "content": entry.content,
            "tool_calls": entry.tool_calls,
            "tool_call_id": entry.tool_call_id,
        },
        ensure_ascii=False,
    )
    return max(1, len(raw) // 4)


DEFAULT_SKIPPED_TOOL_CALL_MESSAGE = "Tool call skipped: not executed in the previous step."


def validate_tool_call_pairing(entries: Sequence[ContextEntry]) -> None:
    """Verify every assistant tool_call_id has a matching subsequent tool result.

    Raises:
        ValueError: If an assistant tool_call_id is unresolved before the next
            non-tool message or at the tail of the ledger.
    """
    pending_ids: list[str] = []
    for entry in entries:
        if entry.role == PromptMessageRole.TOOL:
            if entry.tool_call_id and entry.tool_call_id in pending_ids:
                pending_ids.remove(entry.tool_call_id)
        else:
            if pending_ids:
                missing = ", ".join(pending_ids)
                msg = f"Unresolved tool_call_id(s) before {entry.role.value} message: {missing}"
                raise ValueError(msg)
            if entry.role == PromptMessageRole.ASSISTANT and entry.tool_calls:
                pending_ids = [
                    str(tc.get("id", ""))
                    for tc in entry.tool_calls
                    if isinstance(tc, Mapping) and tc.get("id")
                ]
    if pending_ids:
        missing = ", ".join(pending_ids)
        msg = f"Unresolved tool_call_id(s) at end of context before LLM invocation: {missing}"
        raise ValueError(msg)


class AgentContextState(BaseModel):
    """Serializable, prefix-cache-optimized context ledger owned by an AgentLoop run.

    Zone layout:
    - Zone 1 (Static Prefix): ``system_prompt`` + canonical tool schemas (Breakpoint #1).
    - Zone 2 (Append-Only Trajectory): ``entries`` (Rolling Breakpoint #2 at tail).
    - Zone 3 (Ephemeral Tail): ``ephemeral_tail`` (cleared after each loop step).
    """

    model_config = ConfigDict(frozen=True)

    context_id: str = "default"
    epoch: int = 0
    system_prompt: str = ""
    system_prompt_sha256: str = ""
    canonical_tools_digest: str = ""
    entries: tuple[ContextEntry, ...] = ()
    ephemeral_tail: tuple[ContextEntry, ...] = ()
    committed_entry_count: int = 0
    estimated_tokens: int = 0
    max_context_tokens: int = 128000
    cache_control_enabled: bool = True

    def next_entry_id(self, offset: int = 0) -> str:
        return f"e{self.epoch}:{len(self.entries) + offset}"

    def append_entries(self, new_entries: Sequence[ContextEntry]) -> AgentContextState:
        """Append entries strictly to the tail without mutating earlier entries."""
        if not new_entries:
            return self
        added_tokens = sum(estimate_entry_tokens(entry) for entry in new_entries)
        return self.model_copy(
            update={
                "entries": (*self.entries, *new_entries),
                "estimated_tokens": self.estimated_tokens + added_tokens,
            }
        )

    def with_ephemeral_tail(self, ephemeral: Sequence[ContextEntry]) -> AgentContextState:
        """Attach volatile per-step messages outside the cached Zone 1/2 prefix."""
        return self.model_copy(update={"ephemeral_tail": tuple(ephemeral)})

    def clear_ephemeral_tail(self) -> AgentContextState:
        if not self.ephemeral_tail:
            return self
        return self.model_copy(update={"ephemeral_tail": ()})

    def reset_with_summary(
        self,
        *,
        summary_text: str,
        keep_last_n: int = 0,
        turn_id: str = "",
        step_index: int = 0,
    ) -> AgentContextState:
        """Start a new compaction epoch with an optional summary and retained tail."""
        next_epoch = self.epoch + 1
        retained: list[ContextEntry] = []
        if summary_text:
            retained.append(
                ContextEntry(
                    entry_id=f"e{next_epoch}:0",
                    turn_id=turn_id,
                    step_index=step_index,
                    role=PromptMessageRole.USER,
                    content=summary_text,
                    metadata={"compaction_summary": True},
                )
            )
        if keep_last_n > 0 and self.entries:
            tail = self.entries[-keep_last_n:]
            retained.extend(tail)
        sys_tokens = max(0, len(self.system_prompt) // 4)
        total_tokens = sys_tokens + sum(estimate_entry_tokens(e) for e in retained)
        return self.model_copy(
            update={
                "epoch": next_epoch,
                "entries": tuple(retained),
                "ephemeral_tail": (),
                "committed_entry_count": 0,
                "estimated_tokens": total_tokens,
            }
        )

    def pending_tool_calls(self) -> list[dict[str, Any]]:
        """Return unresolved tool calls from the most recent assistant message."""
        if not self.entries:
            return []
        resolved_ids: set[str] = set()
        assistant_calls: list[dict[str, Any]] = []
        for entry in reversed(self.entries):
            if entry.role == PromptMessageRole.TOOL:
                if entry.tool_call_id:
                    resolved_ids.add(entry.tool_call_id)
            elif entry.role == PromptMessageRole.ASSISTANT:
                assistant_calls = [
                    dict(tc)
                    for tc in entry.tool_calls
                    if str(tc.get("id", "")) not in resolved_ids
                ]
                return assistant_calls
            else:
                return []
        return assistant_calls

    def complete_pending_tool_calls_as_skipped(
        self,
        *,
        reason: str = DEFAULT_SKIPPED_TOOL_CALL_MESSAGE,
        turn_id: str | None = None,
        step_index: int | None = None,
    ) -> AgentContextState:
        """Append synthetic skipped tool results for any unresolved tail tool calls.

        Preserves the append-only prefix-cache invariant and satisfies
        ``validate_tool_call_pairing`` before the next step or turn invokes an LLM.
        """
        pending = self.pending_tool_calls()
        if not pending:
            return self

        source_turn_id = turn_id if turn_id is not None else ""
        source_step_index = step_index if step_index is not None else 0
        if turn_id is None or step_index is None:
            for entry in reversed(self.entries):
                if entry.role == PromptMessageRole.ASSISTANT:
                    if turn_id is None:
                        source_turn_id = entry.turn_id
                    if step_index is None:
                        source_step_index = entry.step_index
                    break

        skipped_entries: list[ContextEntry] = []
        for raw_call in pending:
            call_id = str(raw_call.get("id") or "")
            if not call_id:
                continue
            fn = raw_call.get("function")
            if isinstance(fn, Mapping):
                tool_name = str(fn.get("name") or raw_call.get("name") or "") or None
            else:
                tool_name = str(raw_call.get("name") or "") or None
            skipped_entries.append(
                ContextEntry(
                    entry_id=self.next_entry_id(len(skipped_entries)),
                    turn_id=source_turn_id,
                    step_index=source_step_index,
                    role=PromptMessageRole.TOOL,
                    content=reason,
                    tool_call_id=call_id,
                    name=tool_name,
                    is_error=False,
                    metadata={"disposition": "skipped", "auto_completed": True},
                )
            )
        return self.append_entries(skipped_entries)

    def last_assistant_text(self) -> str:
        """Return the final assistant text content with any <think> reasoning tags stripped."""
        for entry in reversed(self.entries):
            if entry.role == PromptMessageRole.ASSISTANT:
                raw = ""
                if isinstance(entry.content, str):
                    raw = entry.content
                elif isinstance(entry.content, list):
                    raw = "".join(
                        str(part.get("data") or part.get("text") or "")
                        for part in entry.content
                        if isinstance(part, Mapping) and part.get("type") == "text"
                    )
                if raw:
                    clean, _ = split_reasoning(raw)
                    return clean.strip()
                return ""
        return ""

    def build_prompt_messages(
        self, *, validate_pairing: bool = True
    ) -> tuple[list[PromptMessage], list[int]]:
        """Build ordered PromptMessages and 0-based cache breakpoint indices.

        Returns:
            ``(messages, cache_breakpoint_indices)`` where breakpoint indices mark:
            - Breakpoint #1: Zone 1 static system prompt (if non-empty)
            - Breakpoint #2: Tail of Zone 2 append-only trajectory (if non-empty)
        """
        if validate_pairing:
            validate_tool_call_pairing(self.entries)
        messages: list[PromptMessage] = []
        breakpoints: list[int] = []
        if self.system_prompt:
            messages.append(SystemPromptMessage(content=self.system_prompt))
            if self.cache_control_enabled:
                breakpoints.append(len(messages) - 1)
        for entry in self.entries:
            messages.append(entry.to_prompt_message())
        if self.entries and self.cache_control_enabled:
            breakpoints.append(len(messages) - 1)
        for ephemeral in self.ephemeral_tail:
            messages.append(ephemeral.to_prompt_message())
        return messages, breakpoints

    def prompt_cache_key(self, *, scope_id: str) -> str:
        """Return a stable cache routing key scoped by conversation/app and epoch."""
        raw = f"{scope_id}:{self.context_id}:e{self.epoch}:{self.canonical_tools_digest}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

    def token_utilization(self) -> float:
        if self.max_context_tokens <= 0:
            return 0.0
        return round(min(1.0, self.estimated_tokens / self.max_context_tokens), 4)


def builtin_sandbox_tool_bindings(
    sandbox: AgentSandboxConfig,
    *,
    context_id: str = "default",
) -> list[ToolBinding]:
    """Generate deterministic native sandbox tool registrations when sandbox is enabled."""
    if not sandbox.enabled:
        return []
    common_bound = {
        "__sandbox_mode__": sandbox.mode.value,
        "__sandbox_context_id__": context_id,
        "__sandbox_idle_ttl__": sandbox.idle_hibernate_seconds,
        "__sandbox_timeout__": sandbox.command_timeout_seconds,
    }
    return [
        ToolBinding(
            id="sandbox_exec",
            name="sandbox_exec",
            description=(
                "Execute a shell script inside the isolated sandbox workspace. "
                "Use for running Python/bash commands, processing files, and inspecting outputs."
            ),
            provider_type=ToolProviderKind.SANDBOX,
            provider_id=AGENT_SANDBOX_PROVIDER_ID,
            tool_name="sandbox_exec",
            llm_parameters={
                "type": "object",
                "properties": {
                    "script": {
                        "type": "string",
                        "description": "Shell command or multi-line bash script to execute in the workspace.",
                    },
                    "cwd": {
                        "type": "string",
                        "description": "Optional relative subdirectory inside the workspace.",
                    },
                },
                "required": ["script"],
            },
            bound_parameters=common_bound,
            requires_approval=sandbox.requires_approval,
        ),
        ToolBinding(
            id="sandbox_read_file",
            name="sandbox_read_file",
            description="Read UTF-8 text content from a file inside the sandbox workspace.",
            provider_type=ToolProviderKind.SANDBOX,
            provider_id=AGENT_SANDBOX_PROVIDER_ID,
            tool_name="sandbox_read_file",
            llm_parameters={
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Workspace-relative file path to read.",
                    }
                },
                "required": ["path"],
            },
            bound_parameters=common_bound,
            requires_approval=False,
        ),
        ToolBinding(
            id="sandbox_write_file",
            name="sandbox_write_file",
            description="Write UTF-8 text content to a file inside the sandbox workspace, creating parent directories.",
            provider_type=ToolProviderKind.SANDBOX,
            provider_id=AGENT_SANDBOX_PROVIDER_ID,
            tool_name="sandbox_write_file",
            llm_parameters={
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Workspace-relative file path to write.",
                    },
                    "content": {
                        "type": "string",
                        "description": "Full UTF-8 text content to write to the file.",
                    },
                },
                "required": ["path", "content"],
            },
            bound_parameters=common_bound,
            requires_approval=sandbox.requires_approval,
        ),
    ]


class AgentLoopNodeData(BaseNodeData):
    """Configuration for the AgentLoop container node."""

    type: NodeType = AGENT_LOOP_NODE_TYPE
    start_node_id: str
    max_steps: int = Field(default=15, ge=1, le=100)
    system_prompt: str = ""
    tools: list[ToolBinding] = Field(default_factory=list)
    sandbox: AgentSandboxConfig = Field(default_factory=AgentSandboxConfig)
    skills: list[AgentSkillRef] = Field(default_factory=list)
    persist_in_conversation: bool = False
    context_id: str = "default"
    break_conditions: list[Condition] = Field(default_factory=list)
    logical_operator: Literal["and", "or"] = "and"
    output_selector: list[str] | None = None
    cache_control_enabled: bool = True
    max_context_tokens: int = Field(default=128000, ge=1024)


class AgentLoopStartNodeData(BaseNodeData):
    """Internal entry node inside an AgentLoop container."""

    type: NodeType = AGENT_LOOP_START_NODE_TYPE


class AgentLoopEndNodeData(BaseNodeData):
    """Explicit break/exit node inside an AgentLoop container."""

    type: NodeType = AGENT_LOOP_END_NODE_TYPE
