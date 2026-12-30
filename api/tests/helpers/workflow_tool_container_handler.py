from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Protocol, final, override, runtime_checkable

from dify_runner_core.workflow_tool_container_handler import WorkflowToolContainerHandler as RunnerHandler
from dify_runner_core.workflow_tool_container_handler import WorkflowToolNestedContainerHandler as RunnerNestedHandler

from configs import dify_config
from core.app.app_config.features.file_upload.manager import FileUploadConfigManager
from core.app.apps.base_app_generator import BaseAppGenerator
from core.app.entities.app_invoke_entities import DIFY_RUN_CONTEXT_KEY, InvokeFrom
from core.app.file_access import DatabaseFileAccessController
from core.tools.workflow_as_tool.repository import WorkflowToolSource
from core.workflow.nodes.human_input.boundary import human_input_container_selector
from core.workflow.nodes.human_input.session_binding import default_session_binding
from core.workflow.nodes.human_input_v2.events import (
    NodeRunHumanInputV2FormFilledEvent,
    NodeRunHumanInputV2FormRequiredEvent,
    NodeRunHumanInputV2FormTimeoutEvent,
)
from core.workflow.snippet_start import get_compatible_start_aliases
from core.workflow.system_variables import (
    SystemVariableKey,
    get_all_system_variables,
    system_variable_selector,
)
from core.workflow.variable_pool_initializer import add_node_inputs_to_pool, add_variables_to_pool
from core.workflow.workflow_tool_container_types import WorkflowToolContainerPayload
from factories import file_factory
from graphon.engine.frame import ExecutionFrame
from graphon.engine_events.base import NodeEvent
from graphon.engine_events.node import NodeRunPauseRequestedEvent
from graphon.entities.pause_reason import HitlRequired  # pyrefly: ignore[deprecated] - Legacy HITL remains supported.
from graphon.nodes.start.entities import StartNodeData
from graphon.runtime import RuntimeState, VariablePool
from graphon.runtime.container_state import CustomContainerRunState
from tests.helpers.node_factory import DifyGraphInitContext, DifyNodeFactory
from tests.helpers.node_runtime import build_knowledge_index_files, resolve_dify_run_context

if TYPE_CHECKING:
    from services.knowledge.retrieval.retrieval import KnowledgeRetriever


_file_access_controller = DatabaseFileAccessController()
_FORM_PRESENTATION_EVENTS = (
    NodeRunHumanInputV2FormRequiredEvent,
    NodeRunHumanInputV2FormFilledEvent,
    NodeRunHumanInputV2FormTimeoutEvent,
)
type WorkflowToolEventListenerFactory = Callable[[WorkflowToolSource, str, str], Callable[[NodeEvent], None]]


@runtime_checkable
class _KnowledgeRetrievalNodeFactory(Protocol):
    @property
    def knowledge_retrieval(self) -> KnowledgeRetriever: ...


@final
class WorkflowToolNestedContainerHandler(RunnerNestedHandler):
    """Expose only Dify form events from nested loops and iterations."""

    presentation_events = _FORM_PRESENTATION_EVENTS


@final
class WorkflowToolContainerHandler(RunnerHandler[WorkflowToolSource]):
    """Bind admitted API sources and services to the shared Graphon scheduler."""

    presentation_events = _FORM_PRESENTATION_EVENTS

    @property
    def max_depth(self) -> int:
        """Read the configured limit before creating or restoring a child."""
        return dify_config.WORKFLOW_CALL_MAX_DEPTH

    @override
    def _bind_pause(self, frame: ExecutionFrame, event: NodeRunPauseRequestedEvent) -> None:
        """Associate legacy HITL forms with their outer tool before publishing a pause."""
        # pyrefly: ignore[deprecated] - Legacy HITL remains supported.
        if isinstance(event.reason, HitlRequired):
            # Keep source identity in Graphon; persist form ownership for Dify's response boundary.
            _, form_id = default_session_binding.resolve_form_id_from_session_id(session_id=event.reason.session_id)
            self._root_runtime_state().variable_pool.add(human_input_container_selector(form_id), frame.container_id)

    def _build_factory(
        self,
        *,
        parent_frame: ExecutionFrame,
        source: WorkflowToolSource,
        state: RuntimeState,
        payload: WorkflowToolContainerPayload,
        run_state: CustomContainerRunState,
    ) -> DifyNodeFactory:
        """Inherit admitted parent services; reject factories without retrieval before scheduling."""
        graph_config = source.graph_config
        parent_node = parent_frame.graph.nodes[run_state.node_id]
        run_context = resolve_dify_run_context(parent_node.run_context)
        source_run_context = dict(parent_node.run_context)
        source_run_context[DIFY_RUN_CONTEXT_KEY] = run_context.model_copy(
            update={"app_id": source.app_id, "workflow_tool_invocation_id": run_state.invocation_id}
        )
        parent_factory = parent_frame.graph.node_factory
        if not isinstance(parent_factory, _KnowledgeRetrievalNodeFactory):
            raise TypeError("Workflow tool node factory must provide knowledge retrieval.")
        knowledge_retrieval = parent_factory.knowledge_retrieval
        graph_init_context = DifyGraphInitContext(
            workflow_id=source.workflow_id,
            graph_config=graph_config,
            run_context=source_run_context,
            call_depth=payload.call_depth,
            knowledge_retrieval=knowledge_retrieval,
            knowledge_index_files=(
                parent_factory.knowledge_index_files
                if isinstance(parent_factory, DifyNodeFactory)
                else build_knowledge_index_files()
            ),
            execution_driver=parent_factory.execution_driver if isinstance(parent_factory, DifyNodeFactory) else None,
        )
        human_input_run_context = (
            parent_factory.human_input_run_context
            if isinstance(parent_factory, DifyNodeFactory)
            else parent_node.run_context
        )
        return DifyNodeFactory.from_graph_init_context(
            graph_init_context=graph_init_context,
            runtime_state=state,
            human_input_run_context=human_input_run_context,
            workflow_tools=parent_factory.workflow_tools if isinstance(parent_factory, DifyNodeFactory) else None,
        )

    def _build_variable_pool(
        self,
        *,
        parent_frame: ExecutionFrame,
        source: WorkflowToolSource,
        root_node_id: str,
        payload: WorkflowToolContainerPayload,
        run_state: CustomContainerRunState,
    ) -> VariablePool:
        """Validate caller inputs and file access before returning an isolated child pool."""
        parent_node = parent_frame.graph.nodes[run_state.node_id]
        run_context = resolve_dify_run_context(parent_node.run_context)
        variable_pool = VariablePool()
        for name, value in get_all_system_variables(parent_frame.state.variable_pool).items():
            variable_pool.add(system_variable_selector(name), value)
        add_variables_to_pool(variable_pool, source.environment_variables)

        system_files = file_factory.build_from_mappings(
            mappings=payload.system_files,
            tenant_id=run_context.tenant_id,
            config=FileUploadConfigManager.convert(source.features_dict, is_vision=False),
            strict_type_validation=run_context.invoke_from == InvokeFrom.SERVICE_API,
            access_controller=_file_access_controller,
        )
        variable_pool.add(system_variable_selector(SystemVariableKey.APP_ID), source.app_id)
        variable_pool.add(system_variable_selector(SystemVariableKey.WORKFLOW_ID), source.workflow_id)
        variable_pool.add(system_variable_selector(SystemVariableKey.FILES), list(system_files))

        root_config = next(
            (
                node
                for node in source.graph_config.get("nodes", [])
                if isinstance(node, Mapping) and node.get("id") == root_node_id
            ),
            None,
        )
        if not isinstance(root_config, Mapping) or not isinstance(root_config.get("data"), Mapping):
            raise ValueError(f"Workflow Tool root node {root_node_id} is unavailable")
        root_data = StartNodeData.model_validate(root_config["data"])
        inputs = BaseAppGenerator()._prepare_user_inputs(
            user_inputs=payload.inputs,
            variables=root_data.variables,
            tenant_id=run_context.tenant_id,
            strict_type_validation=run_context.invoke_from == InvokeFrom.SERVICE_API,
        )
        add_node_inputs_to_pool(
            variable_pool,
            node_id=root_node_id,
            inputs=inputs,
            aliases=get_compatible_start_aliases(
                workflow_kind=source.workflow_kind,
                root_node_id=root_node_id,
            ),
        )
        return variable_pool
