"""Bind authorized Host operations without constructing a workflow graph or a graph driver."""

from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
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
    from extensions.ext_application_services import application_agent_call_launch, application_services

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
    if data["agent_node_kind"] != "dify_agent":
        raise ValueError("Unsupported agent kind")
    from core.workflow.nodes.agent_v2.agent_node import AgentBackendOperation
    from core.workflow.nodes.agent_v2.binding_resolver import WorkflowAgentBindingResolver
    from core.workflow.nodes.agent_v2.entities import DifyAgentNodeData
    from core.workflow.nodes.agent_v2.output_adapter import WorkflowAgentOutputAdapter
    from core.workflow.nodes.agent_v2.runtime_request_builder import WorkflowAgentRuntimeRequestBuilder

    launch = application_agent_call_launch()
    output_files = application_services().agent_call_files.workflow_output_tool_ids if launch else None
    from clients.agent_backend import AgentBackendRunEventAdapter, AgentBackendRunRequestBuilder
    from clients.agent_backend.factory import create_agent_backend_run_client
    from core.workflow.nodes.agent_v2.file_tenant_validator import AgentOutputFileTenantValidator
    from core.workflow.nodes.agent_v2.output_failure_orchestrator import OutputFailureOrchestrator
    from core.workflow.nodes.agent_v2.output_file_rebacker import reback_tool_file_output
    from core.workflow.nodes.agent_v2.output_type_checker import PerOutputTypeChecker
    from core.workflow.nodes.agent_v2.session_store import WorkflowAgentWorkspaceStore

    file_validator = AgentOutputFileTenantValidator(sessions)
    return AgentBackendOperation(
        node_id,
        DifyAgentNodeData.model_validate(data),
        init_params=params,
        runtime_state=state,
        **{
            "root_runtime_state": state,
            "root_graph_config": params.graph_config,
            "binding_resolver": WorkflowAgentBindingResolver(),
            "runtime_request_builder": WorkflowAgentRuntimeRequestBuilder(
                request_builder=AgentBackendRunRequestBuilder(),
                call_launch=launch,
            ),
            "agent_backend_client": create_agent_backend_run_client(
                base_url=dify_config.AGENT_BACKEND_BASE_URL,
                api_token=dify_config.AGENT_BACKEND_API_TOKEN,
                use_fake=dify_config.AGENT_BACKEND_USE_FAKE,
                fake_scenario=dify_config.AGENT_BACKEND_FAKE_SCENARIO,
                stream_read_timeout_seconds=dify_config.AGENT_BACKEND_STREAM_READ_TIMEOUT_SECONDS,
                stream_max_reconnects=dify_config.AGENT_BACKEND_STREAM_MAX_RECONNECTS,
            ),
            "event_adapter": AgentBackendRunEventAdapter(),
            # Agent Files §4.6: reback file outputs from the ToolFile row so
            # downstream metadata is authoritative, not sandbox-provided.
            "output_adapter": WorkflowAgentOutputAdapter(tool_file_rebacker=reback_tool_file_output),
            # Stage 4 §5/§7: per-output validation + failure orchestration. The
            # tenant validator resolves ToolFile (canonical) + UploadFile refs.
            "type_checker": PerOutputTypeChecker(file_validator=file_validator),
            "legacy_output_grants": file_validator.legacy_output_grants,
            "output_file_authority": output_files,
            "failure_orchestrator": OutputFailureOrchestrator(),
            "session_store": WorkflowAgentWorkspaceStore(),
        },
    )
