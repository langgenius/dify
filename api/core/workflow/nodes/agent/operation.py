from __future__ import annotations

import logging
from collections.abc import Generator
from typing import TYPE_CHECKING, Any

from core.app.entities.app_invoke_entities import DIFY_RUN_CONTEXT_KEY, DifyRunContext
from core.workflow.nodes.agent.entities import AgentNodeData
from core.workflow.nodes.agent.exceptions import (
    AgentInvocationError,
    AgentMessageTransformError,
)
from core.workflow.nodes.agent.message_transformer import AgentMessageTransformer
from core.workflow.nodes.agent.runtime_support import AgentRuntimeSupport
from core.workflow.system_variables import SystemVariableKey, get_system_text
from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionStatus
from graphon.node_events import NodeEventPayload, NodeRunResult, StreamCompletedEvent

if TYPE_CHECKING:
    from graphon.runtime import InitParams, RuntimeState

from sqlalchemy.orm import Session, sessionmaker

from core.workflow.host_operation import HostOperation
from core.workflow.nodes.agent.plugin_strategy_adapter import (
    PluginAgentStrategyPresentationProvider,
    PluginAgentStrategyResolver,
)

logger = logging.getLogger(__name__)


class PluginStrategyOperation(HostOperation):
    """Resolve credentials and stream plugin messages for a Runner-owned Agent invocation."""

    node_type = BuiltinNodeTypes.AGENT
    node_data: AgentNodeData

    def __init__(
        self,
        node_id: str,
        data: AgentNodeData,
        params: InitParams,
        state: RuntimeState,
        sessions: sessionmaker[Session],
    ) -> None:
        self._initialize(node_id=node_id, data=data, init_params=params, runtime_state=state)
        self._strategy_resolver = PluginAgentStrategyResolver()
        self._presentation_provider = PluginAgentStrategyPresentationProvider()
        self._runtime_support = AgentRuntimeSupport()
        self._message_transformer = AgentMessageTransformer(sessions)

    def invoke(self) -> Generator[NodeEventPayload]:
        """Use the authenticated actor and the stored strategy; emit only log-safe parameters."""
        from core.plugin.impl.exc import PluginDaemonClientSideError

        dify_ctx = DifyRunContext.model_validate(self.require_run_context_value(DIFY_RUN_CONTEXT_KEY))

        try:
            strategy = self._strategy_resolver.resolve(
                tenant_id=dify_ctx.tenant_id,
                agent_strategy_provider_name=self.node_data.agent_strategy_provider_name,
                agent_strategy_name=self.node_data.agent_strategy_name,
            )
        except Exception as e:
            yield StreamCompletedEvent(
                node_run_result=NodeRunResult(
                    status=WorkflowNodeExecutionStatus.FAILED,
                    inputs={},
                    error=f"Failed to get agent strategy: {str(e)}",
                ),
            )
            return

        agent_parameters = strategy.get_parameters()

        parameters = self._runtime_support.build_parameters(
            agent_parameters=agent_parameters,
            variable_pool=self.runtime_state.variable_pool,
            node_data=self.node_data,
            strategy=strategy,
            tenant_id=dify_ctx.tenant_id,
            user_id=dify_ctx.user_id,
            app_id=dify_ctx.app_id,
            invoke_from=dify_ctx.invoke_from,
        )
        parameters_for_log = self._runtime_support.build_parameters(
            agent_parameters=agent_parameters,
            variable_pool=self.runtime_state.variable_pool,
            node_data=self.node_data,
            strategy=strategy,
            tenant_id=dify_ctx.tenant_id,
            user_id=dify_ctx.user_id,
            app_id=dify_ctx.app_id,
            invoke_from=dify_ctx.invoke_from,
            for_log=True,
        )
        available_tools: list[dict[str, Any]] | None = None
        if dify_ctx.capture_agent_evaluation_trace:
            try:
                available_tools = self._runtime_support.build_model_visible_tool_snapshots(
                    agent_parameters=agent_parameters,
                    resolved_parameters=parameters,
                )
            except Exception:
                logger.warning(
                    "Failed to capture model-visible tools for Agent evaluation; continuing without the snapshot",
                    exc_info=True,
                )
        credentials = self._runtime_support.build_credentials(parameters=parameters)

        conversation_id = get_system_text(self.runtime_state.variable_pool, SystemVariableKey.CONVERSATION_ID)

        try:
            message_stream = strategy.invoke(
                params=parameters,
                user_id=dify_ctx.user_id,
                app_id=dify_ctx.app_id,
                conversation_id=conversation_id,
                credentials=credentials,
            )
        except Exception as e:
            error = AgentInvocationError(f"Failed to invoke agent: {str(e)}", original_error=e)
            yield StreamCompletedEvent(
                node_run_result=NodeRunResult(
                    status=WorkflowNodeExecutionStatus.FAILED,
                    inputs=parameters_for_log,
                    error=str(error),
                )
            )
            return

        try:
            yield from self._message_transformer.transform(
                messages=message_stream,
                tool_info={
                    "icon": self._presentation_provider.get_icon(
                        tenant_id=dify_ctx.tenant_id,
                        agent_strategy_provider_name=self.node_data.agent_strategy_provider_name,
                    ),
                    "agent_strategy": self.node_data.agent_strategy_name,
                    **({"available_tools": available_tools} if dify_ctx.capture_agent_evaluation_trace else {}),
                },
                parameters_for_log=parameters_for_log,
                user_id=dify_ctx.user_id,
                tenant_id=dify_ctx.tenant_id,
                conversation_id=conversation_id,
                node_type=self.node_type,
                node_id=self._node_id,
                node_execution_id=self.execution_id,
            )
        except PluginDaemonClientSideError as e:
            transform_error = AgentMessageTransformError(
                f"Failed to transform agent message: {str(e)}", original_error=e
            )
            yield StreamCompletedEvent(
                node_run_result=NodeRunResult(
                    status=WorkflowNodeExecutionStatus.FAILED,
                    inputs=parameters_for_log,
                    error=str(transform_error),
                )
            )
