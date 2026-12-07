"""Kernel-facing adapters of the knowledge pipeline DSL slice.

The use cases in ``services.rag_pipeline.dsl`` know nothing about the workflow kernel, the plugin runtime
or HTTP. These adapters do, and translate every expected failure of those into the slice's errors.

The slice's import contract names its application modules one by one and leaves this module out, because
these adapters need ``core`` and ``configs``, which the application modules must not import.
"""

import logging
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol

from pydantic import ValidationError

from configs import dify_config
from core.datasource.entities.datasource_entities import DatasourceProviderType
from core.plugin.entities.plugin import PluginDependency
from core.rag.index_processor.constant.index_type import IndexTechniqueType
from core.rag.rerank.rerank_type import RerankMode
from core.workflow.llm_environment_variable import (
    parse_llm_model_selector,
    resolve_llm_model_config,
    should_resolve_llm_model_selector,
)
from core.workflow.nodes.datasource.entities import DatasourceNodeData
from core.workflow.nodes.knowledge_index import KNOWLEDGE_INDEX_NODE_TYPE
from domain.rag_pipeline.errors import InvalidPipelineDslError, PipelineDslWorkflowError
from graphon.enums import BuiltinNodeTypes
from graphon.model_runtime.utils.encoders import jsonable_encoder
from graphon.nodes.llm.entities import ModelConfig
from graphon.nodes.tool.entities import ToolNodeData
from machinery.context import RequestContext
from services.dsl_source import YamlUrlFetchError
from services.enterprise.rbac_service import RBACService, try_sync_creator_access_policy_member_bindings
from services.entities.knowledge_entities.rag_pipeline_entities import KnowledgeConfiguration
from services.knowledge.datasets.contracts import RagPipelineDatasetSettings
from services.plugin.dependencies_analysis import DependenciesAnalysisService, MissingProviderError
from services.rag_pipeline.dsl.contracts import (
    DeclaredDependencies,
    DslSourceFetcher,
    KnowledgeIndexSettingsReader,
    PipelineDependencies,
    WorkflowDependencySource,
)
from services.rag_pipeline.dsl.errors import PipelineDslSourceError, PipelineExportError
from services.rbac.contracts import RBACResourceType, ReplaceMemberBindings

logger = logging.getLogger(__name__)


class RemoteDslSourceFetcher(DslSourceFetcher):
    """Fetches documents as every DSL import does: redirects followed, SSRF guarded, GitHub pages read raw."""

    def __init__(self, *, fetch_yaml_url: Callable[[str], str]) -> None:
        self._fetch_yaml_url = fetch_yaml_url

    def fetch(self, url: str) -> str:
        try:
            return self._fetch_yaml_url(url)
        except YamlUrlFetchError as error:
            raise PipelineDslSourceError(str(error)) from error


class KnowledgeConfigurationSettingsReader(KnowledgeIndexSettingsReader):
    """Reads knowledge base settings with the Knowledge Index node's own configuration model."""

    def read(self, node_data: Mapping[str, Any]) -> RagPipelineDatasetSettings:
        try:
            configuration = KnowledgeConfiguration.model_validate(node_data)
        except ValidationError as error:
            raise PipelineDslWorkflowError(str(error)) from error
        return RagPipelineDatasetSettings(
            chunk_structure=configuration.chunk_structure,
            indexing_technique=configuration.indexing_technique,
            embedding_model_provider=configuration.embedding_model_provider,
            embedding_model=configuration.embedding_model,
            keyword_number=configuration.keyword_number,
            retrieval_model=configuration.retrieval_model.model_dump(),
            summary_index_setting=configuration.summary_index_setting,
        )


def sync_pipeline_dataset_creator_access(context: RequestContext, dataset_id: str) -> None:
    """Give the caller creator access to a knowledge base an import created. Best effort: never raises."""
    try_sync_creator_access_policy_member_bindings(
        context.active_workspace_id, context.account_id, RBACResourceType.DATASET, dataset_id
    )


def restrict_pipeline_dataset_to_creator(context: RequestContext, dataset_id: str) -> None:
    """Make a knowledge base created from a DSL visible to the caller alone. Does nothing without RBAC."""
    if not dify_config.RBAC_ENABLED:
        return
    RBACService.DatasetAccess.replace_whitelist(
        context.active_workspace_id,
        context.account_id,
        dataset_id,
        ReplaceMemberBindings(automatic_include_workspace_members=False),
    )
    try_sync_creator_access_policy_member_bindings(
        context.active_workspace_id, context.account_id, RBACResourceType.DATASET, dataset_id
    )


class DependencyRecords(Protocol):
    """Where a pipeline's declared dependencies are remembered between an import and its dependency check."""

    def remember_dependencies(self, pipeline_id: str, dependencies: Sequence[PluginDependency]) -> None: ...

    def load_dependencies(self, pipeline_id: str) -> list[PluginDependency]: ...


class PluginPipelineDependencies(PipelineDependencies):
    """Plugin dependencies as the plugin runtime models them.

    ``find_missing`` returns the dependencies a workspace has not installed. ``resolve`` turns plugin ids
    into declarations and raises ``ValueError`` for a plugin that cannot be declared, such as a remote
    debugging plugin.
    """

    def __init__(
        self,
        *,
        records: DependencyRecords,
        find_missing: Callable[[str, list[PluginDependency]], list[PluginDependency]],
        resolve: Callable[[str, list[str]], list[PluginDependency]],
    ) -> None:
        self._records = records
        self._find_missing = find_missing
        self._resolve = resolve

    def validate(self, declared: object) -> DeclaredDependencies:
        # Only an absent or null declaration declares nothing; any other value that is not a list is refused.
        if declared is None:
            return DeclaredDependencies(())
        if not isinstance(declared, list):
            raise InvalidPipelineDslError("Invalid dependencies in YAML content: must be a list")
        return DeclaredDependencies(tuple(_dependency(item).model_dump(mode="json") for item in declared))

    def remember(self, pipeline_id: str, dependencies: DeclaredDependencies) -> None:
        self._records.remember_dependencies(pipeline_id, [_dependency(item) for item in dependencies])

    def missing(self, workspace_id: str, pipeline_id: str) -> Sequence[Mapping[str, object]]:
        missing = self._find_missing(workspace_id, self._records.load_dependencies(pipeline_id))
        return [dependency.model_dump(mode="json") for dependency in missing]

    def for_export(self, workspace_id: str, source: WorkflowDependencySource) -> Sequence[Mapping[str, object]]:
        plugin_ids = [
            plugin_id
            for node in source.graph.get("nodes", [])
            for plugin_id in _node_plugin_ids(node.get("data", {}), source.llm_environment_models)
        ]
        try:
            dependencies = self._resolve(workspace_id, plugin_ids)
        except ValueError as error:
            # The resolver's own refusals are bare ValueErrors: a remote plugin, or an unknown plugin source.
            raise PipelineExportError(str(error)) from error
        return [jsonable_encoder(dependency.model_dump()) for dependency in dependencies]


def _dependency(declared: object) -> PluginDependency:
    try:
        return PluginDependency.model_validate(declared)
    except ValidationError as error:
        raise InvalidPipelineDslError(str(error)) from error


def _node_plugin_ids(
    node_data: Mapping[str, Any], llm_environment_models: Mapping[str, Mapping[str, Any]]
) -> list[str]:
    """Return the plugins one node needs. A node that cannot be read needs none and is logged."""
    node_type = node_data.get("type")
    try:
        return [
            *(
                []
                if node_type == BuiltinNodeTypes.DATASOURCE
                else DependenciesAnalysisService.extract_external_node_dependencies(node_data)
            ),
            *_typed_node_plugin_ids(node_type, node_data, llm_environment_models),
        ]
    except ValueError:
        # Draft nodes are often unfinished. ValueError covers node data its model rejects, a missing
        # provider (``MissingProviderError``) and a malformed provider id.
        logger.warning("Skipping a %s node whose plugin dependencies cannot be read", node_type, exc_info=True)
        return []


def _typed_node_plugin_ids(
    node_type: object, node_data: Mapping[str, Any], llm_environment_models: Mapping[str, Mapping[str, Any]]
) -> list[str]:
    match node_type:
        case BuiltinNodeTypes.TOOL:
            provider_id = ToolNodeData.model_validate(node_data).provider_id
            plugin_id = node_data.get("plugin_id")
            if plugin_id:
                return [plugin_id]
            if not provider_id:
                raise MissingProviderError("The tool node names no provider")
            return [DependenciesAnalysisService.analyze_tool_provider_reference(provider_id)]
        case BuiltinNodeTypes.DATASOURCE:
            datasource = DatasourceNodeData.model_validate(node_data)
            return [] if datasource.provider_type == DatasourceProviderType.LOCAL_FILE else [datasource.plugin_id]
        case BuiltinNodeTypes.LLM:
            model = _llm_environment_model(node_data, llm_environment_models)
            return DependenciesAnalysisService.extract_model_node_dependencies(
                node_data if model is None else {**node_data, "model": model}
            )
        case _ if node_type == KNOWLEDGE_INDEX_NODE_TYPE:
            return _knowledge_index_plugin_ids(KnowledgeConfiguration.model_validate(node_data))
        case _:
            return DependenciesAnalysisService.extract_model_node_dependencies(node_data)


def _model_plugin_id(provider: str) -> str:
    return DependenciesAnalysisService.analyze_model_provider_dependency(provider)


def _llm_environment_model(
    node_data: Mapping[str, Any], llm_environment_models: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any] | None:
    """Return the model an LLM node takes from an environment variable, or None to use the node's own.

    A reference that cannot be resolved is logged and falls back to the node's own model.
    """
    selector = node_data.get("model_selector")
    if not should_resolve_llm_model_selector(selector):
        return None
    try:
        _, variable_name = parse_llm_model_selector(selector)
        return resolve_llm_model_config(
            node_model=ModelConfig.model_validate(node_data.get("model", {})),
            variable_name=variable_name,
            variable_value=llm_environment_models[variable_name],
        ).model_dump(mode="json")
    except (ValueError, KeyError) as error:
        # ValueError is how the selector parser and the resolver refuse a reference; KeyError means the
        # workflow has no LLM environment variable of that name.
        logger.warning(
            "Skipping unresolved LLM environment model while extracting dependencies for selector %r: %s",
            selector,
            error,
        )
        return None


def _knowledge_index_plugin_ids(configuration: KnowledgeConfiguration) -> list[str]:
    retrieval = configuration.retrieval_model
    embedding = (
        [configuration.embedding_model_provider]
        if configuration.indexing_technique == IndexTechniqueType.HIGH_QUALITY
        and configuration.embedding_model_provider
        else []
    )
    reranking = (
        [retrieval.reranking_model.reranking_provider_name]
        if retrieval.reranking_mode == RerankMode.RERANKING_MODEL
        and retrieval.reranking_enable
        and retrieval.reranking_model
        and retrieval.reranking_model.reranking_provider_name
        else []
    )
    return [_model_plugin_id(provider) for provider in (*embedding, *reranking)]
