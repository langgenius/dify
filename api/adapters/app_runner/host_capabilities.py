"""Bind authorized Host operations without constructing a workflow graph or a graph driver."""

from sqlalchemy.orm import Session, sessionmaker

from core.app.entities.app_invoke_entities import DIFY_RUN_CONTEXT_KEY
from graphon.runtime import InitParams, RuntimeState


def retrieve_knowledge(node_id: str, data: dict, params: InitParams, state: RuntimeState):
    from core.app.llm.model_access import build_dify_model_access
    from core.workflow.node_runtime import build_knowledge_fs_node_dependencies
    from services.knowledge_fs.knowledge_retrieval_v2.automatic_metadata_filter import (
        KnowledgeFSAutomaticMetadataFilterExtractor,
    )
    from services.knowledge_fs.knowledge_retrieval_v2.entities import KnowledgeRetrievalV2NodeData
    from services.knowledge_fs.knowledge_retrieval_v2.knowledge_retrieval_v2_node import KnowledgeSearchOperation

    credentials, models = build_dify_model_access(params.run_context[DIFY_RUN_CONTEXT_KEY])
    return KnowledgeSearchOperation(
        node_id,
        KnowledgeRetrievalV2NodeData.model_validate(data),
        init_params=params,
        runtime_state=state,
        metadata_filter_extractor=KnowledgeFSAutomaticMetadataFilterExtractor(
            credentials_provider=credentials,
            model_factory=models,
        ),
        **build_knowledge_fs_node_dependencies(),
    ).invoke()


def bind_agent(
    node_id: str, data: dict, params: InitParams, state: RuntimeState, root_app_id: str, sessions: sessionmaker[Session]
):
    from extensions.ext_application_services import application_services

    if data.get("agent_node_kind") is None:
        from core.workflow.nodes.agent.entities import AgentNodeData
        from core.workflow.nodes.agent.operation import PluginStrategyOperation

        return PluginStrategyOperation(node_id, AgentNodeData.model_validate(data), params, state, sessions)
    if data["agent_node_kind"] == "external_a2a":
        from adapters.external_agents.workflow_node import (
            ExternalAgentNodeData,
            ExternalAgentNodeDependencies,
            ExternalAgentOperation,
            ensure_supported_workflow_owner,
        )

        ensure_supported_workflow_owner(params.run_context[DIFY_RUN_CONTEXT_KEY], root_app_id)
        external = application_services().external_agents
        return ExternalAgentOperation(
            node_id,
            ExternalAgentNodeData.model_validate(data),
            init_params=params,
            runtime_state=state,
            dependencies=ExternalAgentNodeDependencies(
                service=external.runtime,
                store=external.repository,
                bindings=external.repository,
                usage=external.execution_usage,
                now=external.clock.now,
                enqueue=external.enqueue,
                enabled=external.enabled,
                root_app_id=root_app_id,
            ),
        )
    raise ValueError(
        "Legacy internal dify_agent nodes are retired; use pure-workflow AgentLoop or external_a2a."
    )
