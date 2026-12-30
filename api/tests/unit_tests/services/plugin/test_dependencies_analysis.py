"""Tests for services.plugin.dependencies_analysis.DependenciesAnalysisService.

Covers: provider ID resolution, leaked dependency detection with version
extraction, dependency generation from multiple sources, and latest
dependencies via marketplace.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from core.plugin.entities.plugin import PluginDependency, PluginDependencyType, PluginInstallationSource
from services.plugin.dependencies_analysis import DependenciesAnalysisService, MissingProviderError


class TestAnalyzeToolDependency:
    def test_valid_three_part_id(self) -> None:
        result = DependenciesAnalysisService.analyze_tool_dependency("langgenius/google/google")
        assert result == "langgenius/google"

    def test_single_part_expands_to_langgenius(self) -> None:
        result = DependenciesAnalysisService.analyze_tool_dependency("websearch")
        assert result == "langgenius/websearch"

    def test_invalid_format_raises(self) -> None:
        with pytest.raises(ValueError, match="Invalid plugin id bad/format"):
            DependenciesAnalysisService.analyze_tool_dependency("bad/format")

    def test_plugin_id_reference_is_preserved(self) -> None:
        assert DependenciesAnalysisService.analyze_tool_provider_reference("acme/search") == "acme/search"


def _model(provider: str) -> dict[str, str]:
    return {"provider": provider, "name": "model", "mode": "chat"}


def _knowledge_retrieval(**retrieval: object) -> dict[str, object]:
    return {
        "type": "knowledge-retrieval",
        "title": "Retrieval",
        "query_variable_selector": ["start", "query"],
        "dataset_ids": ["dataset-1"],
        **retrieval,
    }


class TestExtractModelNodeDependencies:
    @pytest.mark.parametrize(
        ("node_data", "expected"),
        [
            pytest.param(
                {
                    "type": "llm",
                    "title": "LLM",
                    "model": _model("langgenius/openai/openai"),
                    "prompt_template": [{"role": "system", "text": "x"}],
                    "context": {"enabled": False, "variable_selector": []},
                    "vision": {"enabled": False},
                },
                ["langgenius/openai"],
                id="llm",
            ),
            pytest.param(
                {
                    "type": "question-classifier",
                    "title": "Classifier",
                    "query_variable_selector": ["start", "query"],
                    "model": _model("langgenius/anthropic/anthropic"),
                    "classes": [{"id": "1", "name": "a"}],
                },
                ["langgenius/anthropic"],
                id="question-classifier",
            ),
            pytest.param(
                {
                    "type": "parameter-extractor",
                    "title": "Extractor",
                    "query": ["start", "query"],
                    "model": _model("langgenius/gemini/google"),
                    "reasoning_mode": "prompt",
                    "parameters": [],
                },
                ["langgenius/gemini"],
                id="parameter-extractor",
            ),
            pytest.param(
                _knowledge_retrieval(
                    retrieval_mode="multiple",
                    multiple_retrieval_config={
                        "top_k": 3,
                        "reranking_mode": "reranking_model",
                        "reranking_model": {"provider": "langgenius/jina/jina", "model": "rerank"},
                    },
                ),
                ["langgenius/jina"],
                id="retrieval-reranking-model",
            ),
            pytest.param(
                _knowledge_retrieval(
                    retrieval_mode="multiple",
                    multiple_retrieval_config={
                        "top_k": 3,
                        "reranking_mode": "weighted_score",
                        "weights": {
                            "vector_setting": {
                                "vector_weight": 0.7,
                                "embedding_provider_name": "langgenius/cohere/cohere",
                                "embedding_model_name": "embed",
                            },
                            "keyword_setting": {"keyword_weight": 0.3},
                        },
                    },
                ),
                ["langgenius/cohere"],
                id="retrieval-weighted-score",
            ),
            pytest.param(
                _knowledge_retrieval(
                    retrieval_mode="multiple",
                    multiple_retrieval_config={"top_k": 3, "reranking_mode": "reranking_model"},
                ),
                [],
                id="retrieval-without-a-model",
            ),
            pytest.param(
                _knowledge_retrieval(
                    retrieval_mode="single",
                    single_retrieval_config={"model": {**_model("langgenius/openai/openai"), "completion_params": {}}},
                ),
                ["langgenius/openai"],
                id="retrieval-single",
            ),
            pytest.param({"type": "start"}, [], id="other-node"),
        ],
    )
    def test_a_node_needs_the_plugins_of_the_models_it_uses(
        self, node_data: dict[str, object], expected: list[str]
    ) -> None:
        assert DependenciesAnalysisService.extract_model_node_dependencies(node_data) == expected

    def test_a_node_without_a_provider_is_a_missing_provider_error(self) -> None:
        node = {
            "type": "question-classifier",
            "title": "Classifier",
            "query_variable_selector": ["start", "query"],
            "model": _model(""),
            "classes": [{"id": "1", "name": "a"}],
        }

        with pytest.raises(MissingProviderError):
            DependenciesAnalysisService.extract_model_node_dependencies(node)

    def test_node_data_its_model_rejects_is_a_validation_error(self) -> None:
        with pytest.raises(ValidationError):
            DependenciesAnalysisService.extract_model_node_dependencies({"type": "llm"})


class TestAnalyzeModelProviderDependency:
    def test_valid_three_part_id(self) -> None:
        result = DependenciesAnalysisService.analyze_model_provider_dependency("langgenius/openai/openai")
        assert result == "langgenius/openai"

    def test_google_maps_to_gemini(self) -> None:
        result = DependenciesAnalysisService.analyze_model_provider_dependency("langgenius/google/google")
        assert result == "langgenius/gemini"

    def test_single_part_expands(self) -> None:
        result = DependenciesAnalysisService.analyze_model_provider_dependency("anthropic")
        assert result == "langgenius/anthropic"


class TestExtractExternalNodeDependencies:
    def test_legacy_agent_includes_strategy_and_plugin_tools(self) -> None:
        node_data = {
            "type": "agent",
            "agent_strategy_provider_name": "langgenius/agent/agent",
            "agent_parameters": {
                "tools": {
                    "value": [
                        {"type": "builtin", "provider_name": "langgenius/search/search"},
                        {"provider_type": "plugin", "plugin_id": "acme/custom"},
                        {"type": "api", "provider_name": "custom-api"},
                        {"type": "builtin", "provider_name": "bad/provider/format/extra"},
                    ]
                }
            },
        }

        assert DependenciesAnalysisService.extract_external_node_dependencies(node_data) == [
            "langgenius/agent",
            "langgenius/search",
            "acme/custom",
        ]

    def test_legacy_agent_accepts_plugin_id_strategy_and_legacy_tool_provider(self) -> None:
        node_data = {
            "type": "agent",
            "agent_strategy_provider_name": "acme/strategy",
            "agent_parameters": {
                "tools": {
                    "value": [
                        {"provider_type": "builtin", "provider": "acme/legacy"},
                        {"type": "builtin", "provider_name": "search"},
                    ]
                },
                "unrelated": {"value": "text"},
            },
        }

        assert DependenciesAnalysisService.extract_external_node_dependencies(node_data) == [
            "acme/strategy",
            "acme/legacy",
            "langgenius/search",
        ]

    def test_legacy_agent_skips_invalid_strategy_and_non_tool_parameters(self) -> None:
        node_data = {
            "type": "agent",
            "agent_strategy_provider_name": "invalid/provider/with/extra",
            "agent_parameters": {"choices": {"value": ["plain text", {"type": "api", "provider_id": "custom-api"}]}},
        }

        assert DependenciesAnalysisService.extract_external_node_dependencies(node_data) == []

    @pytest.mark.parametrize(
        ("node_data", "expected"),
        [
            ({"type": "trigger-plugin", "plugin_id": "acme/trigger"}, ["acme/trigger"]),
            ({"type": "datasource", "provider_type": "online_document", "plugin_id": "acme/drive"}, ["acme/drive"]),
            ({"type": "datasource", "provider_type": "local_file", "plugin_id": "langgenius/file"}, []),
            ({"type": "agent", "agent_node_kind": "dify_agent"}, []),
            ({"type": "agent", "agent_parameters": "invalid"}, []),
        ],
    )
    def test_direct_plugin_references(self, node_data: dict[str, object], expected: list[str]) -> None:
        assert DependenciesAnalysisService.extract_external_node_dependencies(node_data) == expected


class TestGetLeakedDependencies:
    def _make_dependency(
        self, identifier: str, dep_type: PluginDependencyType = PluginDependencyType.Marketplace
    ) -> PluginDependency:
        return PluginDependency(
            type=dep_type,
            value=PluginDependency.Marketplace(marketplace_plugin_unique_identifier=identifier),
        )

    @patch("services.plugin.dependencies_analysis.PluginInstaller")
    def test_returns_empty_when_all_present(self, mock_installer_cls: MagicMock) -> None:
        mock_installer_cls.return_value.fetch_missing_dependencies.return_value = list[object]()
        deps = [self._make_dependency("org/plugin:1.0.0@hash")]

        result = DependenciesAnalysisService.get_leaked_dependencies("t1", deps)

        assert result == []

    @patch("services.plugin.dependencies_analysis.PluginInstaller")
    def test_returns_missing_with_version_extracted(self, mock_installer_cls: MagicMock) -> None:
        missing = MagicMock()
        missing.plugin_unique_identifier = "org/plugin:1.2.3@hash"
        missing.current_identifier = "org/plugin:1.0.0@oldhash"
        mock_installer_cls.return_value.fetch_missing_dependencies.return_value = [missing]

        deps = [self._make_dependency("org/plugin:1.2.3@hash")]

        result = DependenciesAnalysisService.get_leaked_dependencies("t1", deps)

        assert len(result) == 1
        assert result[0].value.version == "1.2.3"

    @patch("services.plugin.dependencies_analysis.PluginInstaller")
    def test_skips_present_dependencies(self, mock_installer_cls: MagicMock) -> None:
        missing = MagicMock()
        missing.plugin_unique_identifier = "org/missing:1.0.0@hash"
        missing.current_identifier = None
        mock_installer_cls.return_value.fetch_missing_dependencies.return_value = [missing]

        deps = [
            self._make_dependency("org/present:1.0.0@hash"),
            self._make_dependency("org/missing:1.0.0@hash"),
        ]

        result = DependenciesAnalysisService.get_leaked_dependencies("t1", deps)

        assert len(result) == 1

    @patch("services.plugin.dependencies_analysis.PluginInstaller")
    def test_unpinned_plugin_id_checks_installed_plugins_when_missing(self, mock_installer_cls: MagicMock) -> None:
        mock_installer_cls.return_value.fetch_plugin_installation_by_ids.return_value = list[object]()
        deps = [self._make_dependency("langgenius/openai")]

        result = DependenciesAnalysisService.get_leaked_dependencies("t1", deps)

        mock_installer_cls.return_value.fetch_missing_dependencies.assert_not_called()
        mock_installer_cls.return_value.fetch_plugin_installation_by_ids.assert_called_once_with(
            "t1", ["langgenius/openai"]
        )
        assert len(result) == 1
        assert result[0].value.plugin_unique_identifier == "langgenius/openai"
        assert result[0].current_identifier is None

    @patch("services.plugin.dependencies_analysis.PluginInstaller")
    def test_unpinned_plugin_id_skips_installed_plugin(self, mock_installer_cls: MagicMock) -> None:
        installed = MagicMock()
        installed.plugin_id = "langgenius/openai"
        installed.plugin_unique_identifier = "langgenius/openai:0.2.6@hash"
        mock_installer_cls.return_value.fetch_plugin_installation_by_ids.return_value = [installed]
        deps = [self._make_dependency("langgenius/openai")]

        result = DependenciesAnalysisService.get_leaked_dependencies("t1", deps)

        mock_installer_cls.return_value.fetch_missing_dependencies.assert_not_called()
        assert result == []


class TestGenerateDependencies:
    @patch("services.plugin.dependencies_analysis.PluginInstaller")
    def test_empty_declared_set_does_not_construct_plugin_daemon_client(self, mock_installer_cls: MagicMock) -> None:
        assert DependenciesAnalysisService.generate_dependencies("t1", []) == []
        mock_installer_cls.assert_not_called()

    @patch("services.plugin.dependencies_analysis.PluginInstaller")
    def test_empty_missing_set_does_not_construct_plugin_daemon_client(self, mock_installer_cls: MagicMock) -> None:
        assert DependenciesAnalysisService.get_leaked_dependencies("t1", []) == []
        mock_installer_cls.assert_not_called()

    def _make_installation(
        self, source: PluginInstallationSource, identifier: str, meta: dict[str, object] | None = None
    ) -> MagicMock:
        install = MagicMock()
        install.source = source
        install.plugin_unique_identifier = identifier
        install.meta = meta or {}
        return install

    @patch("services.plugin.dependencies_analysis.PluginInstaller")
    def test_github_source(self, mock_installer_cls: MagicMock) -> None:
        install = self._make_installation(
            PluginInstallationSource.Github,
            "org/plugin:1.0.0@hash",
            {"repo": "org/repo", "version": "v1.0", "package": "plugin.difypkg"},
        )
        mock_installer_cls.return_value.fetch_plugin_installation_by_ids.return_value = [install]

        result = DependenciesAnalysisService.generate_dependencies("t1", ["p1"])

        assert len(result) == 1
        assert result[0].type == PluginDependencyType.Github
        assert isinstance(result[0].value, PluginDependency.Github)
        assert result[0].value.repo == "org/repo"

    @patch("services.plugin.dependencies_analysis.PluginInstaller")
    def test_marketplace_source(self, mock_installer_cls: MagicMock) -> None:
        install = self._make_installation(PluginInstallationSource.Marketplace, "org/plugin:1.0.0@hash")
        mock_installer_cls.return_value.fetch_plugin_installation_by_ids.return_value = [install]

        result = DependenciesAnalysisService.generate_dependencies("t1", ["p1"])

        assert result[0].type == PluginDependencyType.Marketplace

    @patch("services.plugin.dependencies_analysis.PluginInstaller")
    def test_package_source(self, mock_installer_cls: MagicMock) -> None:
        install = self._make_installation(PluginInstallationSource.Package, "org/plugin:1.0.0@hash")
        mock_installer_cls.return_value.fetch_plugin_installation_by_ids.return_value = [install]

        result = DependenciesAnalysisService.generate_dependencies("t1", ["p1"])

        assert result[0].type == PluginDependencyType.Package

    @patch("services.plugin.dependencies_analysis.PluginInstaller")
    def test_remote_source_raises(self, mock_installer_cls: MagicMock) -> None:
        install = self._make_installation(PluginInstallationSource.Remote, "org/plugin:1.0.0@hash")
        mock_installer_cls.return_value.fetch_plugin_installation_by_ids.return_value = [install]

        with pytest.raises(ValueError, match="remote plugin"):
            DependenciesAnalysisService.generate_dependencies("t1", ["p1"])

    @patch("services.plugin.dependencies_analysis.PluginInstaller")
    def test_deduplicates_input_ids(self, mock_installer_cls: MagicMock) -> None:
        mock_installer_cls.return_value.fetch_plugin_installation_by_ids.return_value = list[object]()

        DependenciesAnalysisService.generate_dependencies("t1", ["p1", "p1", "p2"])

        call_args = mock_installer_cls.return_value.fetch_plugin_installation_by_ids.call_args[0]
        assert len(call_args[1]) == 2  # deduplicated

    @patch("services.plugin.dependencies_analysis.PluginInstaller")
    def test_retains_uninstalled_plugin_ids_as_marketplace_declarations(self, mock_installer_cls: MagicMock) -> None:
        install = self._make_installation(PluginInstallationSource.Marketplace, "langgenius/openai:0.2.6@hash")
        install.plugin_id = "langgenius/openai"
        mock_installer_cls.return_value.fetch_plugin_installation_by_ids.return_value = [install]

        result = DependenciesAnalysisService.generate_dependencies(
            "t1", ["langgenius/openai", "langgenius/tavily", "langgenius/tavily"]
        )

        assert [item.value.plugin_unique_identifier for item in result] == [
            "langgenius/openai:0.2.6@hash",
            "langgenius/tavily",
        ]
        assert [item.type for item in result] == [
            PluginDependencyType.Marketplace,
            PluginDependencyType.Marketplace,
        ]


class TestGenerateLatestDependencies:
    @patch("services.plugin.dependencies_analysis.marketplace")
    def test_empty_declared_set_does_not_call_enabled_marketplace(
        self, mock_marketplace: MagicMock, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(MARKETPLACE_ENABLED=True)
        assert DependenciesAnalysisService.generate_latest_dependencies([]) == []
        mock_marketplace.batch_fetch_plugin_manifests.assert_not_called()

    def test_returns_empty_when_marketplace_disabled(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(MARKETPLACE_ENABLED=False)

        result = DependenciesAnalysisService.generate_latest_dependencies(["p1"])

        assert result == []

    @patch("services.plugin.dependencies_analysis.marketplace")
    def test_returns_marketplace_deps_when_enabled(
        self, mock_marketplace: MagicMock, config_overrides: Callable[..., None]
    ) -> None:
        @dataclass(frozen=True)
        class _FakePluginManifest:
            latest_package_identifier: str

        config_overrides(MARKETPLACE_ENABLED=True)
        manifest = _FakePluginManifest(latest_package_identifier="org/plugin:2.0.0@newhash")
        mock_marketplace.batch_fetch_plugin_manifests.return_value = [manifest]

        result = DependenciesAnalysisService.generate_latest_dependencies(["p1"])

        assert len(result) == 1
        assert result[0].type == PluginDependencyType.Marketplace
