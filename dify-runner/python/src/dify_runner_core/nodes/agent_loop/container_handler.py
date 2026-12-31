"""Graphon ContainerHandler for AgentLoop with prefix-cache ContextManager & HITL resume."""

from __future__ import annotations

import json
import logging
from typing import Any, final

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.engine.container_handler.protocol import ContainerHandler
from graphon.engine.frame import ExecutionFrame, FrameRegistry
from graphon.engine_events.base import NodeEvent
from graphon.engine_events.node import (
    NodeRunFailedEvent,
    NodeRunSucceededEvent,
    NodeRunVariableUpdatedEvent,
)
from graphon.enums import (
    BuiltinNodeTypes,
    WorkflowNodeExecutionMetadataKey,
    WorkflowNodeExecutionStatus,
)
from graphon.model_runtime.entities.llm_entities import LLMUsage
from graphon.nodes.base.variable_template_parser import VariableTemplateParser
from graphon.nodes.container_effects import (
    ContainerAwaitRequest,
    ContainerExecutionResult,
    ContainerNodeRunResult,
    CustomContainerRequest,
    build_container_value,
)
from graphon.runtime.container_state import (
    ContainerFrameState,
    CustomContainerFrameState,
    CustomContainerRunState,
)
from graphon.runtime.execution import ROOT_FRAME_ID
from graphon.runtime.ready_queue import ResumeTask
from graphon.runtime.runtime_state import RuntimeState
from graphon.runtime.variable_pool import VariablePool
from graphon.utils.condition.processor import ConditionProcessor
from pydantic import BaseModel, Field

from ...capabilities import HostCapabilities
from ...constants import (
    AGENT_CONTEXT_VAR_KEY,
    AGENT_LOOP_END_NODE_TYPE,
    AGENT_LOOP_NODE_TYPE,
    AGENT_LOOP_OWNER_VAR_KEY,
    AGENT_LOOP_START_NODE_TYPE,
    AGENT_SANDBOX_PROVIDER_ID,
    AGENT_TOOLSET_VAR_KEY,
    ToolProviderKind,
)
from .entities import (
    AgentContextState,
    AgentSandboxConfig,
    AgentSkillRef,
    ContextEntry,
    SandboxLifecycleMode,
    ToolBinding,
    estimate_entry_tokens,
)
from .nodes import AgentLoopNode

logger = logging.getLogger(__name__)


class _AgentLoopPersistedState(BaseModel):
    """Serializable payload stored inside Graphon's CustomContainerRunState.payload."""

    kind: str = "agent_loop"
    node_id: str
    root_node_id: str
    max_steps: int
    loop_node_ids: list[str] = Field(default_factory=list)
    tools: list[ToolBinding] = Field(default_factory=list)
    sandbox: AgentSandboxConfig = Field(default_factory=AgentSandboxConfig)
    skills: list[AgentSkillRef] = Field(default_factory=list)
    user_system_prompt: str = ""
    sandbox_prompt: str = ""
    skills_prompt: str = ""
    history_entry_count: int = 0
    persist_in_conversation: bool = False
    expected_epoch: int = 0
    output_selector: list[str] | None = None
    context: AgentContextState
    completed_count: int = 0
    active_step_index: int = 0
    reached_break: bool = False
    usage: dict[str, Any] = Field(default_factory=dict)


def _render_template(template: str, pool: VariablePool) -> str:
    if not template or "{{" not in template:
        return template
    parser = VariableTemplateParser(template)
    values: dict[str, Any] = {}
    for selector in parser.extract_variable_selectors():
        seg = pool.get(selector.value_selector)
        values[selector.variable] = seg.text if seg is not None else ""
    return parser.format(values)


def _extract_selector_value(pool: VariablePool, selector: list[str] | None) -> Any:
    if not selector or len(selector) < 2:
        return None
    seg = pool.get(selector)
    return seg.to_object() if seg is not None else None


@final
class AgentLoopContainerHandler(ContainerHandler):
    """Drives sequential AgentLoop frames while owning the shared prefix-cached context."""

    node_type = AGENT_LOOP_NODE_TYPE

    def __init__(
        self,
        frame_registry: FrameRegistry,
        *,
        capabilities: HostCapabilities | None = None,
    ) -> None:
        self._frame_registry = frame_registry
        self._capabilities = capabilities or HostCapabilities()

    def _root_runtime_state(self) -> RuntimeState:
        return self._frame_registry[ROOT_FRAME_ID].state

    def _load_persisted(self, run_state: CustomContainerRunState) -> _AgentLoopPersistedState:
        return _AgentLoopPersistedState.model_validate_json(run_state.payload)

    def _save_persisted(
        self,
        run_state: CustomContainerRunState,
        state: _AgentLoopPersistedState,
    ) -> CustomContainerRunState:
        updated = run_state.model_copy(
            update={"payload": state.model_dump_json()}
        )
        self._root_runtime_state().put_container_run(updated)
        return updated

    def restore_frame(self, frame_state: ContainerFrameState) -> None:
        """Restore a paused AgentLoop child frame (e.g. after HITL HumanInput v2 resume)."""
        if not isinstance(frame_state, CustomContainerFrameState):
            msg = f"AgentLoop handler cannot restore {frame_state.kind} frame"
            raise TypeError(msg)
        root_state = self._root_runtime_state()
        run_state = root_state.get_container_run(frame_state.parent_invocation_id)
        if not isinstance(run_state, CustomContainerRunState):
            msg = f"AgentLoop frame cannot belong to {run_state.kind} run"
            raise TypeError(msg)
        persisted = self._load_persisted(run_state)
        variable_pool = frame_state.runtime_data.variable_pool
        inherited_parent_pool = isinstance(variable_pool, str)
        if inherited_parent_pool:
            variable_pool = self._frame_registry[run_state.frame_id].state.variable_pool
        frame = self._frame_registry.restore_child(
            frame_id=frame_state.frame_id,
            parent_frame_id=run_state.frame_id,
            container_id=run_state.node_id,
            root_node_id=persisted.root_node_id,
            runtime_data=frame_state.runtime_data,
            variable_pool=variable_pool.model_copy(deep=True),
        )
        if inherited_parent_pool:
            root_state.put_container_frame(
                frame_state.model_copy(
                    update={"runtime_data": frame.state.snapshot_frame()}
                )
            )

    def handle_request(
        self,
        *,
        invocation_id: str,
        request: ContainerAwaitRequest,
    ) -> None:
        """Initialize AgentContextState (hydrating Chatflow history if enabled) and run step 0."""
        if not isinstance(request, CustomContainerRequest):
            msg = f"AgentLoop handler cannot handle {type(request).__name__}"
            raise TypeError(msg)
        root_state = self._root_runtime_state()
        run_state = root_state.get_container_run(invocation_id)
        if not isinstance(run_state, CustomContainerRunState):
            msg = f"AgentLoop handler cannot continue {run_state.kind} run"
            raise TypeError(msg)
        parent_frame = self._frame_registry[run_state.frame_id]
        raw = json.loads(request.payload)
        tools = [ToolBinding.model_validate(item) for item in raw.get("tools", ())]
        sandbox_cfg = AgentSandboxConfig.model_validate(raw.get("sandbox") or {})
        skills = [AgentSkillRef.model_validate(item) for item in raw.get("skills", ())]
        user_system_prompt = _render_template(
            str(raw.get("system_prompt") or ""),
            parent_frame.state.variable_pool,
        )
        system_prompt = user_system_prompt
        sandbox_block = ""
        context_id = str(raw.get("context_id") or raw["node_id"])
        persist_in_conversation_flag = bool(raw.get("persist_in_conversation", False))
        persist_in_conv = persist_in_conversation_flag
        canonical_digest = str(raw.get("canonical_tools_digest") or "")

        # Append deterministic, prefix-cache-stable Sandbox Workspace & Managed Skills
        # context to Zone 1 system prompt when sandbox is enabled.
        if sandbox_cfg.enabled:
            lifecycle_note = (
                "Files in your workspace persist across turns in this conversation."
                if sandbox_cfg.mode == SandboxLifecycleMode.PERSISTENT
                else "This workspace is isolated to the current run."
            )
            sandbox_block = (
                "## Sandbox Workspace\n"
                "You have an isolated Linux sandbox workspace accessible via "
                "`sandbox_exec` (run shell/Python commands), `sandbox_read_file`, "
                f"and `sandbox_write_file`. {lifecycle_note} "
                "Always read and write files using relative paths in your current working directory (`.`); "
                "writing outside the workspace (such as `/tmp` or parent `/workspace`) is blocked by filesystem isolation."
            )
            system_prompt = (
                f"{system_prompt}\n\n{sandbox_block}" if system_prompt else sandbox_block
            )

        # Materialize referenced Managed Skills into the sandbox on AgentLoop start and
        # append a deterministic, prefix-cache-stable skill catalog to Zone 1 system prompt.
        skills_catalog_block = self._init_sandbox_skills(
            node_id=str(raw["node_id"]),
            sandbox=sandbox_cfg,
            skills=skills,
            context_id=context_id,
        )
        if skills_catalog_block:
            system_prompt = (
                f"{system_prompt}\n\n{skills_catalog_block}"
                if system_prompt
                else skills_catalog_block
            )
        import hashlib

        system_sha = hashlib.sha256(system_prompt.encode("utf-8")).hexdigest()

        context, expected_epoch = self._hydrate_context(
            context_id=context_id,
            system_prompt=system_prompt,
            system_prompt_sha256=system_sha,
            canonical_tools_digest=canonical_digest,
            persist_in_conversation=persist_in_conv,
            cache_control_enabled=bool(raw.get("cache_control_enabled", True)),
            max_context_tokens=int(raw.get("max_context_tokens", 128000)),
        )
        history_entry_count = len(context.entries)

        persisted = _AgentLoopPersistedState(
            node_id=str(raw["node_id"]),
            root_node_id=str(raw["root_node_id"]),
            max_steps=int(raw.get("max_steps", 15)),
            loop_node_ids=[str(nid) for nid in raw.get("loop_node_ids", ())],
            tools=tools,
            sandbox=sandbox_cfg,
            skills=skills,
            user_system_prompt=user_system_prompt,
            sandbox_prompt=sandbox_block,
            skills_prompt=skills_catalog_block,
            history_entry_count=history_entry_count,
            persist_in_conversation=persist_in_conv,
            expected_epoch=expected_epoch,
            output_selector=raw.get("output_selector"),
            context=context,
            completed_count=0,
            active_step_index=0,
            reached_break=False,
        )
        run_state = self._save_persisted(run_state, persisted)
        self._start_step_frame(
            parent_frame=parent_frame,
            run_state=run_state,
            persisted=persisted,
            step_index=0,
        )

    def _hydrate_context(
        self,
        *,
        context_id: str,
        system_prompt: str,
        system_prompt_sha256: str,
        canonical_tools_digest: str,
        persist_in_conversation: bool,
        cache_control_enabled: bool,
        max_context_tokens: int,
    ) -> tuple[AgentContextState, int]:
        base_tokens = max(0, len(system_prompt) // 4)
        if (
            persist_in_conversation
            and self._capabilities.conversation_id
            and self._capabilities.load_agent_context is not None
        ):
            snap = self._capabilities.load_agent_context(
                rt.LoadAgentContextRequest(
                    conversation_id=self._capabilities.conversation_id,
                    context_id=context_id,
                )
            )
            if snap.found:
                raw_entries = json.loads(snap.entries_json or b"[]")
                entries = tuple(
                    ContextEntry.model_validate(item) for item in raw_entries
                )
                est_tokens = snap.estimated_tokens or (
                    base_tokens + sum(estimate_entry_tokens(e) for e in entries)
                )
                return (
                    AgentContextState(
                        context_id=context_id,
                        epoch=int(snap.epoch),
                        system_prompt=system_prompt,
                        system_prompt_sha256=system_prompt_sha256,
                        canonical_tools_digest=canonical_tools_digest,
                        entries=entries,
                        committed_entry_count=len(entries),
                        estimated_tokens=est_tokens,
                        max_context_tokens=max_context_tokens,
                        cache_control_enabled=cache_control_enabled,
                    ).complete_pending_tool_calls_as_skipped(),
                    int(snap.epoch),
                )
        return (
            AgentContextState(
                context_id=context_id,
                epoch=0,
                system_prompt=system_prompt,
                system_prompt_sha256=system_prompt_sha256,
                canonical_tools_digest=canonical_tools_digest,
                entries=(),
                committed_entry_count=0,
                estimated_tokens=base_tokens,
                max_context_tokens=max_context_tokens,
                cache_control_enabled=cache_control_enabled,
            ),
            0,
        )

    def _project_context_vars(
        self,
        pool: VariablePool,
        *,
        node_id: str,
        persisted: _AgentLoopPersistedState,
        step_index: int,
    ) -> None:
        """Expose live context state and read-only selectors to inner nodes."""
        ctx = persisted.context
        pool.add((node_id, AGENT_CONTEXT_VAR_KEY), ctx.model_dump(mode="json"))
        pool.add(
            (node_id, AGENT_TOOLSET_VAR_KEY),
            [tool.model_dump(mode="json") for tool in persisted.tools],
        )
        pool.add(("sys", AGENT_LOOP_OWNER_VAR_KEY), node_id)
        pool.add((node_id, "step_index"), step_index)
        pool.add((node_id, "estimated_tokens"), ctx.estimated_tokens)
        pool.add((node_id, "token_utilization"), ctx.token_utilization())
        pool.add((node_id, "last_assistant_text"), ctx.last_assistant_text())
        pool.add((node_id, "pending_tool_calls"), ctx.pending_tool_calls())
        pool.add(
            (node_id, "messages"),
            [entry.model_dump(mode="json") for entry in ctx.entries],
        )

    def _start_step_frame(
        self,
        *,
        parent_frame: ExecutionFrame,
        run_state: CustomContainerRunState,
        persisted: _AgentLoopPersistedState,
        step_index: int,
    ) -> None:
        variable_pool = parent_frame.state.variable_pool.model_copy(deep=True)
        for child_node_id in persisted.loop_node_ids:
            variable_pool.remove([child_node_id])
        self._project_context_vars(
            variable_pool,
            node_id=persisted.node_id,
            persisted=persisted,
            step_index=step_index,
        )
        child_frame_id = f"{run_state.invocation_id}:agent_loop:{step_index}"
        child_frame = self._frame_registry.create_child(
            frame_id=child_frame_id,
            parent_frame_id=parent_frame.frame_id,
            container_id=run_state.node_id,
            root_node_id=persisted.root_node_id,
            variable_pool=variable_pool,
        )
        self._root_runtime_state().put_container_frame(
            CustomContainerFrameState(
                frame_id=child_frame_id,
                parent_invocation_id=run_state.invocation_id,
                runtime_data=child_frame.state.snapshot_frame(copy_variable_pool=False),
            )
        )
        child_frame.scheduler.enqueue_node(persisted.root_node_id)

    def prepare_frame_event(
        self,
        *,
        frame: ExecutionFrame,
        event: NodeEvent,
    ) -> None:
        """Intercept inner context writes, break signals, and attach loop metadata."""
        root_state = self._root_runtime_state()
        frame_state = root_state.get_container_frame(frame.frame_id)
        if not isinstance(frame_state, CustomContainerFrameState):
            msg = f"AgentLoop handler cannot prepare {frame_state.kind} frame"
            raise TypeError(msg)
        run_state = root_state.get_container_run(frame_state.parent_invocation_id)
        if not isinstance(run_state, CustomContainerRunState):
            msg = f"AgentLoop frame cannot belong to {run_state.kind} run"
            raise TypeError(msg)
        persisted = self._load_persisted(run_state)

        # Propagate AgentContextState mutations emitted by inner LLM / IntentExecutor nodes.
        if isinstance(event, NodeRunVariableUpdatedEvent):
            selector = tuple(event.variable.selector)
            if selector == (persisted.node_id, AGENT_CONTEXT_VAR_KEY):
                updated_ctx = AgentContextState.model_validate(
                    event.variable.to_object()
                )
                persisted = persisted.model_copy(update={"context": updated_ctx})
                self._save_persisted(run_state, persisted)
                # Refresh projected read-only selectors in the active child frame immediately
                # so downstream nodes in the SAME step see pending_tool_calls / last_assistant_text!
                self._frame_registry.update_variables(
                    frame.frame_id,
                    [
                        ((persisted.node_id, "estimated_tokens"), updated_ctx.estimated_tokens),
                        ((persisted.node_id, "token_utilization"), updated_ctx.token_utilization()),
                        ((persisted.node_id, "last_assistant_text"), updated_ctx.last_assistant_text()),
                        ((persisted.node_id, "pending_tool_calls"), updated_ctx.pending_tool_calls()),
                        (
                            (persisted.node_id, "messages"),
                            [e.model_dump(mode="json") for e in updated_ctx.entries],
                        ),
                    ],
                )
            elif (
                frame.state.variable_pool.get_variable(event.variable.selector)
                is event.variable
            ):
                parent_pool = self._frame_registry[run_state.frame_id].state.variable_pool
                if (
                    parent_pool is not frame.state.variable_pool
                    and parent_pool.get_variable(event.variable.selector) is not None
                ):
                    self._frame_registry.update_variables(
                        run_state.frame_id,
                        [(event.variable.selector, event.variable)],
                    )

        loop_metadata = {
            WorkflowNodeExecutionMetadataKey.LOOP_ID: run_state.node_id,
            WorkflowNodeExecutionMetadataKey.LOOP_INDEX: persisted.active_step_index,
        }
        current_metadata = event.node_run_result.metadata
        if WorkflowNodeExecutionMetadataKey.LOOP_ID not in current_metadata:
            event.node_run_result.metadata = {**current_metadata, **loop_metadata}

        if (
            isinstance(event, NodeRunSucceededEvent)
            and event.node_type in (AGENT_LOOP_END_NODE_TYPE, BuiltinNodeTypes.LOOP_END)
            and event.node_id in persisted.loop_node_ids
        ):
            persisted = persisted.model_copy(update={"reached_break": True})
            self._save_persisted(run_state, persisted)

    def should_emit(self, *, event: NodeEvent) -> bool:
        """Hide synthetic AgentLoopStart events from external observers."""
        return event.node_type != AGENT_LOOP_START_NODE_TYPE

    def record_frame_failure(
        self,
        *,
        frame: ExecutionFrame,
        event: NodeRunFailedEvent,
    ) -> None:
        root_state = self._root_runtime_state()
        frame_state = root_state.get_container_frame(frame.frame_id)
        if not isinstance(frame_state, CustomContainerFrameState):
            msg = f"AgentLoop handler cannot fail {frame_state.kind} frame"
            raise TypeError(msg)
        root_state.put_container_frame(
            frame_state.model_copy(update={"errors": (*frame_state.errors, event.error)})
        )

    def complete_frame_if_ready(self, frame: ExecutionFrame) -> None:
        """Finalize one AgentLoop step, advancing to step N+1 or completing the container."""
        if not frame.scheduler.is_execution_complete():
            return
        root_state = self._root_runtime_state()
        frame_state = root_state.get_container_frame(frame.frame_id)
        if not isinstance(frame_state, CustomContainerFrameState):
            msg = f"AgentLoop handler cannot complete {frame_state.kind} frame"
            raise TypeError(msg)
        run_state = root_state.get_container_run(frame_state.parent_invocation_id)
        if not isinstance(run_state, CustomContainerRunState):
            msg = f"AgentLoop frame cannot belong to {run_state.kind} run"
            raise TypeError(msg)
        parent_frame = self._frame_registry[run_state.frame_id]
        persisted = self._load_persisted(run_state)
        try:
            self._finish_step(
                frame=frame,
                frame_state=frame_state,
                parent_frame=parent_frame,
                run_state=run_state,
                persisted=persisted,
            )
        finally:
            root_state.pop_container_frame(frame.frame_id)
            self._frame_registry.remove(frame.frame_id)

    def _finish_step(
        self,
        *,
        frame: ExecutionFrame,
        frame_state: CustomContainerFrameState,
        parent_frame: ExecutionFrame,
        run_state: CustomContainerRunState,
        persisted: _AgentLoopPersistedState,
    ) -> None:
        accumulated_usage = (
            LLMUsage.model_validate(persisted.usage)
            if persisted.usage
            else LLMUsage.empty_usage()
        ).plus(frame.state.llm_usage)
        completed_count = persisted.completed_count + 1
        # Clear volatile Zone 3 ephemeral tail between steps.
        cleaned_ctx = persisted.context.clear_ephemeral_tail()
        persisted = persisted.model_copy(
            update={
                "completed_count": completed_count,
                "context": cleaned_ctx,
                "usage": accumulated_usage.model_dump(mode="json"),
            }
        )

        if frame_state.errors:
            self._save_persisted(run_state, persisted)
            self._enqueue_result(
                parent_frame=parent_frame,
                invocation_id=run_state.invocation_id,
                result=self._build_terminal_result(
                    persisted=persisted,
                    usage=accumulated_usage,
                    status=WorkflowNodeExecutionStatus.FAILED,
                    error=frame_state.errors[0],
                    frame=frame,
                ),
            )
            return

        node = parent_frame.graph.nodes[run_state.node_id]
        break_met = persisted.reached_break
        if isinstance(node, AgentLoopNode) and node.node_data.break_conditions:
            _, _, met = ConditionProcessor().process_conditions(
                variable_pool=frame.state.variable_pool,
                conditions=node.node_data.break_conditions,
                operator=node.node_data.logical_operator,
            )
            break_met = break_met or met

        # Auto-complete any unresolved tool calls from this step as skipped so
        # the next step (or next Chatflow turn) never fails pairing validation.
        settled_ctx = cleaned_ctx.complete_pending_tool_calls_as_skipped()
        if settled_ctx is not cleaned_ctx:
            persisted = persisted.model_copy(update={"context": settled_ctx})

        if break_met or completed_count >= persisted.max_steps:
            persisted = persisted.model_copy(update={"reached_break": break_met})
            self._save_persisted(run_state, persisted)
            self._persist_context_if_enabled(persisted)
            self._settle_sandbox_if_enabled(persisted)
            self._enqueue_result(
                parent_frame=parent_frame,
                invocation_id=run_state.invocation_id,
                result=self._build_terminal_result(
                    persisted=persisted,
                    usage=accumulated_usage,
                    status=WorkflowNodeExecutionStatus.SUCCEEDED,
                    error=None,
                    frame=frame,
                ),
            )
            return

        next_index = completed_count
        persisted = persisted.model_copy(update={"active_step_index": next_index})
        run_state = self._save_persisted(run_state, persisted)
        self._start_step_frame(
            parent_frame=parent_frame,
            run_state=run_state,
            persisted=persisted,
            step_index=next_index,
        )

    def _init_sandbox_skills(
        self,
        *,
        node_id: str,
        sandbox: AgentSandboxConfig,
        skills: list[AgentSkillRef],
        context_id: str,
    ) -> str:
        """Initialize referenced Managed Skills into the sandbox workspace on start."""
        if not skills:
            return ""
        materialized: list[dict[str, Any]] = []
        if sandbox.enabled and self._capabilities.tool_stream is not None:
            req = rt.InvokeToolRequest(
                node_id=node_id,
                provider_type=ToolProviderKind.SANDBOX.value,
                provider=AGENT_SANDBOX_PROVIDER_ID,
                tool_name="sandbox_lifecycle",
                tool_binding_id="sandbox_lifecycle",
                parameters_json=json.dumps(
                    {
                        "action": "init",
                        "__sandbox_mode__": sandbox.mode.value,
                        "__sandbox_context_id__": context_id,
                        "__sandbox_idle_ttl__": sandbox.idle_hibernate_seconds,
                        "__sandbox_skill_ids__": [s.skill_id for s in skills],
                    },
                    ensure_ascii=False,
                ).encode("utf-8"),
            )
            try:
                for event in self._capabilities.tool_stream(req):
                    if event.event_type == "json" and event.payload_json:
                        payload = json.loads(event.payload_json)
                        obj = (
                            payload.get("json_object")
                            if isinstance(payload, dict)
                            else payload
                        )
                        if isinstance(obj, dict) and isinstance(obj.get("skills"), list):
                            materialized = [
                                item for item in obj["skills"] if isinstance(item, dict)
                            ]
            except Exception:
                logger.warning("AgentLoop sandbox skill initialization failed", exc_info=True)

        if not materialized:
            materialized = [
                {
                    "name": s.name or s.skill_id,
                    "display_name": s.display_name or s.name or s.skill_id,
                    "description": s.description,
                    "path": f".skills/{s.name or s.skill_id}",
                }
                for s in skills
            ]

        ordered = sorted(materialized, key=lambda item: str(item.get("name") or ""))
        lines = [
            "## Available Managed Skills (initialized in sandbox)",
            "Read `.skills/<name>/SKILL.md` with `sandbox_read_file` or run bundled scripts with `sandbox_exec` when a task matches a skill:",
        ]
        for item in ordered:
            name = str(item.get("name") or "")
            desc = str(item.get("description") or "").strip()
            path = str(item.get("path") or f".skills/{name}")
            files = item.get("files")
            file_note = (
                f" (files: {', '.join(str(f) for f in files[:8])})"
                if isinstance(files, list) and files
                else ""
            )
            lines.append(
                f"- `{name}` (`{path}/SKILL.md`): {desc or 'Workspace managed skill'}{file_note}"
            )
        return "\n".join(lines)

    def _settle_sandbox_if_enabled(self, persisted: _AgentLoopPersistedState) -> None:
        """Hibernate persistent Chatflow sandboxes or clean up ephemeral Workflow sandboxes."""
        if not persisted.sandbox.enabled or self._capabilities.tool_stream is None:
            return
        action = (
            "hibernate"
            if persisted.sandbox.mode == SandboxLifecycleMode.PERSISTENT
            and self._capabilities.conversation_id
            else "cleanup"
        )
        req = rt.InvokeToolRequest(
            node_id=persisted.node_id,
            provider_type=ToolProviderKind.SANDBOX.value,
            provider=AGENT_SANDBOX_PROVIDER_ID,
            tool_name="sandbox_lifecycle",
            tool_binding_id="sandbox_lifecycle",
            parameters_json=json.dumps(
                {
                    "action": action,
                    "__sandbox_mode__": persisted.sandbox.mode.value,
                    "__sandbox_context_id__": persisted.context.context_id,
                    "__sandbox_idle_ttl__": persisted.sandbox.idle_hibernate_seconds,
                },
                ensure_ascii=False,
            ).encode("utf-8"),
        )
        try:
            for _ in self._capabilities.tool_stream(req):
                pass
        except Exception:
            logger.warning("AgentLoop sandbox settlement (%s) failed", action, exc_info=True)

    def _persist_context_if_enabled(self, persisted: _AgentLoopPersistedState) -> None:
        if (
            not persisted.persist_in_conversation
            or not self._capabilities.conversation_id
            or self._capabilities.save_agent_context is None
        ):
            return
        ctx = persisted.context
        entries_payload = json.dumps(
            [entry.model_dump(mode="json") for entry in ctx.entries],
            ensure_ascii=False,
        ).encode("utf-8")
        self._capabilities.save_agent_context(
            rt.SaveAgentContextRequest(
                conversation_id=self._capabilities.conversation_id,
                context_id=ctx.context_id,
                epoch=ctx.epoch,
                expected_epoch=persisted.expected_epoch,
                system_prompt_sha256=ctx.system_prompt_sha256,
                canonical_tools_digest=ctx.canonical_tools_digest,
                entries_json=entries_payload,
                committed_entry_count=len(ctx.entries),
                estimated_tokens=ctx.estimated_tokens,
                message_id=self._capabilities.message_id,
            )
        )

    def _build_terminal_result(
        self,
        *,
        persisted: _AgentLoopPersistedState,
        usage: LLMUsage,
        status: WorkflowNodeExecutionStatus,
        error: str | None,
        frame: ExecutionFrame,
    ) -> ContainerExecutionResult:
        ctx = persisted.context
        text_output = ctx.last_assistant_text()
        if persisted.output_selector:
            selected = _extract_selector_value(
                frame.state.variable_pool, persisted.output_selector
            )
            if selected is not None:
                text_output = str(selected)
        outputs = {
            "text": build_container_value(text_output),
            "steps": build_container_value(persisted.completed_count),
            "messages": build_container_value(
                [entry.model_dump(mode="json") for entry in ctx.entries]
            ),
            "estimated_tokens": build_container_value(ctx.estimated_tokens),
            "context_epoch": build_container_value(ctx.epoch),
        }
        tools_summary = []
        for tool in sorted(persisted.tools, key=lambda item: item.name):
            tool_item = {
                "name": tool.name,
                "provider_type": tool.provider_type.value,
                "provider_id": tool.provider_id,
                "description": tool.description,
                "parameters": tool.llm_parameters,
            }
            tool_item["tokens"] = max(
                1, len(json.dumps(tool_item, ensure_ascii=False)) // 4
            )
            tools_summary.append(tool_item)

        system_sections: list[dict[str, Any]] = []
        if persisted.user_system_prompt:
            system_sections.append(
                {
                    "kind": "system",
                    "label": "System Prompt",
                    "content": persisted.user_system_prompt,
                    "tokens": max(1, len(persisted.user_system_prompt) // 4),
                }
            )
        if persisted.sandbox_prompt:
            system_sections.append(
                {
                    "kind": "sandbox",
                    "label": "Sandbox Workspace",
                    "content": persisted.sandbox_prompt,
                    "tokens": max(1, len(persisted.sandbox_prompt) // 4),
                }
            )
        if persisted.skills_prompt:
            system_sections.append(
                {
                    "kind": "skills",
                    "label": "Managed Skills",
                    "content": persisted.skills_prompt,
                    "tokens": max(1, len(persisted.skills_prompt) // 4),
                }
            )
        if not system_sections and ctx.system_prompt:
            system_sections.append(
                {
                    "kind": "system",
                    "label": "System Prompt",
                    "content": ctx.system_prompt,
                    "tokens": max(1, len(ctx.system_prompt) // 4),
                }
            )

        sys_tokens = sum(int(sec["tokens"]) for sec in system_sections)
        tools_tokens = sum(int(t["tokens"]) for t in tools_summary)
        history_count = min(max(0, persisted.history_entry_count), len(ctx.entries))

        layout_entries: list[dict[str, Any]] = [
            {
                "entry_id": entry.entry_id,
                "turn_id": entry.turn_id,
                "step_index": entry.step_index,
                "role": entry.role.value,
                "name": entry.name,
                "tool_call_id": entry.tool_call_id,
                "is_error": entry.is_error,
                "is_history": idx < history_count,
                "estimated_tokens": estimate_entry_tokens(entry),
                "content": entry.content,
                "tool_calls": list(entry.tool_calls),
            }
            for idx, entry in enumerate(ctx.entries)
        ]

        prompt_layout: dict[str, Any] = {
            "context_id": ctx.context_id,
            "epoch": ctx.epoch,
            "cache_control_enabled": ctx.cache_control_enabled,
            "max_context_tokens": ctx.max_context_tokens,
            "estimated_tokens": ctx.estimated_tokens + tools_tokens,
            "system_prompt": ctx.system_prompt,
            "system_prompt_tokens": sys_tokens,
            "system_sections": system_sections,
            "tools": tools_summary,
            "tools_tokens": tools_tokens,
            "history_entry_count": history_count,
            "entries": layout_entries,
        }

        # Keep process_data safely within the 256 KB node detail ceiling so
        # BatchSaveNodeExecutions never drops the full detail payload on long trajectories.
        encoded_len = len(json.dumps(prompt_layout, ensure_ascii=False).encode("utf-8"))
        if encoded_len > 100_000:
            for item in layout_entries:
                content = item.get("content")
                if isinstance(content, str) and len(content) > 2000:
                    item["content"] = content[:2000] + "\n...[truncated for display]"
                    item["truncated"] = True

        return ContainerExecutionResult(
            metadata={
                "total_steps": persisted.completed_count,
                "context_id": ctx.context_id,
                "context_epoch": ctx.epoch,
                "reached_break": persisted.reached_break,
            },
            steps=persisted.completed_count,
            node_run_result=ContainerNodeRunResult(
                status=status,
                inputs={
                    "max_steps": build_container_value(persisted.max_steps),
                    "context_id": build_container_value(ctx.context_id),
                },
                process_data={
                    "prompt_layout": build_container_value(prompt_layout),
                },
                outputs=outputs,
                llm_usage=usage,
                error=error or "",
            ),
        )

    def _enqueue_result(
        self,
        *,
        parent_frame: ExecutionFrame,
        invocation_id: str,
        result: ContainerExecutionResult,
    ) -> None:
        parent_frame.state.enqueue_ready_task(
            ResumeTask(
                frame_id=parent_frame.frame_id,
                invocation_id=invocation_id,
                result=result,
            )
        )
