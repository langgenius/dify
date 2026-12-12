import contextlib
import re
from collections.abc import Mapping
from typing import Any

from werkzeug.exceptions import NotFound

from configs import dify_config
from constants.trigger import TRIGGER_PLUGIN_NODE_TYPE
from core.app.app_config.entities import DatasetRetrieveConfigEntity
from core.helper import marketplace
from core.plugin.entities.plugin import PluginDependency, PluginDependencyType, PluginInstallationSource
from core.plugin.impl.plugin import PluginInstaller
from core.rag.rerank.rerank_type import RerankMode
from core.workflow.nodes.knowledge_retrieval.entities import KnowledgeRetrievalNodeData
from graphon.enums import BuiltinNodeTypes
from graphon.nodes.llm.entities import LLMNodeData
from graphon.nodes.parameter_extractor.entities import ParameterExtractorNodeData
from graphon.nodes.question_classifier.entities import QuestionClassifierNodeData
from models.provider_ids import GenericProviderID, ModelProviderID, ToolProviderID

# Compile regex patterns at module level for better performance
_VERSION_REGEX = re.compile(r":(?P<version>[0-9]+(?:\.[0-9]+){2}(?:[+-][0-9A-Za-z.-]+)?)(?:@|$)")
_PLUGIN_ID_REGEX = re.compile(r"^[a-z0-9_-]+/[a-z0-9_-]+$")


def is_pinned_unique_identifier(identifier: str) -> bool:
    """Return True when an identifier carries both version and package digest (author/plugin:version@checksum)."""
    return ":" in identifier and "@" in identifier


def plugin_id_from_identifier(identifier: str) -> str:
    """Normalize either a bare plugin_id or a pinned plugin_unique_identifier to author/plugin."""
    return identifier.split("@", 1)[0].split(":", 1)[0]


class MissingProviderError(ValueError):
    """A workflow node names no provider where it needs one."""


class UndeclarablePluginError(ValueError):
    """An installed plugin cannot be declared as a dependency: a remote debugging plugin, or an unknown source."""


class DependenciesAnalysisService:
    @classmethod
    def analyze_tool_provider_reference(cls, provider: str) -> str:
        if re.fullmatch(r"[a-z0-9_-]+/[a-z0-9_-]+", provider):
            return provider
        return cls.analyze_tool_dependency(provider)

    @classmethod
    def extract_external_node_dependencies(cls, node_data: Mapping[str, Any]) -> list[str]:
        """Extract plugin IDs from workflow nodes that contain direct plugin references."""
        node_type = node_data.get("type")
        if node_type == TRIGGER_PLUGIN_NODE_TYPE:
            plugin_id = node_data.get("plugin_id")
            return [plugin_id] if isinstance(plugin_id, str) and plugin_id else []

        if node_type == BuiltinNodeTypes.DATASOURCE:
            plugin_id = node_data.get("plugin_id")
            if node_data.get("provider_type") != "local_file" and isinstance(plugin_id, str) and plugin_id:
                return [plugin_id]
            return []

        if node_type != BuiltinNodeTypes.AGENT or node_data.get("agent_node_kind") == "dify_agent":
            return []

        dependencies = []
        strategy_provider = node_data.get("agent_strategy_provider_name")
        if isinstance(strategy_provider, str) and strategy_provider:
            try:
                if re.fullmatch(r"[a-z0-9_-]+/[a-z0-9_-]+", strategy_provider):
                    dependencies.append(strategy_provider)
                else:
                    dependencies.append(GenericProviderID(strategy_provider).plugin_id)
            except (ValueError, NotFound):
                pass

        parameters = node_data.get("agent_parameters")
        if not isinstance(parameters, Mapping):
            return dependencies
        for parameter in parameters.values():
            if not isinstance(parameter, Mapping) or not isinstance(parameter.get("value"), list):
                continue
            for tool in parameter["value"]:
                if not isinstance(tool, Mapping):
                    continue
                provider_type = tool.get("provider_type", tool.get("type"))
                if provider_type not in (None, "builtin", "plugin"):
                    continue
                plugin_id = tool.get("plugin_id")
                if isinstance(plugin_id, str) and plugin_id:
                    dependencies.append(plugin_id)
                    continue
                provider = tool.get("provider_id") or tool.get("provider_name") or tool.get("provider")
                if not isinstance(provider, str):
                    continue
                with contextlib.suppress(ValueError, NotFound):
                    dependencies.append(cls.analyze_tool_provider_reference(provider))
        return dependencies

    @classmethod
    def extract_model_node_dependencies(cls, node_data: Mapping[str, Any]) -> list[str]:
        """Extract the model provider plugins of a workflow node that runs or retrieves with models.

        Covers LLM, question classifier, parameter extractor and knowledge retrieval nodes; any other node
        yields nothing. Node data its model rejects raises ``pydantic.ValidationError``, a node without a
        provider ``MissingProviderError``, and a malformed provider id ``ValueError``.
        """
        match node_data.get("type"):
            case BuiltinNodeTypes.LLM:
                providers = [LLMNodeData.model_validate(node_data).model.provider]
            case BuiltinNodeTypes.QUESTION_CLASSIFIER:
                providers = [QuestionClassifierNodeData.model_validate(node_data).model.provider]
            case BuiltinNodeTypes.PARAMETER_EXTRACTOR:
                providers = [ParameterExtractorNodeData.model_validate(node_data).model.provider]
            case BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL:
                providers = _knowledge_retrieval_providers(KnowledgeRetrievalNodeData.model_validate(node_data))
            case _:
                providers = []
        if not all(providers):
            raise MissingProviderError("The node names no model provider")
        return [cls.analyze_model_provider_dependency(provider) for provider in providers]

    @classmethod
    def analyze_tool_dependency(cls, tool_id: str) -> str:
        """
        Analyze the dependency of a tool.

        Convert the tool id to the plugin_id
        """
        try:
            return ToolProviderID(tool_id).plugin_id
        except Exception as e:
            raise e

    @classmethod
    def analyze_model_provider_dependency(cls, model_provider_id: str) -> str:
        """
        Analyze the dependency of a model provider.

        Convert the model provider id to the plugin_id
        """
        try:
            return ModelProviderID(model_provider_id).plugin_id
        except Exception as e:
            raise e

    @classmethod
    def get_leaked_dependencies(cls, tenant_id: str, dependencies: list[PluginDependency]) -> list[PluginDependency]:
        """Return missing declared plugin dependencies in the current workspace.

        An empty declared set has no missing members and performs no I/O. Pinned
        unique identifiers are checked via the daemon's missing-dependency endpoint,
        while unpinned plugin IDs retained during offline re-export are checked
        against installed plugin IDs directly.
        """
        if not dependencies:
            return []
        pinned_identifiers: list[str] = []
        unpinned_plugin_ids: list[str] = []
        for dependency in dependencies:
            unique_identifier = dependency.value.plugin_unique_identifier
            if is_pinned_unique_identifier(unique_identifier):
                pinned_identifiers.append(unique_identifier)
            else:
                plugin_id = plugin_id_from_identifier(unique_identifier)
                if plugin_id not in unpinned_plugin_ids:
                    unpinned_plugin_ids.append(plugin_id)

        manager = PluginInstaller()

        missing_plugin_unique_identifiers = (
            {
                plugin.plugin_unique_identifier: plugin
                for plugin in manager.fetch_missing_dependencies(tenant_id, pinned_identifiers)
            }
            if pinned_identifiers
            else {}
        )
        installed_unpinned_ids = (
            {
                plugin.plugin_id
                if isinstance(plugin.plugin_id, str) and plugin.plugin_id
                else plugin_id_from_identifier(plugin.plugin_unique_identifier)
                for plugin in manager.fetch_plugin_installation_by_ids(tenant_id, unpinned_plugin_ids)
            }
            if unpinned_plugin_ids
            else set()
        )

        leaked_dependencies = []
        for dependency in dependencies:
            unique_identifier = dependency.value.plugin_unique_identifier
            is_pinned = is_pinned_unique_identifier(unique_identifier)
            is_missing = (
                unique_identifier in missing_plugin_unique_identifiers
                if is_pinned
                else plugin_id_from_identifier(unique_identifier) not in installed_unpinned_ids
            )
            if is_missing:
                if dependency.type == PluginDependencyType.Marketplace:
                    version_match = _VERSION_REGEX.search(unique_identifier)
                    if version_match and isinstance(dependency.value, PluginDependency.Marketplace):
                        dependency.value.version = version_match.group("version")

                current_identifier = (
                    missing_plugin_unique_identifiers[unique_identifier].current_identifier if is_pinned else None
                )
                leaked_dependencies.append(
                    PluginDependency(
                        type=dependency.type,
                        value=dependency.value,
                        current_identifier=current_identifier,
                    )
                )

        return leaked_dependencies

    @classmethod
    def generate_dependencies(cls, tenant_id: str, dependencies: list[str]) -> list[PluginDependency]:
        """Resolve declared plugin IDs, without I/O for a dependency-free App.

        Nonempty inputs preserve daemon validation and failure behavior. Plugin IDs
        referenced by the App that are not currently installed in the workspace are
        retained as Marketplace plugin declarations so re-exporting does not drop
        dependency metadata.
        """
        if not dependencies:
            return []
        ordered_dependencies = list(dict.fromkeys(dependencies))
        manager = PluginInstaller()
        plugins = manager.fetch_plugin_installation_by_ids(tenant_id, ordered_dependencies)
        result = []
        installed_ids: set[str] = set()
        for plugin in plugins:
            installed_ids.add(
                plugin.plugin_id
                if isinstance(plugin.plugin_id, str) and plugin.plugin_id
                else plugin_id_from_identifier(plugin.plugin_unique_identifier)
            )
            if plugin.source == PluginInstallationSource.Github:
                result.append(
                    PluginDependency(
                        type=PluginDependencyType.Github,
                        value=PluginDependency.Github(
                            repo=plugin.meta["repo"],
                            version=plugin.meta["version"],
                            package=plugin.meta["package"],
                            github_plugin_unique_identifier=plugin.plugin_unique_identifier,
                        ),
                    )
                )
            elif plugin.source == PluginInstallationSource.Marketplace:
                result.append(
                    PluginDependency(
                        type=PluginDependencyType.Marketplace,
                        value=PluginDependency.Marketplace(
                            marketplace_plugin_unique_identifier=plugin.plugin_unique_identifier
                        ),
                    )
                )
            elif plugin.source == PluginInstallationSource.Package:
                result.append(
                    PluginDependency(
                        type=PluginDependencyType.Package,
                        value=PluginDependency.Package(plugin_unique_identifier=plugin.plugin_unique_identifier),
                    )
                )
            elif plugin.source == PluginInstallationSource.Remote:
                raise UndeclarablePluginError(
                    f"You used a remote plugin: {plugin.plugin_unique_identifier} in the app, please remove it first"
                    + " if you want to export the DSL."
                )
            else:
                raise UndeclarablePluginError(f"Unknown plugin source: {plugin.source}")

        for dep_id in ordered_dependencies:
            if dep_id not in installed_ids and _PLUGIN_ID_REGEX.fullmatch(dep_id):
                result.append(
                    PluginDependency(
                        type=PluginDependencyType.Marketplace,
                        value=PluginDependency.Marketplace(marketplace_plugin_unique_identifier=dep_id),
                    )
                )

        return result

    @classmethod
    def generate_latest_dependencies(cls, dependencies: list[str]) -> list[PluginDependency]:
        """Resolve latest declared plugin versions when marketplace is enabled.

        Empty input produces an empty result without an irrelevant remote call;
        errors for nonempty enabled requests continue to propagate unchanged.
        """
        if not dependencies:
            return []
        dependencies = list(set(dependencies))
        if not dify_config.MARKETPLACE_ENABLED:
            return []
        deps = marketplace.batch_fetch_plugin_manifests(dependencies)
        return [
            PluginDependency(
                type=PluginDependencyType.Marketplace,
                value=PluginDependency.Marketplace(marketplace_plugin_unique_identifier=dep.latest_package_identifier),
            )
            for dep in deps
        ]


def _knowledge_retrieval_providers(node: KnowledgeRetrievalNodeData) -> list[str]:
    match node.retrieval_mode:
        case DatasetRetrieveConfigEntity.RetrieveStrategy.MULTIPLE if node.multiple_retrieval_config:
            config = node.multiple_retrieval_config
            if config.reranking_mode == RerankMode.RERANKING_MODEL and config.reranking_model:
                return [config.reranking_model.provider]
            if config.reranking_mode == RerankMode.WEIGHTED_SCORE and config.weights:
                return [config.weights.vector_setting.embedding_provider_name]
            return []
        case DatasetRetrieveConfigEntity.RetrieveStrategy.SINGLE if node.single_retrieval_config:
            return [node.single_retrieval_config.model.provider]
        case _:
            return []
