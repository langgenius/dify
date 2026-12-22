from __future__ import annotations

import logging
from collections.abc import Generator, Mapping, Sequence
from functools import singledispatchmethod
from typing import TYPE_CHECKING, Any, override

from core.app.entities.app_invoke_entities import DIFY_RUN_CONTEXT_KEY, DifyRunContext
from core.workflow.agent_log_events import AgentLogEvent, NodeRunAgentLogEvent, node_run_agent_log_event
from core.workflow.system_variables import SystemVariableKey, get_system_text
from graphon.engine_events import NodeEvent
from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionStatus
from graphon.node_events import NodeEventPayload, NodeRunResult, StreamCompletedEvent
from graphon.nodes.base.node import Node
from graphon.nodes.base.variable_template_parser import VariableTemplateParser

from .entities import AgentNodeData
from .exceptions import (
    AgentInvocationError,
    AgentMessageTransformError,
)
from .message_transformer import AgentMessageTransformer
from .runtime_support import AgentRuntimeSupport
from .strategy_protocols import AgentStrategyPresentationProvider, AgentStrategyResolver

if TYPE_CHECKING:
    from graphon.runtime import InitParams, RuntimeState

logger = logging.getLogger(__name__)


def _release_scoped_read_transaction() -> None:
    """End the thread-scoped session's read transaction before the agent streams.

    Resolving the strategy and building parameters and credentials reads tool providers
    through the thread-scoped ``db.session``. SQLAlchemy keeps the transaction it began
    for those reads open until commit or rollback, so without this the connection stays
    ``idle in transaction`` for the whole agent stream, which can last many minutes.

    A session with pending changes is left alone: their fate belongs to whoever made
    them. ``db.session()`` returns the real session because ``scoped_session`` does not
    proxy ``in_transaction()``.

    Precondition: called on the thread that built the node's parameters, after the last
    read the node needs before invoking the strategy.
    Postcondition: if the scoped session had no pending ``new``/``dirty``/``deleted``
    objects, it has no open transaction and its connection is back in the pool; objects
    it loaded are expired and reload on next access. Otherwise nothing changes.
    Failure: errors from ``rollback()`` propagate unchanged.
    """
    from extensions.ext_database import db

    session = db.session()  # guard-ignore: no-new-global-db-session -- releases idle read transaction before streaming
    if session.new or session.dirty or session.deleted:
        return
    if session.in_transaction():
        session.rollback()


class AgentNode(Node[AgentNodeData]):
    node_type = BuiltinNodeTypes.AGENT

    _strategy_resolver: AgentStrategyResolver
    _presentation_provider: AgentStrategyPresentationProvider
    _runtime_support: AgentRuntimeSupport
    _message_transformer: AgentMessageTransformer

    def __init__(
        self,
        node_id: str,
        data: AgentNodeData,
        *,
        init_params: InitParams,
        runtime_state: RuntimeState,
        strategy_resolver: AgentStrategyResolver,
        presentation_provider: AgentStrategyPresentationProvider,
        runtime_support: AgentRuntimeSupport,
        message_transformer: AgentMessageTransformer,
    ) -> None:
        super().__init__(
            node_id=node_id,
            data=data,
            init_params=init_params,
            runtime_state=runtime_state,
        )
        self._strategy_resolver = strategy_resolver
        self._presentation_provider = presentation_provider
        self._runtime_support = runtime_support
        self._message_transformer = message_transformer

    @classmethod
    @override
    def version(cls) -> str:
        return "1"

    @override
    def populate_start_event(self, event) -> None:
        dify_ctx = DifyRunContext.model_validate(self.require_run_context_value(DIFY_RUN_CONTEXT_KEY))
        event.extras["agent_strategy"] = {
            "name": self.node_data.agent_strategy_name,
            "icon": self._presentation_provider.get_icon(
                tenant_id=dify_ctx.tenant_id,
                agent_strategy_provider_name=self.node_data.agent_strategy_provider_name,
            ),
        }

    @override
    @singledispatchmethod
    def _dispatch(  # pyrefly: ignore[missing-override-decorator]
        self, event: NodeEventPayload
    ) -> NodeEvent:
        return super()._dispatch(event)

    @_dispatch.register
    def _dispatch_agent_log(self, event: AgentLogEvent) -> NodeRunAgentLogEvent:
        return node_run_agent_log_event(
            event,
            execution_id=self.execution_id,
            node_id=self._node_id,
            node_type=self.node_type,
        )

    @override
    def _run(self) -> Generator[NodeEventPayload]:
        """Run the Agent node, adding best-effort tool metadata only for evaluation.

        The running node has an execution ID that identifies its streamed logs.
        Normal executions retain their existing tool metadata; a snapshot failure
        during evaluation does not interrupt the Agent invocation.
        """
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
        _release_scoped_read_transaction()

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

    @classmethod
    @override
    def _extract_variable_selector_to_variable_mapping(
        cls,
        *,
        graph_config: Mapping[str, Any],
        node_id: str,
        node_data: AgentNodeData,
    ) -> Mapping[str, Sequence[str]]:
        _ = graph_config  # Explicitly mark as unused
        result: dict[str, Any] = {}
        typed_node_data = node_data
        for parameter_name in typed_node_data.agent_parameters:
            input = typed_node_data.agent_parameters[parameter_name]
            match input.type:
                case "mixed" | "constant":
                    selectors = VariableTemplateParser(str(input.value)).extract_variable_selectors()
                    for selector in selectors:
                        result[selector.variable] = selector.value_selector
                case "variable":
                    result[parameter_name] = input.value

        result = {node_id + "." + key: value for key, value in result.items()}

        return result
