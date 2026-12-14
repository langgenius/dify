"""Dependencies shared by execution adapters, supplied by the composition root."""

from __future__ import annotations

from collections.abc import Callable, Generator, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

# pyrefly: ignore[deprecated] - Legacy HITL remains supported.
from graphon.entities.pause_reason import HitlRequired
from graphon.runtime.runtime_state_protocol import ReadOnlyVariablePool
from models import Account, EndUser
from models.agent_runtime_contracts import WorkflowAgentRuntimeBindings
from models.enums import CreatorUserRole, WorkflowRunTriggeredFrom
from models.human_input_contracts import HumanInputFormFactory, PauseFormSnapshot
from models.tool_runtime_contracts import WorkflowToolQueries
from models.workflow import WorkflowAppLogCreatedFrom, WorkflowNodeExecutionTriggeredFrom
from services.human_input.ports import HumanInputFormReader
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.tools.provider_queries import ToolProviders
from services.workflow.contracts import WorkflowSnapshot
from services.workflow.execution.node_queries import ConversationHistory, DatasourceCredentials, RetrieverAttachments

if TYPE_CHECKING:
    from core.callback_handler.workflow_tool_callback_handler import DifyWorkflowCallbackHandler
    from core.tools.__base.tool import Tool
    from core.tools.entities.tool_entities import ToolInvokeMessage
    from core.workflow.nodes.human_input.pause_reason import PauseReason
    from services.file_service import FileService
    from services.workflow.execution.contracts import WorkflowRunDriver
    from services.workflow.persistence import WorkflowExecutionRepository, WorkflowNodeExecutionRepository


class PauseReasonResolver(Protocol):
    def __call__(
        self,
        *,
        # pyrefly: ignore[deprecated] - Legacy HITL remains supported.
        reasons: Sequence[HitlRequired | PauseReason],
        variable_pool: ReadOnlyVariablePool | None,
    ) -> list[PauseReason]: ...


@dataclass(frozen=True, slots=True)
class PipelineDatasetSnapshot:
    id: str
    tenant_id: str
    name: str
    description: str | None
    chunk_structure: str | None
    built_in_field_enabled: bool


class ExecutionContexts(Protocol):
    def pause_forms(
        self, *, tenant_id: str, app_id: str, workflow_run_id: str, form_ids: Sequence[str]
    ) -> list[PauseFormSnapshot]: ...
    def pipeline_workflow(self, *, tenant_id: str, pipeline_id: str, draft: bool) -> WorkflowSnapshot: ...
    def pipeline_dataset(self, *, tenant_id: str, pipeline_id: str) -> PipelineDatasetSnapshot: ...
    def restore_graph(self, workflow: WorkflowSnapshot, workflow_run_id: str | None) -> WorkflowSnapshot: ...
    def workflow(self, *, tenant_id: str, app_id: str, workflow_id: str) -> WorkflowSnapshot: ...


class ExecutionWriterFactory(Protocol):
    def __call__(
        self, *, tenant_id: str, user: Account | EndUser, app_id: str, triggered_from: WorkflowRunTriggeredFrom
    ) -> WorkflowExecutionRepository: ...


class NodeExecutionWriterFactory(Protocol):
    def __call__(
        self,
        *,
        tenant_id: str,
        user: Account | EndUser,
        app_id: str,
        triggered_from: WorkflowNodeExecutionTriggeredFrom,
    ) -> WorkflowNodeExecutionRepository: ...


class WorkflowExecutionLogs(Protocol):
    def record(
        self,
        *,
        tenant_id: str,
        app_id: str,
        workflow_id: str,
        workflow_run_id: str,
        created_from: WorkflowAppLogCreatedFrom,
        created_by_role: CreatorUserRole,
        created_by: str,
    ) -> None: ...


class WorkflowToolInvoker(Protocol):
    """Invoke one workflow tool while keeping persistence ownership outside execution adapters."""

    def __call__(
        self,
        *,
        tool: Tool,
        tool_parameters: dict[str, Any],
        user_id: str,
        workflow_tool_callback: DifyWorkflowCallbackHandler,
        workflow_call_depth: int,
        conversation_id: str | None = None,
        app_id: str | None = None,
        message_id: str | None = None,
    ) -> Generator[ToolInvokeMessage]: ...


class WorkflowRuntime(Protocol):
    """Capabilities needed to execute a graph, including nested Workflow Tools."""

    @property
    def files(self) -> FileService: ...
    @property
    def execution_driver(self) -> WorkflowRunDriver: ...

    @property
    def history(self) -> ConversationHistory: ...
    @property
    def retrieval(self) -> KnowledgeRetriever: ...
    @property
    def attachments(self) -> RetrieverAttachments: ...
    @property
    def datasource_credentials(self) -> DatasourceCredentials: ...
    @property
    def contexts(self) -> ExecutionContexts: ...
    @property
    def logs(self) -> WorkflowExecutionLogs: ...
    @property
    def tools(self) -> WorkflowToolQueries: ...
    @property
    def tool_file_mimetype(self) -> Callable[[str, str], str | None]: ...
    @property
    def tool_providers(self) -> ToolProviders: ...
    @property
    def tool_invoker(self) -> WorkflowToolInvoker: ...
    @property
    def agent_bindings(self) -> WorkflowAgentRuntimeBindings: ...
    @property
    def human_forms(self) -> HumanInputFormFactory: ...
    @property
    def human_form_reader(self) -> HumanInputFormReader: ...
    @property
    def execution_writer(self) -> ExecutionWriterFactory: ...
    @property
    def node_writer(self) -> NodeExecutionWriterFactory: ...
    @property
    def resolve_pause(self) -> PauseReasonResolver: ...
    @property
    def notify_pause(self) -> Callable[[Sequence[object]], None]: ...
