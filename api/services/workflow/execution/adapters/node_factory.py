import importlib
import pkgutil
from collections.abc import Callable, Iterator, Mapping, MutableMapping, Sequence
from copy import copy
from dataclasses import dataclass
from functools import lru_cache
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, final, override

from configs import dify_config
from constants.trigger import TRIGGER_NODE_TYPES
from core.app.apps.draft_variable_saver import DraftVariableSaverFactory
from core.app.entities.app_invoke_entities import DIFY_RUN_CONTEXT_KEY, DifyRunContext
from core.app.llm.model_access import build_dify_model_access, fetch_model_config
from core.credit_usage import created_by_from_app_type
from core.file import remote_fetcher
from core.helper.code_executor.code_executor import (
    CodeExecutionError,
    CodeExecutor,
)
from core.helper.ssrf_proxy import graphon_ssrf_proxy
from core.model_manager import ModelInstance
from core.workflow.human_input_adapter import adapt_node_config_for_graph, parse_human_input_delivery_methods
from core.workflow.llm_environment_variable import (
    parse_llm_model_selector,
    resolve_llm_model_config,
    should_resolve_llm_model_selector,
)
from core.workflow.llm_node import DifyLLMNode
from core.workflow.nodes.agent.plugin_strategy_adapter import (
    PluginAgentStrategyPresentationProvider,
    PluginAgentStrategyResolver,
)
from core.workflow.nodes.agent_v2.output_adapter import WorkflowAgentOutputAdapter
from core.workflow.nodes.human_input_v2.node import HumanInputNode as HumanInputV2Node
from core.workflow.system_variables import SystemVariableKey, get_system_text, system_variable_selector
from core.workflow.template_rendering import CodeExecutorJinja2TemplateRenderer
from core.workflow.workflow_tool_node import DifyWorkflowToolNode
from domain.workflow.agent_node import is_dify_agent_node_data
from graphon.entities.base_node_data import BaseNodeData
from graphon.entities.graph_config import NodeConfigDict, NodeConfigDictAdapter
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
from models import Account
from models.agent_runtime_contracts import WorkflowAgentRuntimeBindings
from models.human_input_entities import HumanInputNodeData as DifyHumanInputNodeData
from services.human_input_v2.composition import WorkflowHumanInputRuntime
from services.knowledge_fs.knowledge_retrieval_v2.automatic_metadata_filter import (
    KnowledgeFSAutomaticMetadataFilterExtractor,
)
from services.knowledge_fs.knowledge_retrieval_v2.entities import KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE
from services.workflow.execution.adapters.agent_message_transformer import AgentMessageTransformer
from services.workflow.execution.adapters.agent_runtime import AgentRuntimeSupport
from services.workflow.execution.adapters.agent_v2.agent_node import DifyAgentNode
from services.workflow.execution.adapters.agent_v2.runtime_request_builder import WorkflowAgentRuntimeRequestBuilder
from services.workflow.execution.adapters.human_input import DifyHITLCallback
from services.workflow.execution.adapters.memory import NodeMemory
from services.workflow.execution.adapters.node_runtime import (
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
from services.workflow.execution.ports import WorkflowRuntime

if TYPE_CHECKING:
    from graphon.runtime import InitParams, RuntimeState
    from services.tools.workflow.tool import WorkflowTool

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
    _import_node_package(
        "core.workflow.nodes",
        excluded_modules=frozenset(
            {
                "core.workflow.nodes.agent.agent_node",
                "core.workflow.nodes.agent.runtime_support",
                "core.workflow.nodes.agent_v2.agent_node",
                "core.workflow.nodes.agent_v2.binding_resolver",
                "core.workflow.nodes.agent_v2.dify_tools_builder",
                "core.workflow.nodes.agent_v2.runtime_request_builder",
                "core.workflow.nodes.agent_v2.validators",
                "core.workflow.nodes.human_input.boundary",
                "core.workflow.nodes.human_input.callback",
                "core.workflow.nodes.knowledge_retrieval.knowledge_retrieval_node",
                "core.workflow.nodes.trigger_webhook.node",
            }
        ),
    )
    for module_name in (
        "services.workflow.execution.adapters.agent_node",
        "core.workflow.nodes.knowledge_retrieval.knowledge_retrieval_node",
        "services.workflow.execution.adapters.agent_v2.agent_node",
        "services.workflow.execution.adapters.trigger_webhook",
    ):
        importlib.import_module(module_name)
    _import_node_package("services.knowledge_fs.knowledge_retrieval_v2")


def _adapter_node_classes() -> tuple[type[Node], ...]:
    """Return workflow adapter classes after legacy registry bootstrap completes."""
    from core.workflow.nodes.knowledge_retrieval.knowledge_retrieval_node import KnowledgeRetrievalNode
    from services.workflow.execution.adapters.agent_node import AgentNode
    from services.workflow.execution.adapters.trigger_webhook import TriggerWebhookNode

    return AgentNode, DifyAgentNode, KnowledgeRetrievalNode, TriggerWebhookNode


def get_node_type_classes_mapping() -> Mapping[NodeType, Mapping[str, type[Node]]]:
    """Return a read-only registry snapshot with workflow adapter overrides.

    The workflow layer owns node bootstrap because it must compose built-in
    `graphon.nodes.*` implementations with application node adapters and the
    remaining `core.workflow.nodes.*` nodes. Adapter classes are overlaid on a
    copy so legacy production entry points can keep using the shared registry
    until their migration to this factory is complete.
    """
    register_nodes()
    mapping = {
        node_type: dict(version_mapping) for node_type, version_mapping in Node.get_node_type_classes_mapping().items()
    }
    affected_node_types: set[NodeType] = set()
    for node_class in _adapter_node_classes():
        mapping.setdefault(node_class.node_type, {})[node_class.version()] = node_class
        affected_node_types.add(node_class.node_type)

    for node_type in affected_node_types:
        version_mapping = mapping[node_type]
        latest_version = max((version for version in version_mapping if version != LATEST_VERSION), key=int)
        version_mapping[LATEST_VERSION] = version_mapping[latest_version]

    return MappingProxyType(
        {node_type: MappingProxyType(version_mapping) for node_type, version_mapping in mapping.items()}
    )


def resolve_workflow_node_class(
    *,
    node_type: NodeType,
    node_version: str,
    node_data: Mapping[str, Any] | BaseNodeData | None = None,
) -> type[Node]:
    """Resolve the production node class for the requested type/version."""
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
        draft_variable_saver: Callable[[str, Account], DraftVariableSaverFactory] | None = None,
        agent_binding_resolver: WorkflowAgentRuntimeBindings | None = None,
        workflow_runtime: WorkflowRuntime | None = None,
        human_input_run_context: Mapping[str, Any] | DifyRunContext | None = None,
        use_workflow_tool_containers: bool = True,
        workflow_tools: dict[str, "WorkflowTool"] | None = None,
    ) -> "DifyNodeFactory":
        """Bridge Dify's explicit init context into the current `graphon` API."""
        return cls(
            init_params=graph_init_context.to_graph_init_params(),
            runtime_state=runtime_state,
            draft_variable_saver=draft_variable_saver,
            agent_binding_resolver=agent_binding_resolver,
            workflow_runtime=workflow_runtime,
            human_input_run_context=human_input_run_context,
            use_workflow_tool_containers=use_workflow_tool_containers,
            workflow_tools=workflow_tools,
        )

    def __init__(
        self,
        init_params: "InitParams",
        runtime_state: "RuntimeState",
        *,
        draft_variable_saver: Callable[[str, Account], DraftVariableSaverFactory] | None = None,
        agent_binding_resolver: WorkflowAgentRuntimeBindings | None = None,
        workflow_runtime: WorkflowRuntime | None = None,
        human_input_run_context: Mapping[str, Any] | DifyRunContext | None = None,
        use_workflow_tool_containers: bool = True,
        workflow_tools: dict[str, "WorkflowTool"] | None = None,
        root_runtime_state: "RuntimeState | None" = None,
        root_graph_config: Mapping[str, Any] | None = None,
    ) -> None:
        """Compose nodes for one frame while retaining graph-wide lineage.

        Pre: init params and runtime state belong to the same workflow run.
        None denotes the root frame. Post: child factories retain the root's
        public container ledger so Agent parallel scopes can be reconstructed
        after scheduling and pause/resume without sharing branch resources.
        """
        self.init_params = init_params
        self.runtime_state = runtime_state
        self._draft_variable_saver = draft_variable_saver
        # Graphs without Dify Agent nodes do not need binding persistence.
        self._agent_binding_resolver = agent_binding_resolver
        self._workflow_runtime = workflow_runtime
        self._root_runtime_state = root_runtime_state if root_runtime_state is not None else runtime_state
        self._root_graph_config = root_graph_config if root_graph_config is not None else init_params.graph_config
        self._dify_context = self._resolve_dify_context(init_params.run_context)
        self._use_workflow_tool_containers = use_workflow_tool_containers
        self._human_input_run_context = (
            self._dify_context
            if human_input_run_context is None
            else (
                human_input_run_context
                if isinstance(human_input_run_context, DifyRunContext)
                else self._resolve_dify_context(human_input_run_context)
            )
        )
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
            load_attachments=self._load_retriever_attachments,
        )
        self._llm_file_saver = build_dify_llm_file_saver(
            run_context=self._dify_context,
            http_client=self._remote_file_http_client,
            conversation_id_getter=self._conversation_id,
        )
        self.workflow_tools = workflow_tools if workflow_tools is not None else {}
        self._tool_runtime = DifyToolNodeRuntime(
            self._dify_context,
            draft_variable_saver=draft_variable_saver,
            workflow_runtime=workflow_runtime,
            workflow_tools=self.workflow_tools,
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
        self._agent_runtime_support = AgentRuntimeSupport(
            draft_variable_saver=draft_variable_saver,
            workflow_runtime=workflow_runtime,
        )
        self._agent_message_transformer = AgentMessageTransformer(
            lambda name, default: self._tool_runtime.resolve_provider_icons(provider_name=name, default_icon=default),
            tool_file_mimetype=lambda tenant_id, file_id: self._require_runtime().tool_file_mimetype(
                tenant_id, file_id
            ),
        )

    @override
    def with_runtime_state(self, runtime_state: "RuntimeState") -> "DifyNodeFactory":
        """Rebind one child frame, preserving the owning run's lineage ledger.

        Pre: the supplied child belongs to this factory's run. Post: only frame
        runtime services are rebound; the root container ledger is retained.
        """
        return DifyNodeFactory(
            init_params=self.init_params,
            runtime_state=runtime_state,
            draft_variable_saver=self._draft_variable_saver,
            agent_binding_resolver=self._agent_binding_resolver,
            workflow_runtime=self._workflow_runtime,
            human_input_run_context=self._human_input_run_context,
            use_workflow_tool_containers=self._use_workflow_tool_containers,
            workflow_tools=self.workflow_tools,
            root_runtime_state=self._root_runtime_state,
            root_graph_config=self._root_graph_config,
        )

    @override
    def with_graph_config(self, graph_config: Mapping[str, Any]) -> "DifyNodeFactory":
        factory = copy(self)
        factory.init_params = self.init_params.model_copy(update={"graph_config": graph_config})
        return factory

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

    @property
    def human_input_run_context(self) -> DifyRunContext:
        return self._human_input_run_context

    @property
    def draft_variable_saver(self) -> Callable[[str, Account], DraftVariableSaverFactory] | None:
        return self._draft_variable_saver

    @property
    def agent_binding_resolver(self) -> WorkflowAgentRuntimeBindings | None:
        return self._agent_binding_resolver

    @property
    def workflow_runtime(self) -> WorkflowRuntime | None:
        return self._workflow_runtime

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
        adapted_node_config, typed_node_config, node_class, resolved_node_data = self._validate_node_config(node_config)
        node_id = typed_node_config["id"]
        node_data = typed_node_config["data"]
        node_type = node_data.type
        if node_type == BuiltinNodeTypes.LLM:
            if not isinstance(resolved_node_data, LLMNodeData):
                raise TypeError(f"Expected LLMNodeData for LLM node, got {type(resolved_node_data).__name__}")
            resolved_node_data = self._resolve_llm_model_reference(resolved_node_data)
        node: Node | None = None
        node_init_kwargs_factories: Mapping[NodeType, Callable[[], dict[str, object]]] = {
            BuiltinNodeTypes.DATASOURCE: lambda: {
                "datasource_credentials": self._require_runtime().datasource_credentials,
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
                    "human_input_runtime": WorkflowHumanInputRuntime(self._dify_context),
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
            BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL: lambda: {"retrieval": self._require_runtime().retrieval},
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
        constructor_node_data = resolved_node_data.model_dump(mode="python", by_alias=True)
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
        adapted_node_config, typed_node_config, node_class, _ = self._validate_node_config(node_config)
        if typed_node_config["data"].type == BuiltinNodeTypes.HUMAN_INPUT:
            node_data = DifyHumanInputNodeData.model_validate(adapted_node_config["data"])
            parse_human_input_delivery_methods(node_data)
        return node_class.execution_type

    def _validate_node_config(
        self,
        node_config: Mapping[str, Any],
    ) -> tuple[dict[str, Any], NodeConfigDict, type[Node], BaseNodeData]:
        adapted_node_config = adapt_node_config_for_graph(node_config)
        typed_node_config = NodeConfigDictAdapter.validate_python(adapted_node_config)
        node_data = typed_node_config["data"]
        node_class = self._resolve_node_class_for_factory(
            node_type=node_data.type,
            node_version=str(node_data.version),
            node_data=node_data,
        )
        resolved_node_data = self._validate_resolved_node_data(node_class, node_data)
        return adapted_node_config, typed_node_config, node_class, resolved_node_data

    @staticmethod
    def _validate_resolved_node_data(node_class: type[Node], node_data: BaseNodeData) -> BaseNodeData:
        """
        Re-validate the permissive graph payload with the concrete NodeData model declared by the resolved node class.
        """
        return node_class.validate_node_data(node_data)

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
        if issubclass(node_class, DifyAgentNode):
            from clients.agent_backend import AgentBackendRunEventAdapter, AgentBackendRunRequestBuilder
            from clients.agent_backend.factory import create_agent_backend_run_client
            from core.workflow.nodes.agent_v2.file_tenant_validator import AgentOutputFileTenantValidator
            from core.workflow.nodes.agent_v2.output_failure_orchestrator import OutputFailureOrchestrator
            from core.workflow.nodes.agent_v2.output_file_rebacker import reback_tool_file_output
            from core.workflow.nodes.agent_v2.output_type_checker import PerOutputTypeChecker
            from core.workflow.nodes.agent_v2.session_store import WorkflowAgentWorkspaceStore
            from services.workflow.execution.adapters.agent_v2.dify_tools_builder import WorkflowAgentDifyToolsBuilder

            if self._workflow_runtime is None:
                raise ValueError("Dify Agent nodes require injected execution dependencies")
            if self._agent_binding_resolver is None:
                raise ValueError("Dify Agent nodes require an injected binding resolver")

            return {
                "root_runtime_state": self._root_runtime_state,
                "root_graph_config": self._root_graph_config,
                "binding_resolver": self._agent_binding_resolver,
                "runtime_request_builder": WorkflowAgentRuntimeRequestBuilder(
                    request_builder=AgentBackendRunRequestBuilder(),
                    dify_tools_builder=WorkflowAgentDifyToolsBuilder(
                        tool_providers=self._workflow_runtime.tool_providers,
                        workflow_queries=self._workflow_runtime.tools,
                    ),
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
                "type_checker": PerOutputTypeChecker(file_validator=AgentOutputFileTenantValidator()),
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
        if self._workflow_runtime is None:
            raise ValueError("Workflow execution dependencies are required for Human Input nodes")
        runtime = DifyHumanInputNodeRuntime(
            self._human_input_run_context,
            forms=self._workflow_runtime.human_forms,
            workflow_execution_id_getter=lambda: get_system_text(
                self.runtime_state.variable_pool,
                SystemVariableKey.WORKFLOW_EXECUTION_ID,
            ),
            conversation_id_getter=self._conversation_id,
        )
        return DifyHITLCallback(
            form_repository=runtime.build_form_repository(),
            node_data=node_data,
            conversation_id=self._conversation_id(),
            delivery_methods=runtime._resolve_delivery_methods(node_data=node_data),
            display_in_ui=runtime._display_in_ui(node_data=node_data),
            file_reference_factory=self._file_reference_factory,
            execution_id_getter=execution_id_getter,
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
        if not isinstance(node_data, (LLMNodeData, QuestionClassifierNodeData, ParameterExtractorNodeData)):
            raise TypeError(f"Unsupported LLM-compatible node data: {type(node_data).__name__}")
        validated_node_data: LLMCompatibleNodeData = node_data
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
            if not isinstance(validated_node_data, LLMNodeData):
                raise TypeError(f"Expected LLMNodeData, got {type(validated_node_data).__name__}")
            node_init_kwargs["retriever_attachment_loader"] = self._build_retriever_attachment_loader(
                validated_node_data
            )
        if include_jinja2_template_renderer:
            node_init_kwargs["jinja2_template_renderer"] = self._jinja2_template_renderer
        if validated_node_data.type == BuiltinNodeTypes.LLM:
            if not isinstance(node_model_instance, DifyPreparedLLM):
                raise TypeError(f"Expected DifyPreparedLLM, got {type(node_model_instance).__name__}")
            node_init_kwargs["default_query_selector"] = system_variable_selector(SystemVariableKey.QUERY)
            node_init_kwargs["polling_finalizer"] = node_model_instance.finalize_llm_polling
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

    def _require_runtime(self) -> WorkflowRuntime:
        if self._workflow_runtime is None:
            raise ValueError("Workflow execution dependencies are required")
        return self._workflow_runtime

    def _load_retriever_attachments(self, segment_id: str):
        return self._require_runtime().attachments.attachments(
            tenant_id=self._dify_context.tenant_id,
            segment_id=segment_id,
        )

    def _build_retriever_attachment_loader(self, node_data: LLMNodeData) -> DifyRetrieverAttachmentLoader:
        return DifyRetrieverAttachmentLoader(
            load_attachments=self._load_retriever_attachments,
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
        if not isinstance(model_instance.model_type_instance, LargeLanguageModel):
            raise TypeError(f"Expected LargeLanguageModel, got {type(model_instance.model_type_instance).__name__}")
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
        if not conversation_id:
            return None
        return NodeMemory(
            history=self._require_runtime().history,
            tenant_id=self._dify_context.tenant_id,
            app_id=self._dify_context.app_id,
            conversation_id=conversation_id,
            model_instance=model_instance,
        )
