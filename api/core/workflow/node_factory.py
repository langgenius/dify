import importlib
import pkgutil
from collections.abc import Callable, Iterator, Mapping, MutableMapping, Sequence
from copy import copy
from dataclasses import dataclass
from functools import lru_cache, partial
from typing import TYPE_CHECKING, Any, Protocol, cast, final, override

from pydantic import BaseModel, ValidationError
from sqlalchemy import select

from configs import dify_config
from constants.trigger import TRIGGER_NODE_TYPES
from core.app.entities.app_invoke_entities import DIFY_RUN_CONTEXT_KEY, DifyRunContext, UserFrom
from core.app.llm.model_access import build_dify_model_access, fetch_model_config
from core.credit_usage import created_by_from_app_type
from core.db.session_factory import get_session_maker, session_factory
from core.file import remote_fetcher
from core.helper.code_executor.code_executor import (
    CodeExecutionError,
    CodeExecutor,
)
from core.helper.ssrf_proxy import graphon_ssrf_proxy
from core.memory.token_buffer_memory import TokenBufferMemory
from core.model_manager import ModelInstance
from core.prompt.entities.advanced_prompt_entities import MemoryConfig
from core.workflow.human_input_adapter import (
    adapt_node_config_for_graph,
    adapt_node_data_for_graph,
    parse_human_input_delivery_methods,
)
from core.workflow.llm_environment_variable import (
    parse_llm_model_selector,
    resolve_llm_model_config,
    should_resolve_llm_model_selector,
)
from core.workflow.llm_node import DifyLLMNode
from core.workflow.node_runtime import (
    DifyFileReferenceFactory,
    DifyHumanInputNodeRuntime,
    DifyPreparedLLM,
    DifyPreparedPollingLLM,
    DifyPromptMessageSerializer,
    DifyRetrieverAttachmentLoader,
    DifyToolFileManager,
    DifyToolNodeRuntime,
    build_dify_llm_file_saver,
    build_knowledge_fs_node_dependencies,
)
from core.workflow.node_validation_error import format_node_validation_error
from core.workflow.nodes.agent.message_transformer import AgentMessageTransformer
from core.workflow.nodes.agent.plugin_strategy_adapter import (
    PluginAgentStrategyPresentationProvider,
    PluginAgentStrategyResolver,
)
from core.workflow.nodes.agent.runtime_support import AgentRuntimeSupport
from core.workflow.nodes.agent_v2 import DifyAgentNode
from core.workflow.nodes.agent_v2.binding_resolver import WorkflowAgentBindingResolver
from core.workflow.nodes.agent_v2.output_adapter import WorkflowAgentOutputAdapter
from core.workflow.nodes.agent_v2.runtime_request_builder import WorkflowAgentRuntimeRequestBuilder
from core.workflow.nodes.human_input._exc import InvalidConfigError as HumanInputInvalidConfigError
from core.workflow.nodes.human_input.callback import DifyHITLCallback
from core.workflow.nodes.human_input.entities import HumanInputNodeData as DifyHumanInputNodeData
from core.workflow.nodes.human_input.session_binding import paused_v1_form_ids_by_node
from core.workflow.nodes.human_input_v2.node import HumanInputNode as HumanInputV2Node
from core.workflow.nodes.knowledge_index import KNOWLEDGE_INDEX_NODE_TYPE
from core.workflow.system_variables import SystemVariableKey, get_system_text, system_variable_selector
from core.workflow.template_rendering import CodeExecutorJinja2TemplateRenderer
from core.workflow.workflow_tool_node import DifyWorkflowToolNode
from domain.workflow.agent_node import is_dify_agent_node_data
from extensions.application_services.data_sources import build_data_source_credentials
from graphon.entities.base_node_data import BaseNodeData
from graphon.entities.graph_config import NodeConfigDict, NodeConfigDictAdapter
from graphon.entities.pause_reason import HitlRequired  # pyrefly: ignore[deprecated] - Legacy HITL remains supported.
from graphon.enums import BuiltinNodeTypes, NodeExecutionType, NodeType
from graphon.file.file_manager import file_manager
from graphon.graph.graph import NodeFactory
from graphon.model_runtime.memory import PromptMessageMemory
from graphon.model_runtime.model_providers.base.large_language_model import LargeLanguageModel
from graphon.nodes.base.node import Node
from graphon.nodes.code.code_node import CodeExecutorProtocol
from graphon.nodes.code.entities import CodeLanguage
from graphon.nodes.code.limits import CodeNodeLimits
from graphon.nodes.document_extractor import UnstructuredApiConfig
from graphon.nodes.http_request import build_http_request_config
from graphon.nodes.llm.entities import LLMNodeData
from graphon.nodes.parameter_extractor.entities import ParameterExtractorNodeData
from graphon.nodes.question_classifier.entities import QuestionClassifierNodeData
from graphon.nodes.tool.entities import ToolProviderType
from graphon.variables.segments import ArrayObjectSegment, ObjectSegment
from models.model import Conversation
from services.file_service import UploadFileCreator
from services.human_input_v2.composition import WorkflowHumanInputRuntime
from services.knowledge_fs.knowledge_retrieval_v2.automatic_metadata_filter import (
    KnowledgeFSAutomaticMetadataFilterExtractor,
)
from services.knowledge_fs.knowledge_retrieval_v2.entities import KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE

if TYPE_CHECKING:
    from adapters.agent_call_launch import AgentCallLaunchGateway
    from adapters.external_agents.workflow_node import ExternalAgentNodeDependencies
    from core.app.apps.workflow_app_runner import WorkflowRunDriver
    from core.tools.workflow_as_tool.tool import WorkflowTool
    from core.workflow.nodes.agent_v2.output_file_access import WorkflowOutputFileAuthority
    from graphon.runtime import InitParams, RuntimeState
    from services.knowledge.retrieval.retrieval import KnowledgeRetriever

LATEST_VERSION = "latest"
_START_NODE_TYPES: frozenset[NodeType] = frozenset(
    (BuiltinNodeTypes.START, BuiltinNodeTypes.DATASOURCE, *TRIGGER_NODE_TYPES)
)


@dataclass(frozen=True, slots=True)
class DifyGraphInitContext:
    """Explicit graph-init values owned by the workflow layer.

    Dify is gradually removing direct `InitParams` construction from its
    production call sites. Keep the translation here until `graphon` exposes an
    equivalent explicit API.
    """

    workflow_id: str
    graph_config: Mapping[str, Any]
    run_context: Mapping[str, Any]
    call_depth: int
    knowledge_retrieval: "KnowledgeRetriever"
    knowledge_index_files: UploadFileCreator
    execution_driver: "WorkflowRunDriver | None" = None

    def to_graph_init_params(self) -> "InitParams":
        from graphon.runtime import InitParams

        return InitParams(
            workflow_id=self.workflow_id,
            graph_config=self.graph_config,
            run_context=self.run_context,
            call_depth=self.call_depth,
        )


def _import_node_package(package_name: str, *, excluded_modules: frozenset[str] = frozenset()) -> None:
    package = importlib.import_module(package_name)
    for _, module_name, _ in pkgutil.walk_packages(package.__path__, package.__name__ + "."):
        if module_name in excluded_modules:
            continue
        importlib.import_module(module_name)


@lru_cache(maxsize=1)
def register_nodes() -> None:
    """Import production node modules so they self-register with ``Node``."""
    _import_node_package("graphon.nodes")
    _import_node_package("core.workflow.nodes")
    _import_node_package("services.knowledge_fs.knowledge_retrieval_v2")


def get_node_type_classes_mapping() -> Mapping[NodeType, Mapping[str, type[Node]]]:
    """Return a read-only snapshot of the current production node registry.

    The workflow layer owns node bootstrap because it must compose built-in
    `graphon.nodes.*` implementations with workflow-local nodes under
    `core.workflow.nodes.*`. Keeping this import side effect here avoids
    reintroducing registry bootstrapping into lower-level graph primitives.
    """
    register_nodes()
    return Node.get_node_type_classes_mapping()


def resolve_workflow_node_class(
    *,
    node_type: NodeType,
    node_version: str,
    node_data: Mapping[str, Any] | BaseNodeData | None = None,
) -> type[Node]:
    """Resolve the production node class for the requested type/version."""
    if node_type == BuiltinNodeTypes.AGENT and node_data is not None:
        kind = node_data.get("agent_node_kind")
        if kind == "external_a2a":
            from adapters.external_agents.workflow_node import ExternalAgentNode

            if node_version != "2":
                raise ValueError("External Agent nodes require version=2.")
            return ExternalAgentNode
        if kind == "dify_agent" and node_version == DifyAgentNode.version():
            # The native and External Agent share a Graphon registry slot.
            return DifyAgentNode
        if kind not in {None, "dify_agent"}:
            raise ValueError(f"Unsupported Agent node kind: {kind}")
    node_mapping = get_node_type_classes_mapping().get(node_type)
    if not node_mapping:
        raise ValueError(f"No class mapping found for node type: {node_type}")

    # Historical Agent nodes used version=2 for their tool-parameter format.
    # Only the explicit kind marker identifies the newer Dify Agent node.
    if (
        node_data is not None
        and node_type == BuiltinNodeTypes.AGENT
        and node_version == "2"
        and not is_dify_agent_node_data(node_data)
    ):
        node_version = "1"

    latest_node_class = node_mapping.get(LATEST_VERSION)
    matched_node_class = node_mapping.get(node_version)
    node_class = matched_node_class or latest_node_class
    if not node_class:
        raise ValueError(f"No latest version class found for node type: {node_type}")
    return node_class


def is_start_node_type(node_type: NodeType) -> bool:
    """Return True when the node type can serve as a workflow entry point."""
    return node_type in _START_NODE_TYPES


def get_default_root_node_id(graph_config: Mapping[str, Any]) -> str:
    """Resolve the default entry node for a persisted top-level workflow graph.

    This workflow-layer helper depends on start-node semantics defined by
    `is_start_node_type`, so it intentionally lives next to the node registry
    instead of in the raw `graphon.entities.graph_config` schema module.
    """
    nodes = graph_config.get("nodes")
    if not isinstance(nodes, list):
        raise ValueError("nodes in workflow graph must be a list")

    for node in nodes:
        if not isinstance(node, Mapping):
            continue

        if node.get("type") == "custom-note":
            continue

        node_id = node.get("id")
        data = node.get("data")
        if not isinstance(node_id, str) or not isinstance(data, Mapping):
            continue

        node_type = data.get("type")
        if isinstance(node_type, str) and is_start_node_type(node_type):
            return node_id

    raise ValueError("Unable to determine default root node ID from workflow graph")


class _LazyNodeTypeClassesMapping(MutableMapping[NodeType, Mapping[str, type[Node]]]):
    """Mutable dict-like view over the current node registry."""

    def __init__(self) -> None:
        self._cached_snapshot: dict[NodeType, Mapping[str, type[Node]]] = {}
        self._cached_version = -1
        self._deleted: set[NodeType] = set()
        self._overrides: dict[NodeType, Mapping[str, type[Node]]] = {}

    def _snapshot(self) -> dict[NodeType, Mapping[str, type[Node]]]:
        current_version = Node.get_registry_version()
        if self._cached_version != current_version:
            self._cached_snapshot = dict(get_node_type_classes_mapping())
            self._cached_version = current_version
        if not self._deleted and not self._overrides:
            return self._cached_snapshot

        snapshot = {key: value for key, value in self._cached_snapshot.items() if key not in self._deleted}
        snapshot.update(self._overrides)
        return snapshot

    @override
    def __getitem__(self, key: NodeType) -> Mapping[str, type[Node]]:
        return self._snapshot()[key]

    @override
    def __setitem__(self, key: NodeType, value: Mapping[str, type[Node]]) -> None:
        self._deleted.discard(key)
        self._overrides[key] = value

    @override
    def __delitem__(self, key: NodeType) -> None:
        if key in self._overrides:
            del self._overrides[key]
            return
        if key in self._cached_snapshot:
            self._deleted.add(key)
            return
        raise KeyError(key)

    @override
    def __iter__(self) -> Iterator[NodeType]:
        return iter(self._snapshot())

    @override
    def __len__(self) -> int:
        return len(self._snapshot())


# Keep the canonical node-class mapping in the workflow layer that also bootstraps
# legacy `core.workflow.nodes.*` registrations.
NODE_TYPE_CLASSES_MAPPING: MutableMapping[NodeType, Mapping[str, type[Node]]] = _LazyNodeTypeClassesMapping()


type LLMCompatibleNodeData = LLMNodeData | QuestionClassifierNodeData | ParameterExtractorNodeData


def fetch_memory(
    *,
    conversation_id: str | None,
    app_id: str,
    node_data_memory: MemoryConfig | None,
    model_instance: ModelInstance,
) -> TokenBufferMemory | None:
    """Build prompt memory for node construction without requiring Flask-local state."""
    if not node_data_memory or not conversation_id:
        return None

    # Node construction can happen in graph initialization paths where Flask's
    # app context is not active. Use the app-configured session factory instead
    # of resolving db.engine through Flask-SQLAlchemy's current_app proxy.
    with session_factory.create_session() as session:
        stmt = select(Conversation).where(Conversation.app_id == app_id, Conversation.id == conversation_id)
        conversation = session.scalar(stmt)
        if not conversation:
            return None

    return TokenBufferMemory(conversation=conversation, model_instance=model_instance)


class DefaultWorkflowCodeExecutor:
    def execute(
        self,
        *,
        language: CodeLanguage,
        code: str,
        inputs: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        return CodeExecutor.execute_workflow_code_template(
            language=language,
            code=code,
            inputs=inputs,
        )

    def is_execution_error(self, error: Exception) -> bool:
        return isinstance(error, CodeExecutionError)


class _NodeClassResolver(Protocol):
    def __call__(self, *, node_type: NodeType, node_version: str, node_data: BaseNodeData) -> type[Node]: ...


@dataclass(frozen=True, slots=True)
class _AgentCallPorts:
    """Only the admitted graph's native delegation ports may cross frame boundaries."""

    launch: "AgentCallLaunchGateway | None" = None
    output_files: "WorkflowOutputFileAuthority | None" = None


def _paused_v1_form_ids_from_runtime_state(runtime_state: "RuntimeState") -> Mapping[str, str]:
    """Read the paused v1 form ids a resumed run still has to adopt.

    The engine clears ``graph_execution.pause_reasons`` when a resumed run starts,
    before Loop / Iteration / Workflow Tool child frames build their nodes, so the
    mapping is captured while the restored state still carries the reasons. States
    without a restored execution (test doubles) map to nothing.
    """
    execution = getattr(runtime_state, "graph_execution", None)
    reasons = getattr(execution, "pause_reasons", None)
    if not isinstance(reasons, list):
        return {}
    return paused_v1_form_ids_by_node(
        [
            (reason.node_id, reason.session_id)
            for reason in reasons
            if isinstance(reason, HitlRequired)  # pyrefly: ignore[deprecated] - Legacy HITL remains supported.
        ]
    )


@final
class DifyNodeFactory(NodeFactory):
    """
    Default implementation of NodeFactory that resolves node classes from the live registry.
    """

    @classmethod
    def from_graph_init_context(
        cls,
        *,
        graph_init_context: DifyGraphInitContext,
        runtime_state: "RuntimeState",
        human_input_run_context: Mapping[str, Any] | DifyRunContext | None = None,
        use_workflow_tool_containers: bool = True,
        workflow_tools: dict[str, "WorkflowTool"] | None = None,
    ) -> "DifyNodeFactory":
        """Construct the node factory from the graph's explicit runtime dependencies."""
        return cls(
            init_params=graph_init_context.to_graph_init_params(),
            runtime_state=runtime_state,
            human_input_run_context=human_input_run_context,
            use_workflow_tool_containers=use_workflow_tool_containers,
            knowledge_retrieval=graph_init_context.knowledge_retrieval,
            knowledge_index_files=graph_init_context.knowledge_index_files,
            execution_driver=graph_init_context.execution_driver,
            workflow_tools=workflow_tools,
        )

    def __init__(
        self,
        init_params: "InitParams",
        runtime_state: "RuntimeState",
        knowledge_retrieval: "KnowledgeRetriever",
        knowledge_index_files: UploadFileCreator,
        human_input_run_context: Mapping[str, Any] | DifyRunContext | None = None,
        use_workflow_tool_containers: bool = True,
        workflow_tools: dict[str, "WorkflowTool"] | None = None,
        execution_driver: "WorkflowRunDriver | None" = None,
        external_agent_dependencies: "ExternalAgentNodeDependencies | None" = None,
        agent_call_ports: _AgentCallPorts | None = None,
        root_runtime_state: "RuntimeState | None" = None,
        root_graph_config: Mapping[str, Any] | None = None,
        paused_v1_form_ids: Mapping[str, str] | None = None,
    ) -> None:
        """Compose frame-local nodes while retaining root lineage and captured ports.

        Pre: init params and runtime state belong to the same run; External
        graphs require an admitted application context or already captured ports.
        Post: children retain root lineage and Agent ports without resolving
        Flask-local state; graphs without External nodes stay context-free.

        """
        self.init_params = init_params
        self.runtime_state = runtime_state
        self._knowledge_retrieval = knowledge_retrieval
        self._knowledge_index_files = knowledge_index_files
        self._root_runtime_state = root_runtime_state if root_runtime_state is not None else runtime_state
        self._root_graph_config = root_graph_config if root_graph_config is not None else init_params.graph_config
        self._paused_v1_form_ids = (
            dict(paused_v1_form_ids)
            if paused_v1_form_ids is not None
            else _paused_v1_form_ids_from_runtime_state(self._root_runtime_state)
        )
        self._dify_context = self._resolve_dify_context(init_params.run_context)
        self._use_workflow_tool_containers = use_workflow_tool_containers
        self._execution_driver = execution_driver
        self._human_input_run_context = (
            self._dify_context
            if human_input_run_context is None
            else (
                human_input_run_context
                if isinstance(human_input_run_context, DifyRunContext)
                else self._resolve_dify_context(human_input_run_context)
            )
        )
        self._external_agent_dependencies = (
            external_agent_dependencies
            if external_agent_dependencies is not None
            else self._capture_external_agent_dependencies()
        )
        self._agent_call_ports = agent_call_ports if agent_call_ports is not None else self._capture_agent_call_ports()
        self._code_executor: CodeExecutorProtocol = DefaultWorkflowCodeExecutor()
        self._code_limits = CodeNodeLimits(
            max_string_length=dify_config.CODE_MAX_STRING_LENGTH,
            max_number=dify_config.CODE_MAX_NUMBER,
            min_number=dify_config.CODE_MIN_NUMBER,
            max_precision=dify_config.CODE_MAX_PRECISION,
            max_depth=dify_config.CODE_MAX_DEPTH,
            max_number_array_length=dify_config.CODE_MAX_NUMBER_ARRAY_LENGTH,
            max_string_array_length=dify_config.CODE_MAX_STRING_ARRAY_LENGTH,
            max_object_array_length=dify_config.CODE_MAX_OBJECT_ARRAY_LENGTH,
        )
        self._jinja2_template_renderer = CodeExecutorJinja2TemplateRenderer()
        self._template_transform_max_output_length = dify_config.TEMPLATE_TRANSFORM_MAX_LENGTH
        self._http_request_http_client = graphon_ssrf_proxy
        self._remote_file_http_client = remote_fetcher.graphon_remote_file_fetcher
        self._bound_tool_file_manager_factory = lambda: DifyToolFileManager(
            self._dify_context,
            conversation_id_getter=self._conversation_id,
        )
        self._file_reference_factory = DifyFileReferenceFactory(self._dify_context)
        self._prompt_message_serializer = DifyPromptMessageSerializer()
        self._retriever_attachment_loader = DifyRetrieverAttachmentLoader(
            file_reference_factory=self._file_reference_factory,
        )
        self._llm_file_saver = build_dify_llm_file_saver(
            run_context=self._dify_context,
            http_client=self._remote_file_http_client,
            conversation_id_getter=self._conversation_id,
        )
        self._human_input_runtime = DifyHumanInputNodeRuntime(
            self._human_input_run_context,
            workflow_execution_id_getter=lambda: get_system_text(
                self.runtime_state.variable_pool,
                SystemVariableKey.WORKFLOW_EXECUTION_ID,
            ),
            conversation_id_getter=self._conversation_id,
        )
        self.workflow_tools = workflow_tools if workflow_tools is not None else {}
        self._tool_runtime = DifyToolNodeRuntime(
            self._dify_context,
            knowledge_retrieval=knowledge_retrieval,
            execution_driver=execution_driver,
            workflow_tools=self.workflow_tools,
            graph=init_params.graph_config,
            workflow_id=init_params.workflow_id,
        )
        self._http_request_file_manager = file_manager
        self._document_extractor_unstructured_api_config = UnstructuredApiConfig(
            api_url=dify_config.UNSTRUCTURED_API_URL,
            api_key=dify_config.UNSTRUCTURED_API_KEY or "",
        )
        self._http_request_config = build_http_request_config(
            max_connect_timeout=dify_config.HTTP_REQUEST_MAX_CONNECT_TIMEOUT,
            max_read_timeout=dify_config.HTTP_REQUEST_MAX_READ_TIMEOUT,
            max_write_timeout=dify_config.HTTP_REQUEST_MAX_WRITE_TIMEOUT,
            max_binary_size=dify_config.HTTP_REQUEST_NODE_MAX_BINARY_SIZE,
            max_text_size=dify_config.HTTP_REQUEST_NODE_MAX_TEXT_SIZE,
            ssl_verify=dify_config.HTTP_REQUEST_NODE_SSL_VERIFY,
            ssrf_default_max_retries=dify_config.SSRF_DEFAULT_MAX_RETRIES,
        )

        self._llm_credentials_provider, self._llm_model_factory = build_dify_model_access(self._dify_context)
        self._agent_strategy_resolver = PluginAgentStrategyResolver()
        self._agent_strategy_presentation_provider = PluginAgentStrategyPresentationProvider()
        self._agent_runtime_support = AgentRuntimeSupport()
        self._agent_message_transformer = AgentMessageTransformer(session_factory.create_session)

    def _has_agent_node(self, kind: str) -> bool:
        """Check explicit v2 profiles in the complete graph before binding runtime services."""
        nodes = self.init_params.graph_config.get("nodes", [])
        return isinstance(nodes, list | tuple) and any(
            isinstance(node, Mapping)
            and isinstance(node.get("data"), Mapping | BaseNodeData)
            and node["data"].get("type") == BuiltinNodeTypes.AGENT
            and str(node["data"].get("version")) == "2"
            and node["data"].get("agent_node_kind") == kind
            for node in nodes
        )

    def _capture_agent_call_ports(self) -> _AgentCallPorts:
        """Capture even an absent launch once. Loop workers may have no Flask context."""
        if not self._has_agent_node("dify_agent"):
            return _AgentCallPorts()
        from extensions.ext_application_services import application_agent_call_launch, application_services

        launch = application_agent_call_launch()
        if launch is None:
            return _AgentCallPorts()
        return _AgentCallPorts(launch, application_services().agent_call_files.workflow_output_tool_ids)

    def _capture_external_agent_dependencies(self) -> "ExternalAgentNodeDependencies | None":
        """Capture narrow ports while the root graph still owns its app context.

        Only an explicit External marker in the complete graph admits this
        lookup. Unsupported cross-App tool delegation fails before resolving
        services. Graphs without that External profile perform no Flask lookup.
        """
        if not self._has_agent_node("external_a2a"):
            return None

        from adapters.external_agents.workflow_node import (
            ExternalAgentNodeDependencies,
            ensure_supported_workflow_owner,
        )
        from extensions.ext_application_services import application_services

        ensure_supported_workflow_owner(self._dify_context, self._human_input_run_context.app_id)
        external = application_services().external_agents
        return ExternalAgentNodeDependencies(
            service=external.runtime,
            store=external.repository,
            bindings=external.repository,
            usage=external.execution_usage,
            now=external.clock.now,
            enqueue=external.enqueue,
            enabled=external.enabled,
            root_app_id=self._human_input_run_context.app_id,
        )

    @override
    def with_runtime_state(self, runtime_state: "RuntimeState") -> "DifyNodeFactory":
        """Rebind a child frame while preserving root lineage and captured ports.

        Pre: the child belongs to this factory's run. Post: frame runtime
        services are rebound; root identity, ledger and External ports remain.
        """
        return DifyNodeFactory(
            init_params=self.init_params,
            runtime_state=runtime_state,
            knowledge_retrieval=self._knowledge_retrieval,
            knowledge_index_files=self._knowledge_index_files,
            human_input_run_context=self._human_input_run_context,
            use_workflow_tool_containers=self._use_workflow_tool_containers,
            workflow_tools=self.workflow_tools,
            execution_driver=self._execution_driver,
            external_agent_dependencies=self._external_agent_dependencies,
            agent_call_ports=self._agent_call_ports,
            root_runtime_state=self._root_runtime_state,
            root_graph_config=self._root_graph_config,
            paused_v1_form_ids=self._paused_v1_form_ids,
        )

    @override
    def with_graph_config(self, graph_config: Mapping[str, Any]) -> "DifyNodeFactory":
        factory = copy(self)
        factory.init_params = self.init_params.model_copy(update={"graph_config": graph_config})
        return factory

    @property
    def execution_driver(self) -> "WorkflowRunDriver | None":
        return self._execution_driver

    @property
    def knowledge_retrieval(self) -> "KnowledgeRetriever":
        return self._knowledge_retrieval

    @property
    def knowledge_index_files(self) -> UploadFileCreator:
        return self._knowledge_index_files

    @property
    def human_input_run_context(self) -> DifyRunContext:
        return self._human_input_run_context

    @staticmethod
    def _resolve_dify_context(run_context: Mapping[str, Any]) -> DifyRunContext:
        raw_ctx = run_context.get(DIFY_RUN_CONTEXT_KEY)
        if raw_ctx is None:
            raise ValueError(f"run_context missing required key: {DIFY_RUN_CONTEXT_KEY}")
        if isinstance(raw_ctx, DifyRunContext):
            return raw_ctx
        return DifyRunContext.model_validate(raw_ctx)

    def _conversation_id(self) -> str | None:
        return get_system_text(self.runtime_state.variable_pool, SystemVariableKey.CONVERSATION_ID)

    @override
    def create_node(self, node_config: dict[str, Any] | NodeConfigDict) -> Node:
        """
        Create a Node instance from node configuration data using the traditional mapping.

        :param node_config: node configuration dictionary containing type and other data
        :return: initialized Node instance
        :raises ValueError: if node_config fails NodeConfigDict/BaseNodeData validation
            (including pydantic ValidationError, which subclasses ValueError),
            if node type is unknown, or if no implementation exists for the resolved version
        """
        adapted_node_config, typed_node_config, node_class, resolved_node_data = self._validate_runtime_node_config(
            node_config
        )
        node_id = typed_node_config["id"]
        node_data = typed_node_config["data"]
        if node_data.get("agent_node_kind") == "external_a2a":
            from adapters.external_agents.workflow_node import ensure_supported_workflow_owner

            ensure_supported_workflow_owner(self._dify_context, self._human_input_run_context.app_id)
            # Graphon's permissive boundary accepts historical coercing defaults.
            # Revalidate External defaults from the untouched scoped graph so a
            # string number/JSON text cannot become a typed External fallback.
            scoped_nodes = self.init_params.graph_config.get("nodes", [])
            raw_node = next(
                (
                    item
                    for item in scoped_nodes
                    if isinstance(item, Mapping) and item.get("id") == typed_node_config["id"]
                ),
                None,
            )
            raw_data = raw_node.get("data") if isinstance(raw_node, Mapping) else adapted_node_config.get("data")
            if isinstance(raw_data, Mapping):
                from adapters.external_agents.workflow_node import ExternalAgentNodeData

                external_data = node_data.model_dump(exclude_unset=True)
                external_data["default_value"] = raw_data.get("default_value")
                try:
                    node_data = ExternalAgentNodeData.model_validate(external_data)
                except ValidationError as exc:
                    raise format_node_validation_error(node_id=node_id, raw_data=raw_data, error=exc) from exc
                typed_node_config["data"] = node_data
        node_type = node_data.type
        if node_type == BuiltinNodeTypes.LLM:
            resolved_node_data = self._resolve_llm_model_reference(cast(LLMNodeData, resolved_node_data))
        node: Node | None = None
        node_init_kwargs_factories: Mapping[NodeType, Callable[[], dict[str, object]]] = {
            BuiltinNodeTypes.DATASOURCE: lambda: {
                "datasource_credentials": partial(
                    build_data_source_credentials(database_client=get_session_maker()).actor.resolve_pipeline_node,
                    actor_id=self._dify_context.user_id if self._dify_context.user_from == UserFrom.ACCOUNT else None,
                ),
            },
            BuiltinNodeTypes.CODE: lambda: {
                "code_executor": self._code_executor,
                "code_limits": self._code_limits,
            },
            BuiltinNodeTypes.TEMPLATE_TRANSFORM: lambda: {
                "jinja2_template_renderer": self._jinja2_template_renderer,
                "max_output_length": self._template_transform_max_output_length,
            },
            BuiltinNodeTypes.HTTP_REQUEST: lambda: {
                "http_request_config": self._http_request_config,
                "http_client": self._http_request_http_client,
                "tool_file_manager_factory": self._bound_tool_file_manager_factory,
                "file_manager": self._http_request_file_manager,
                "file_reference_factory": self._file_reference_factory,
            },
            BuiltinNodeTypes.HUMAN_INPUT: lambda: (
                {
                    # Approvals belong to the persisted caller run, including in Workflow Tools.
                    "human_input_runtime": WorkflowHumanInputRuntime(self._human_input_run_context),
                }
                if node_class is HumanInputV2Node
                else {
                    "hitl_callback": self._build_human_input_callback(
                        node_data=DifyHumanInputNodeData.model_validate(adapted_node_config["data"]),
                        execution_id_getter=lambda: node.execution_id if node is not None else None,
                    ),
                }
            ),
            BuiltinNodeTypes.LLM: lambda: self._build_llm_compatible_node_init_kwargs(
                node_class=node_class,
                node_data=resolved_node_data,
                wrap_model_instance=True,
                include_http_client=True,
                include_llm_file_saver=True,
                include_prompt_message_serializer=True,
                include_retriever_attachment_loader=True,
                include_jinja2_template_renderer=True,
            ),
            BuiltinNodeTypes.DOCUMENT_EXTRACTOR: lambda: {
                "unstructured_api_config": self._document_extractor_unstructured_api_config,
                "http_client": self._remote_file_http_client,
            },
            BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL: lambda: {
                "retrieval": self._knowledge_retrieval,
            },
            KNOWLEDGE_INDEX_NODE_TYPE: lambda: {
                "files": self._knowledge_index_files,
            },
            BuiltinNodeTypes.QUESTION_CLASSIFIER: lambda: self._build_llm_compatible_node_init_kwargs(
                node_class=node_class,
                node_data=resolved_node_data,
                wrap_model_instance=True,
                include_http_client=True,
                include_llm_file_saver=True,
                include_prompt_message_serializer=True,
                include_retriever_attachment_loader=False,
                include_jinja2_template_renderer=False,
            ),
            BuiltinNodeTypes.PARAMETER_EXTRACTOR: lambda: self._build_llm_compatible_node_init_kwargs(
                node_class=node_class,
                node_data=resolved_node_data,
                wrap_model_instance=True,
                include_http_client=False,
                include_llm_file_saver=False,
                include_prompt_message_serializer=True,
                include_retriever_attachment_loader=False,
                include_jinja2_template_renderer=False,
            ),
            BuiltinNodeTypes.TOOL: lambda: {
                "tool_file_manager": self._bound_tool_file_manager_factory(),
                "runtime": self._tool_runtime,
            },
            BuiltinNodeTypes.AGENT: lambda: self._build_agent_node_init_kwargs(node_class=node_class),
            KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE: lambda: {
                **build_knowledge_fs_node_dependencies(),
                "metadata_filter_extractor": KnowledgeFSAutomaticMetadataFilterExtractor(
                    credentials_provider=self._llm_credentials_provider,
                    model_factory=self._llm_model_factory,
                ),
            },
        }
        node_init_kwargs = node_init_kwargs_factories.get(node_type, lambda: {})()
        constructor_node_data = resolved_node_data.model_dump(
            mode="python", by_alias=True, exclude_unset=resolved_node_data.get("agent_node_kind") == "external_a2a"
        )
        node = node_class(
            node_id=node_id,
            data=constructor_node_data,
            init_params=self.init_params,
            runtime_state=self.runtime_state,
            **node_init_kwargs,
        )
        return node

    @override
    def validate_node(self, node_config: NodeConfigDict) -> NodeExecutionType:
        _, _, node_class, _ = self._validate_runtime_node_config(node_config)
        return node_class.execution_type

    @staticmethod
    def _extract_error_context(node_config: Mapping[str, Any]) -> tuple[str, Mapping[str, Any]]:
        raw_node_id = str(node_config.get("id", ""))
        raw_data = node_config.get("data")
        if isinstance(raw_data, BaseModel):
            return raw_node_id, raw_data.model_dump(mode="python")
        if isinstance(raw_data, Mapping):
            return raw_node_id, raw_data
        return raw_node_id, {}

    def _validate_runtime_node_config(
        self,
        node_config: Mapping[str, Any],
    ) -> tuple[dict[str, Any], NodeConfigDict, type[Node], BaseNodeData]:
        raw_node_id, raw_data = self._extract_error_context(node_config)
        adapted_data: Mapping[str, Any] | None = None
        try:
            adapted_node_config, typed_node_config, node_class, resolved_node_data = self._validate_node_config(
                node_config
            )
            adapted_candidate = adapted_node_config.get("data")
            adapted_data = adapted_candidate if isinstance(adapted_candidate, Mapping) else None
            if typed_node_config["data"].type == BuiltinNodeTypes.HUMAN_INPUT:
                dify_human_input = DifyHumanInputNodeData.model_validate(adapted_node_config["data"])
                try:
                    parse_human_input_delivery_methods(dify_human_input)
                except ValidationError as exc:
                    raise format_node_validation_error(
                        node_id=raw_node_id,
                        raw_data=raw_data,
                        adapted_data=adapted_data,
                        error=exc,
                        loc_prefix=("delivery_methods",),
                    ) from exc
            return adapted_node_config, typed_node_config, node_class, resolved_node_data
        except (ValidationError, HumanInputInvalidConfigError) as exc:
            if adapted_data is None and raw_data:
                try:
                    adapted_data = adapt_node_data_for_graph(raw_data)
                except Exception:
                    adapted_data = None
            raise format_node_validation_error(
                node_id=raw_node_id,
                raw_data=raw_data,
                adapted_data=adapted_data,
                error=exc,
            ) from exc

    def _validate_node_config(
        self,
        node_config: Mapping[str, Any],
    ) -> tuple[dict[str, Any], NodeConfigDict, type[Node], BaseNodeData]:
        return self.validate_node_config(node_config, resolve=self._resolve_node_class_for_factory)

    @classmethod
    def validate_node_config(
        cls,
        node_config: Mapping[str, Any],
        *,
        resolve: _NodeClassResolver | None = None,
    ) -> tuple[dict[str, Any], NodeConfigDict, type[Node], BaseNodeData]:
        """Validate saved node data with the execution schema without constructing a node."""
        adapted_node_config = adapt_node_config_for_graph(node_config)
        typed_node_config = NodeConfigDictAdapter.validate_python(adapted_node_config)
        node_data = typed_node_config["data"]
        resolve_class = resolve or cls._resolve_node_class
        node_class = resolve_class(node_type=node_data.type, node_version=str(node_data.version), node_data=node_data)
        resolved_node_data = cls._validate_resolved_node_data(node_class, node_data)
        return adapted_node_config, typed_node_config, node_class, resolved_node_data

    @staticmethod
    def _validate_resolved_node_data(node_class: type[Node], node_data: BaseNodeData) -> BaseNodeData:
        """
        Re-validate the permissive graph payload with the concrete NodeData model declared by the resolved node class.
        """
        validate_node_data = getattr(node_class, "validate_node_data", None)
        if callable(validate_node_data):
            return cast("BaseNodeData", validate_node_data(node_data))
        return node_data

    def _resolve_node_class_for_factory(
        self,
        *,
        node_type: NodeType,
        node_version: str,
        node_data: BaseNodeData,
    ) -> type[Node]:
        if (
            self._use_workflow_tool_containers
            and node_type == BuiltinNodeTypes.TOOL
            and node_data.model_dump().get("provider_type") == ToolProviderType.WORKFLOW
        ):
            return DifyWorkflowToolNode
        return self._resolve_node_class(
            node_type=node_type,
            node_version=node_version,
            node_data=node_data,
        )

    @staticmethod
    def _resolve_node_class(
        *,
        node_type: NodeType,
        node_version: str,
        node_data: Mapping[str, Any] | BaseNodeData | None = None,
    ) -> type[Node]:
        if node_type == BuiltinNodeTypes.LLM:
            return DifyLLMNode
        return resolve_workflow_node_class(
            node_type=node_type,
            node_version=node_version,
            node_data=node_data,
        )

    def _resolve_llm_model_reference(self, node_data: LLMNodeData) -> LLMNodeData:
        """Resolve an optional shared model selector from the workflow variable pool."""

        model_selector = (node_data.model_extra or {}).get("model_selector")
        if not should_resolve_llm_model_selector(model_selector):
            return node_data

        selector = parse_llm_model_selector(model_selector)
        variable = self.runtime_state.variable_pool.get(selector)
        if not isinstance(variable, ObjectSegment):
            raise ValueError(f"LLM environment variable '{selector[1]}' was not found or is not an LLM variable")

        resolved_model = resolve_llm_model_config(
            node_model=node_data.model,
            variable_name=selector[1],
            variable_value=variable.value,
        )
        return node_data.model_copy(update={"model": resolved_model})

    def _build_agent_node_init_kwargs(self, *, node_class: type[Node]) -> dict[str, object]:
        from adapters.external_agents.workflow_node import ExternalAgentNode

        if node_class is ExternalAgentNode:
            if self._external_agent_dependencies is None:
                raise ValueError("External node dependencies were not captured by the admitted root graph.")
            return {"dependencies": self._external_agent_dependencies}
        if issubclass(node_class, DifyAgentNode):
            from clients.agent_backend import AgentBackendRunEventAdapter, AgentBackendRunRequestBuilder
            from clients.agent_backend.factory import create_agent_backend_run_client
            from core.workflow.nodes.agent_v2.file_tenant_validator import AgentOutputFileTenantValidator
            from core.workflow.nodes.agent_v2.output_failure_orchestrator import OutputFailureOrchestrator
            from core.workflow.nodes.agent_v2.output_file_rebacker import reback_tool_file_output
            from core.workflow.nodes.agent_v2.output_type_checker import PerOutputTypeChecker
            from core.workflow.nodes.agent_v2.session_store import WorkflowAgentWorkspaceStore

            file_validator = AgentOutputFileTenantValidator(get_session_maker())
            return {
                "root_runtime_state": self._root_runtime_state,
                "root_graph_config": self._root_graph_config,
                "binding_resolver": WorkflowAgentBindingResolver(),
                "runtime_request_builder": WorkflowAgentRuntimeRequestBuilder(
                    request_builder=AgentBackendRunRequestBuilder(),
                    call_launch=self._agent_call_ports.launch,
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
                "output_file_authority": self._agent_call_ports.output_files,
                "failure_orchestrator": OutputFailureOrchestrator(),
                "session_store": WorkflowAgentWorkspaceStore(),
            }
        return {
            "strategy_resolver": self._agent_strategy_resolver,
            "presentation_provider": self._agent_strategy_presentation_provider,
            "runtime_support": self._agent_runtime_support,
            "message_transformer": self._agent_message_transformer,
        }

    def _build_human_input_callback(
        self,
        *,
        node_data: DifyHumanInputNodeData,
        execution_id_getter: Callable[[], str | None],
    ) -> DifyHITLCallback:
        return DifyHITLCallback(
            form_repository=self._human_input_runtime.build_form_repository(),
            node_data=node_data,
            conversation_id=self._conversation_id(),
            delivery_methods=self._human_input_runtime._resolve_delivery_methods(node_data=node_data),
            display_in_ui=self._human_input_runtime._display_in_ui(node_data=node_data),
            file_reference_factory=self._file_reference_factory,
            execution_id_getter=execution_id_getter,
            paused_form_id_getter=self._paused_v1_form_ids.get,
        )

    def _build_llm_compatible_node_init_kwargs(
        self,
        *,
        node_class: type[Node],
        node_data: BaseNodeData,
        wrap_model_instance: bool,
        include_http_client: bool,
        include_llm_file_saver: bool,
        include_prompt_message_serializer: bool,
        include_retriever_attachment_loader: bool,
        include_jinja2_template_renderer: bool,
    ) -> dict[str, object]:
        validated_node_data = cast(LLMCompatibleNodeData, node_data)
        model_instance = self._build_model_instance_for_llm_node(validated_node_data)
        request_metadata: dict[str, object] = {"app_id": self._dify_context.app_id}
        app_type = self._dify_context.app_type
        created_by = self._dify_context.created_by
        if app_type is not None:
            request_metadata["app_type"] = app_type
            request_metadata["created_by"] = created_by_from_app_type(app_type)
        elif created_by is not None:
            request_metadata["created_by"] = created_by

        node_model_instance = (
            self._wrap_model_instance_for_node(
                node_data=validated_node_data,
                model_instance=model_instance,
                request_metadata=request_metadata,
            )
            if wrap_model_instance
            else model_instance
        )
        node_init_kwargs: dict[str, object] = {
            "credentials_provider": self._llm_credentials_provider,
            "model_factory": self._llm_model_factory,
            "model_instance": node_model_instance,
            "memory": self._build_memory_for_llm_node(
                node_data=validated_node_data,
                model_instance=model_instance,
            ),
        }
        if validated_node_data.type == BuiltinNodeTypes.QUESTION_CLASSIFIER:
            node_init_kwargs["template_renderer"] = self._jinja2_template_renderer
        if include_http_client:
            node_init_kwargs["http_client"] = self._remote_file_http_client
        if include_llm_file_saver:
            node_init_kwargs["llm_file_saver"] = self._llm_file_saver
        if include_prompt_message_serializer:
            node_init_kwargs["prompt_message_serializer"] = self._prompt_message_serializer
        if include_retriever_attachment_loader:
            node_init_kwargs["retriever_attachment_loader"] = self._build_retriever_attachment_loader(
                cast(LLMNodeData, validated_node_data)
            )
        if include_jinja2_template_renderer:
            node_init_kwargs["jinja2_template_renderer"] = self._jinja2_template_renderer
        if validated_node_data.type == BuiltinNodeTypes.LLM:
            node_init_kwargs["default_query_selector"] = system_variable_selector(SystemVariableKey.QUERY)
            node_init_kwargs["polling_finalizer"] = cast(DifyPreparedLLM, node_model_instance).finalize_llm_polling
        return node_init_kwargs

    @staticmethod
    def _wrap_model_instance_for_node(
        *,
        node_data: LLMCompatibleNodeData,
        model_instance: ModelInstance,
        request_metadata: Mapping[str, object] | None = None,
    ) -> DifyPreparedLLM:
        # Only graphon's LLM node consumes the polling protocol. Keep classifier
        # and extractor nodes on the existing wrapper even if the same model
        # advertises polling support.
        if node_data.type == BuiltinNodeTypes.LLM and DifyNodeFactory._supports_plugin_llm_polling(model_instance):
            return DifyPreparedPollingLLM(model_instance, request_metadata=request_metadata)
        return DifyPreparedLLM(model_instance, request_metadata=request_metadata)

    @staticmethod
    def _supports_plugin_llm_polling(model_instance: ModelInstance) -> bool:
        return model_instance.get_model_schema().support_polling

    def _build_retriever_attachment_loader(self, node_data: LLMNodeData) -> DifyRetrieverAttachmentLoader:
        return DifyRetrieverAttachmentLoader(
            file_reference_factory=self._file_reference_factory,
            segment_access_checker=self._build_retriever_segment_access_checker(
                node_data.context.variable_selector if node_data.context.enabled else None
            ),
        )

    def _build_retriever_segment_access_checker(
        self,
        context_variable_selector: Sequence[str] | None,
    ) -> Callable[[str], bool]:
        def checker(segment_id: str) -> bool:
            if not context_variable_selector:
                return False

            context_value = self.runtime_state.variable_pool.get(context_variable_selector)
            if not isinstance(context_value, ArrayObjectSegment):
                return False

            for item in context_value.value:
                if not isinstance(item, Mapping):
                    continue
                metadata = item.get("metadata")
                if not isinstance(metadata, Mapping):
                    continue
                if metadata.get("_source") == "knowledge" and str(metadata.get("segment_id")) == str(segment_id):
                    return True
            return False

        return checker

    def _build_model_instance_for_llm_node(self, node_data: LLMCompatibleNodeData) -> ModelInstance:
        node_data_model = node_data.model
        model_instance, _ = fetch_model_config(
            node_data_model=node_data_model,
            credentials_provider=self._llm_credentials_provider,
            model_factory=self._llm_model_factory,
        )
        model_instance.model_type_instance = cast(LargeLanguageModel, model_instance.model_type_instance)
        return model_instance

    def _build_memory_for_llm_node(
        self,
        *,
        node_data: LLMCompatibleNodeData,
        model_instance: ModelInstance,
    ) -> PromptMessageMemory | None:
        if node_data.memory is None:
            return None

        conversation_id = get_system_text(self.runtime_state.variable_pool, SystemVariableKey.CONVERSATION_ID)
        return fetch_memory(
            conversation_id=conversation_id,
            app_id=self._dify_context.app_id,
            node_data_memory=node_data.memory,
            model_instance=model_instance,
        )
