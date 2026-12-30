"""Editor schemas for Dify-specific data, without constructing runtime nodes."""

from dify_runner_core.node_factory import custom_node_class, resolve_version, validate_config
from dify_runner_core.registry import authoring_catalog

from core.workflow.human_input_adapter import adapt_node_config_for_graph
from graphon.enums import BuiltinNodeTypes

LATEST_VERSION = "latest"


def get_node_type_classes_mapping():
    from core.workflow.nodes.agent.authoring import AgentSchema
    from core.workflow.nodes.agent_v2.authoring import DifyAgentSchema
    from core.workflow.nodes.datasource.authoring import DatasourceSchema
    from core.workflow.nodes.human_input_v2.authoring import HumanInputSchema
    from core.workflow.nodes.knowledge_index.authoring import KnowledgeIndexSchema
    from core.workflow.nodes.knowledge_retrieval.authoring import KnowledgeRetrievalSchema
    from services.knowledge_fs.knowledge_retrieval_v2.authoring import KnowledgeRetrievalV2Schema

    return authoring_catalog(
        AgentSchema,
        DatasourceSchema,
        KnowledgeIndexSchema,
        KnowledgeRetrievalSchema,
        HumanInputSchema,
        DifyAgentSchema,
        KnowledgeRetrievalV2Schema,
    )


def resolve_workflow_node_class(*, node_type, node_version, node_data=None):
    if node_type == BuiltinNodeTypes.AGENT and node_data is not None:
        kind = node_data.get("agent_node_kind")
        if kind == "external_a2a":
            from adapters.external_agents.authoring import ExternalAgentSchema

            if node_version != "2":
                raise ValueError("External Agent nodes require version=2.")
            return ExternalAgentSchema
        if kind not in {None, "dify_agent"}:
            raise ValueError(f"Unsupported Agent node kind: {kind}")
        if node_version == "2" and not kind:
            node_version = "1"
    versions = get_node_type_classes_mapping().get(node_type)
    if not versions:
        raise ValueError(f"No class mapping found for node type: {node_type}")
    return resolve_version(node_type, node_version, versions)


def validate_node_config(node):
    def resolve(**kwargs):
        return custom_node_class(kwargs["node_type"]) or resolve_workflow_node_class(**kwargs)

    return validate_config(adapt_node_config_for_graph(node), resolve)
