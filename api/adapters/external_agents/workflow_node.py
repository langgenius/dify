"""Thin Graphon adapters for External agents; durable business state lives in services."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from hashlib import sha256
from typing import Any, Literal, override
from uuid import uuid4

from pydantic import Field, model_validator

from adapters.external_agents.workflow_wake import (
    _terminal_metadata,
    last_run_inputs,
)
from core.agent.workflow_references import WORKFLOW_VARIABLE_PATTERN, extract_workflow_variable_selectors
from core.app.entities.app_invoke_entities import DIFY_RUN_CONTEXT_KEY, DifyRunContext, InvokeFrom, UserFrom
from core.app.file_access import get_current_file_access_scope, grant_upload_file_access
from core.workflow.system_variables import SystemVariableKey, get_system_text
from graphon.entities.base_node_data import BaseNodeData
from graphon.entities.pause_reason import ExternalWait
from graphon.enums import (
    BuiltinNodeTypes,
    ErrorStrategy,
    NodeType,
    WorkflowNodeExecutionStatus,
)
from graphon.file import File
from graphon.file.enums import FileTransferMethod
from graphon.node_events import NodeEventPayload, NodeRunResult, StreamCompletedEvent
from graphon.node_events.node import PauseRequestedEvent
from graphon.nodes.base.node import Node
from graphon.runtime import InitParams, RuntimeState
from graphon.variables.segments import ArrayFileSegment, FileSegment
from services.agent.prompt_mentions import MentionKind, parse_prompt_mentions
from services.external_agents.contracts import EXTERNAL_AGENT_WAIT_TYPE, ExternalOrigin
from services.external_agents.execution_usage import ExternalExecutionUsageQuery
from services.external_agents.file_profile import render_task_value
from services.external_agents.invocation_service import ExternalInvocationService
from services.external_agents.io_contracts import ExternalActorRole, JsonObject, JsonValue, OutputField
from services.external_agents.output_mapping import normalize_node_defaults
from services.external_agents.runtime_contracts import (
    ExecutionIdentity,
    InvocationDraft,
    InvocationStore,
    LocalState,
    RuntimeError,
    RuntimeScope,
)
from services.external_agents.workflow_runtime import (
    ExternalGraphBinding,
    ExternalNodeJob,
    ExternalOutputDeclaration,
    ExternalWaitConfig,
    ExternalWorkflowRuntime,
    WorkflowBindingReader,
)

logger = logging.getLogger(__name__)


class ExternalAgentNodeData(BaseNodeData):
    type: NodeType = BuiltinNodeTypes.AGENT
    version: str = "2"
    agent_node_kind: Literal["external_a2a"] = "external_a2a"
    agent_binding: ExternalGraphBinding = Field(default_factory=ExternalGraphBinding)
    agent_task: str = ""
    agent_declared_outputs: tuple[ExternalOutputDeclaration, ...] = ()
    external_wait: ExternalWaitConfig = Field(default_factory=ExternalWaitConfig)

    @model_validator(mode="before")
    @classmethod
    def validate_raw_job(cls, value: object) -> object:
        data = value.model_dump(exclude_unset=True) if isinstance(value, BaseNodeData) else value
        if isinstance(data, Mapping):
            if str(data.get("version", "2")) != "2":
                raise ValueError("External nodes require version=2.")
            job = ExternalNodeJob.parse_graph(data)
            retry = data.get("retry_config")
            if isinstance(retry, Mapping) and retry.get("retry_enabled"):
                raise ValueError("External business execution cannot use generic node retries.")
            defaults = data.get("default_value") or []
            raw_defaults = {item["key"]: item.get("value") for item in defaults if isinstance(item, Mapping)}
            job.validate_node_defaults(raw_defaults)
        return data


def workflow_scope(context: DifyRunContext) -> RuntimeScope:
    """Derive provenance from the server-created run context, never from graph input."""
    return RuntimeScope(
        tenant_id=context.tenant_id,
        app_id=context.app_id,
        initiator_id=context.user_id,
        actor_role=ExternalActorRole.ACCOUNT if context.user_from == UserFrom.ACCOUNT else ExternalActorRole.END_USER,
        origin=ExternalOrigin.WORKFLOW_DEBUG
        if context.invoke_from in {InvokeFrom.DEBUGGER, InvokeFrom.VALIDATION}
        else ExternalOrigin.PRODUCTION,
    )


def ensure_supported_workflow_owner(context: DifyRunContext, root_app_id: str | None) -> None:
    """Reject a cross-App delegation before binding lookup, file reads or business I/O."""
    if context.workflow_tool_invocation_id is not None and context.app_id != root_app_id:
        raise RuntimeError(
            "unsupported_profile",
            "External agents inside cross-App Workflow-as-Tool require a future delegated execution profile.",
        )


def _render_task_output_mentions(text: str, output_fields: Mapping[str, OutputField]) -> str:
    """Expand editor output markers in a literal slice of the stored task.

    Known fields use the admitted declaration's name and type. A stale output
    mention degrades to readable text without declaring another field.
    """
    chunks: list[str] = []
    offset = 0
    for mention in parse_prompt_mentions(text):
        if mention.kind == MentionKind.OUTPUT:
            chunks.append(text[offset : mention.start])
            field = output_fields.get(mention.ref_id)
            if field is None:
                chunks.append(mention.label or mention.ref_id)
            else:
                field_type = field.kind.value
                if field.item is not None:
                    field_type = f"{field_type}[{field.item.kind.value}]"
                chunks.append(f"{field.name} ({field_type})")
            offset = mention.end
    chunks.append(text[offset:])
    return "".join(chunks)


def task_parts(task: str, pool, *, output_fields: Sequence[OutputField] = ()) -> tuple[dict, ...]:
    """Build ordered Parts from the stored task, its declarations, and the current pool.

    Output mentions in authored text are rendered once. Variable values remain
    literal, and typed files remain ordered references subject to authorization.
    """
    fields_by_name = {field.name: field for field in output_fields}
    parts: list[dict] = []
    offset = 0
    for match in WORKFLOW_VARIABLE_PATTERN.finditer(task):
        if match.start() > offset:
            parts.append({"text": _render_task_output_mentions(task[offset : match.start()], fields_by_name)})
        selector = tuple(part.strip() for part in match.group(1).split("."))
        segment = pool.get(selector)
        if segment is None:
            raise RuntimeError("input_variable_missing", "An external Task input variable is unavailable.")
        if isinstance(segment, FileSegment | ArrayFileSegment):
            files = (segment.value,) if isinstance(segment, FileSegment) else segment.value
            for file in files:
                kind = {
                    FileTransferMethod.LOCAL_FILE: "upload",
                    FileTransferMethod.REMOTE_URL: "upload",
                    FileTransferMethod.TOOL_FILE: "tool",
                    FileTransferMethod.DATASOURCE_FILE: "datasource",
                }.get(file.transfer_method)
                # A remote URL has a related ID only when backed by a stored copy.
                if kind is None or not file.related_id:
                    raise RuntimeError("invalid_file_reference", "A Task file must be an admitted stored typed File.")
                parts.append({"fileRef": {"file_id": file.related_id, "kind": kind}})
        else:
            parts.append({"text": render_task_value(segment.value)})
        offset = match.end()
    if offset < len(task):
        parts.append({"text": _render_task_output_mentions(task[offset:], fields_by_name)})
    return tuple(parts or ({"text": ""},))


def _graph_value(value: object, field: OutputField) -> object:
    if field.kind == "file":
        if not isinstance(value, dict):
            raise RuntimeError("invalid_stored_file", "The persisted file output is invalid.")
        file = File(**value)
        if file.related_id:
            grant_upload_file_access((file.related_id,))
        return file
    if field.kind == "array" and field.item is not None and isinstance(value, list):
        return [_graph_value(item, field.item) for item in value]
    if field.kind == "object" and isinstance(value, dict):
        children = {child.name: child for child in field.children}
        return {key: _graph_value(item, children[key]) for key, item in value.items() if key in children}
    return value


@dataclass(frozen=True, slots=True, kw_only=True)
class ExternalAgentNodeDependencies:
    """Thread-safe ports captured once by the admitted root graph factory.

    These are long-lived services and immutable admission settings, never a
    Flask proxy, SQL session or child-frame runtime state. The trusted root App
    identity survives nested-frame factory copies and cannot be replaced by a
    delegated source App.
    """

    service: ExternalInvocationService
    store: InvocationStore
    bindings: WorkflowBindingReader
    usage: ExternalExecutionUsageQuery
    now: Callable[[], datetime]
    enqueue: Callable[[], None]
    enabled: bool
    root_app_id: str


class ExternalAgentNode(Node[ExternalAgentNodeData]):
    node_type = BuiltinNodeTypes.AGENT

    def __init__(
        self,
        node_id: str,
        data: ExternalAgentNodeData,
        *,
        init_params: InitParams,
        runtime_state: RuntimeState,
        dependencies: ExternalAgentNodeDependencies,
    ) -> None:
        """Bind one frame to root-captured ports without framework-local lookup.

        Preconditions: the root factory admitted these dependencies and the
        supplied state belongs to this frame. Construction only retains ports;
        execution still revalidates binding ownership and the root App profile.
        """
        super().__init__(node_id=node_id, data=data, init_params=init_params, runtime_state=runtime_state)
        self._runtime = ExternalWorkflowRuntime(dependencies.service, dependencies.store)
        self._store = dependencies.store
        self._bindings = dependencies.bindings
        self._usage, self._now = dependencies.usage, dependencies.now
        self._enqueue = dependencies.enqueue
        self._enabled = dependencies.enabled
        self._default_forbidden = False
        self._root_app_id = dependencies.root_app_id

    @classmethod
    @override
    def version(cls) -> str:
        return "2"

    @property
    @override
    def retry(self) -> bool:
        return False

    @override
    def _get_error_strategy(self):
        strategy = super()._get_error_strategy()
        return None if self._default_forbidden and strategy == ErrorStrategy.DEFAULT_VALUE else strategy

    @override
    def _get_default_value_dict(self) -> dict[str, Any]:
        job = ExternalNodeJob.parse_graph(self.node_data.model_dump(exclude_unset=True))
        return normalize_node_defaults(self.node_data.default_value_dict, job.output_fields())

    @override
    def populate_start_event(self, event) -> None:
        event.extras["agent_node"] = {"version": "2", "agent_node_kind": "external_a2a"}

    def _identity(self, *, epoch: str, job: ExternalNodeJob) -> ExecutionIdentity:
        frames = [
            frame
            for (frame, node_id), execution in self.runtime_state.graph_execution.node_executions.items()
            if node_id == self.id and execution.execution_id == self.execution_id
        ]
        run_id = get_system_text(self.runtime_state.variable_pool, SystemVariableKey.WORKFLOW_EXECUTION_ID)
        if not frames and run_id is None:
            frames = ["root"]
        if len(frames) != 1:
            raise RuntimeError("execution_frame_unavailable", "The external execution frame is unavailable.")
        return ExecutionIdentity(
            execution_id=self.execution_id,
            node_id=self.id,
            frame_id=frames[0],
            binding_epoch=epoch,
            workflow_run_id=run_id,
            conversation_id=get_system_text(self.runtime_state.variable_pool, SystemVariableKey.CONVERSATION_ID),
            workflow_revision=sha256(
                json.dumps(
                    {"job": job.model_dump(mode="json", exclude_unset=True), "epoch": epoch}, sort_keys=True
                ).encode()
            ).hexdigest(),
        )

    @override
    def _run(self) -> Generator[NodeEventPayload]:
        """Run an admitted saved binding or resume its fixed invocation result.

        Valid run context and binding ownership are rechecked before dispatch.
        Success emits a result or an identity-only pause; configuration errors
        emit a failed node event and never create an implicit business retry.
        """
        try:
            context = DifyRunContext.model_validate(self.require_run_context_value(DIFY_RUN_CONTEXT_KEY))
            ensure_supported_workflow_owner(context, self._root_app_id)
            scope = workflow_scope(context)
            if scope.origin == "workflow_debug" and not get_system_text(
                self.runtime_state.variable_pool, SystemVariableKey.WORKFLOW_EXECUTION_ID
            ):
                scope = replace(scope, origin=ExternalOrigin.NODE_DEBUG)
            binding = self._bindings.load_workflow_binding(
                scope, workflow_id=self.init_params.workflow_id, node_id=self.id
            )
            graph_job = ExternalNodeJob.parse_graph(self.node_data.model_dump(exclude_unset=True))
            binding.job.validate_for_publish(
                ExternalGraphBinding(agent_id=binding.agent_id, binding_epoch=binding.binding_epoch)
            )
            if binding.job != graph_job:
                raise RuntimeError("workflow_revision_changed", "The saved external node job has changed.")
            identity = self._identity(epoch=binding.binding_epoch or "", job=binding.job)
            existing = self._store.for_execution(scope, identity)
            if not self._enabled and existing is None:
                raise RuntimeError("external_agents_disabled", "External agents are disabled on this deployment.")
            access = get_current_file_access_scope()
            grants: JsonObject = (
                {}
                if access is None
                else {
                    "granted_upload_file_ids": list[JsonValue](sorted(access.granted_upload_file_ids)),
                    "granted_tool_file_ids": list[JsonValue](sorted(access.granted_tool_file_ids)),
                }
            )
            if scope.origin == "node_debug":
                grants["_node_debug"] = {
                    "workflow_id": self.init_params.workflow_id,
                    "error_strategy": self.error_strategy.value if self.error_strategy else None,
                    "defaults": self.default_value_dict,
                }
            output_fields = binding.job.output_fields()
            draft = InvocationDraft(
                invocation_id=str(uuid4()),
                agent_id=binding.agent_id or "",
                identity=identity,
                message_id=str(uuid4()),
                parts=existing.parts
                if existing is not None
                else task_parts(binding.job.agent_task, self.runtime_state.variable_pool, output_fields=output_fields),
                policy=binding.job.external_wait.policy(),
                declared_outputs=output_fields,
                job=grants,
            )
            result = self._runtime.enter(scope, draft)
            self._enqueue()
            if result.state in {LocalState.WAITING, LocalState.RETRY_PENDING}:
                yield PauseRequestedEvent(
                    reason=ExternalWait(
                        wait_type=EXTERNAL_AGENT_WAIT_TYPE,
                        wait_id=result.invocation_id,
                        node_id=self.id,
                        node_title=self.node_data.title,
                        node_execution_id=identity.execution_id,
                        frame_id=identity.frame_id,
                    )
                )
                return
            invocation = self._store.get(scope, result.invocation_id)
            inputs = last_run_inputs(invocation.parts)
            metadata = _terminal_metadata(
                usage=self._usage,
                invocation=invocation,
                agent_log=result.metadata,
                existing={},
                now=self._now(),
            )
            if result.state == LocalState.SUCCEEDED:
                values = result.outputs or {}
                outputs = {
                    field.name: _graph_value(values[field.name], field)
                    for field in output_fields
                    if field.name in values
                }
                yield StreamCompletedEvent(
                    node_run_result=NodeRunResult(
                        status=WorkflowNodeExecutionStatus.SUCCEEDED,
                        inputs=inputs,
                        outputs=outputs,
                        metadata=metadata,
                        process_data={"external_invocation_id": result.invocation_id},
                    )
                )
            else:
                self._default_forbidden = result.error_code == "ambiguous_output"
                yield StreamCompletedEvent(
                    node_run_result=NodeRunResult(
                        status=WorkflowNodeExecutionStatus.FAILED,
                        inputs=inputs,
                        outputs={},
                        metadata=metadata,
                        error=result.error_message or "External execution ended without a result.",
                        error_type=result.error_code or "external_wait_ended",
                    )
                )
        except (RuntimeError, ValueError) as error:
            yield StreamCompletedEvent(
                node_run_result=NodeRunResult(
                    status=WorkflowNodeExecutionStatus.FAILED,
                    outputs={},
                    error=str(error),
                    error_type=error.code if isinstance(error, RuntimeError) else "external_node_configuration_error",
                )
            )

    @classmethod
    @override
    def _extract_variable_selector_to_variable_mapping(
        cls, *, graph_config: Mapping[str, Any], node_id: str, node_data: ExternalAgentNodeData
    ) -> Mapping[str, Sequence[str]]:
        """Expose Task references using Graphon's single-step editor key contract.

        Preconditions: node_data contains the validated external Task template.
        Postconditions: keys are ``node_id.#selector#`` and selector paths stay
        unchanged, preserving editor input lookup and variable-loading policies.
        Extraction performs no I/O and does not mutate variable state.
        """
        task = node_data.get("agent_task", "")
        return {f"{node_id}.#{'.'.join(selector)}#": selector for selector in extract_workflow_variable_selectors(task)}
