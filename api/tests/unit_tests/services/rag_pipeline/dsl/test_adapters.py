"""Kernel-facing adapters of the pipeline DSL slice, with real kernel models."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import pytest

from core.plugin.entities.plugin import PluginDependency
from domain.rag_pipeline.errors import InvalidPipelineDslError, PipelineDslWorkflowError
from services.dsl_source import YamlUrlFetchError
from services.plugin.dependencies_analysis import UndeclarablePluginError
from services.rag_pipeline.dsl import adapters as dsl_adapters
from services.rag_pipeline.dsl.adapters import (
    KnowledgeConfigurationSettingsReader,
    PluginPipelineDependencies,
    RemoteDslSourceFetcher,
    restrict_pipeline_dataset_to_creator,
)
from services.rag_pipeline.dsl.contracts import WorkflowDependencySource
from services.rag_pipeline.dsl.errors import PipelineDslSourceError, PipelineExportError
from services.rbac.contracts import RBACResourceType, ReplaceMemberBindings
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.services.pipeline_dsl_fakes import ACCOUNT_ID, WORKSPACE_ID, request_context

MARKETPLACE_DEPENDENCY = {
    "type": "marketplace",
    "value": {"marketplace_plugin_unique_identifier": "langgenius/openai:0.0.1@abc"},
}
LLM_NODE = {
    "type": "llm",
    "title": "LLM",
    "model": {"provider": "langgenius/openai/openai", "name": "gpt", "mode": "chat"},
    "prompt_template": [{"role": "system", "text": "x"}],
    "context": {"enabled": False, "variable_selector": list[str]()},
    "vision": {"enabled": False},
}
KNOWLEDGE_INDEX_NODE = {
    "type": "knowledge-index",
    "chunk_structure": "text_model",
    "indexing_technique": "high_quality",
    "embedding_model_provider": "langgenius/cohere/cohere",
    "embedding_model": "embed",
    "retrieval_model": {
        "search_method": "semantic_search",
        "top_k": 3,
        "reranking_enable": True,
        "reranking_model": {"reranking_provider_name": "langgenius/jina/jina", "reranking_model_name": "rerank"},
    },
}


class TestRemoteDslSourceFetcher:
    def test_returns_the_fetched_document(self) -> None:
        requested: list[str] = []

        def fetch_yaml_url(url: str) -> str:
            requested.append(url)
            return "version: 0.1.0"

        document = RemoteDslSourceFetcher(fetch_yaml_url=fetch_yaml_url).fetch("https://example.com/flow.yml")

        assert document == "version: 0.1.0"
        assert requested == ["https://example.com/flow.yml"]

    def test_a_refused_fetch_is_a_source_error_with_the_same_message(self) -> None:
        def fetch_yaml_url(_url: str) -> str:
            raise YamlUrlFetchError("Empty content from url")

        with pytest.raises(PipelineDslSourceError) as error:
            RemoteDslSourceFetcher(fetch_yaml_url=fetch_yaml_url).fetch("https://example.com/empty")

        assert str(error.value) == "Empty content from url"

    def test_any_other_failure_is_not_translated(self) -> None:
        def fetch_yaml_url(_url: str) -> str:
            raise RuntimeError("bug")

        with pytest.raises(RuntimeError, match="bug"):
            RemoteDslSourceFetcher(fetch_yaml_url=fetch_yaml_url).fetch("https://example.com/flow.yml")


class TestKnowledgeConfigurationSettingsReader:
    def test_reads_the_settings_of_a_knowledge_index_node(self) -> None:
        settings = KnowledgeConfigurationSettingsReader().read({**KNOWLEDGE_INDEX_NODE, "keyword_number": 7})

        assert settings.chunk_structure == "text_model"
        assert settings.indexing_technique == "high_quality"
        assert settings.embedding_model_provider == "langgenius/cohere/cohere"
        assert settings.embedding_model == "embed"
        assert settings.keyword_number == 7
        assert settings.retrieval_model["top_k"] == 3
        assert settings.retrieval_model["score_threshold_enabled"] is False
        assert settings.summary_index_setting is None

    def test_absent_embedding_fields_are_empty_text(self) -> None:
        settings = KnowledgeConfigurationSettingsReader().read(
            {
                "chunk_structure": "text_model",
                "indexing_technique": "economy",
                "embedding_model": None,
                "retrieval_model": {"search_method": "keyword_search", "top_k": 2},
            }
        )

        assert (settings.embedding_model_provider, settings.embedding_model, settings.keyword_number) == ("", "", 10)

    def test_an_invalid_node_is_a_workflow_error_with_the_validation_text(self) -> None:
        with pytest.raises(PipelineDslWorkflowError) as error:
            KnowledgeConfigurationSettingsReader().read({"type": "knowledge-index"})

        assert str(error.value).startswith("3 validation errors for KnowledgeConfiguration")


@dataclass
class _Records:
    stored: dict[str, list[PluginDependency]] = field(default_factory=dict)

    def remember_dependencies(self, pipeline_id: str, dependencies: Sequence[PluginDependency]) -> None:
        self.stored[pipeline_id] = list(dependencies)

    def load_dependencies(self, pipeline_id: str) -> list[PluginDependency]:
        return self.stored.get(pipeline_id, [])


@dataclass
class _PluginRuntime:
    """Stands in for the plugin runtime: reports every dependency as missing and resolves ids by name."""

    resolve_error: Exception | None = None
    missing_requests: list[tuple[str, list[PluginDependency]]] = field(default_factory=list)
    resolve_requests: list[tuple[str, list[str]]] = field(default_factory=list)

    def find_missing(self, workspace_id: str, dependencies: list[PluginDependency]) -> list[PluginDependency]:
        self.missing_requests.append((workspace_id, dependencies))
        return dependencies

    def resolve(self, workspace_id: str, plugin_ids: list[str]) -> list[PluginDependency]:
        self.resolve_requests.append((workspace_id, plugin_ids))
        if self.resolve_error is not None:
            raise self.resolve_error
        return [
            PluginDependency.model_validate(
                {"type": "package", "value": {"plugin_unique_identifier": f"{plugin_id}:1.0.0@hash"}}
            )
            for plugin_id in plugin_ids
        ]


@dataclass
class _Dependencies:
    records: _Records = field(default_factory=_Records)
    runtime: _PluginRuntime = field(default_factory=_PluginRuntime)

    @property
    def adapter(self) -> PluginPipelineDependencies:
        return PluginPipelineDependencies(
            records=self.records, find_missing=self.runtime.find_missing, resolve=self.runtime.resolve
        )

    def plugin_ids(
        self, *nodes: Mapping[str, object], llm_models: Mapping[str, Mapping[str, object]] | None = None
    ) -> list[str]:
        self.adapter.for_export(
            "workspace-1",
            WorkflowDependencySource(
                graph={"nodes": [{"data": node} for node in nodes]}, llm_environment_models=llm_models or {}
            ),
        )
        return self.runtime.resolve_requests[-1][1]


@pytest.fixture
def dependencies() -> _Dependencies:
    return _Dependencies()


class TestRestrictPipelineDatasetToCreator:
    """Regression guard for #42430: this path bypasses the dataset service, so the creator is bound here."""

    @staticmethod
    def _record_rbac_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[object, ...]]:
        calls: list[tuple[object, ...]] = []

        def replace_whitelist(*args: object) -> None:
            calls.append(("replace_whitelist", *args))

        def sync_creator(*args: object) -> None:
            calls.append(("sync_creator", *args))

        monkeypatch.setattr(dsl_adapters.RBACService.DatasetAccess, "replace_whitelist", replace_whitelist)
        monkeypatch.setattr(dsl_adapters, "try_sync_creator_access_policy_member_bindings", sync_creator)
        return calls

    def test_the_whitelist_is_replaced_and_then_the_creator_bound(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls = self._record_rbac_calls(monkeypatch)

        with config_overrides_context(RBAC_ENABLED=True):
            restrict_pipeline_dataset_to_creator(request_context(), "dataset-1")

        assert calls == [
            (
                "replace_whitelist",
                WORKSPACE_ID,
                ACCOUNT_ID,
                "dataset-1",
                ReplaceMemberBindings(automatic_include_workspace_members=False),
            ),
            ("sync_creator", WORKSPACE_ID, ACCOUNT_ID, RBACResourceType.DATASET, "dataset-1"),
        ]

    def test_nothing_is_called_without_rbac(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls = self._record_rbac_calls(monkeypatch)

        with config_overrides_context(RBAC_ENABLED=False):
            restrict_pipeline_dataset_to_creator(request_context(), "dataset-1")

        assert calls == []


class TestDeclaredDependencies:
    @pytest.mark.parametrize("declared", [None, [], ""])
    def test_no_declaration_is_empty(self, dependencies: _Dependencies, declared: object) -> None:
        assert dependencies.adapter.validate(declared) == ()

    def test_a_valid_declaration_is_normalized(self, dependencies: _Dependencies) -> None:
        assert dependencies.adapter.validate([MARKETPLACE_DEPENDENCY]) == (
            {
                "type": "marketplace",
                "value": {"marketplace_plugin_unique_identifier": "langgenius/openai:0.0.1@abc", "version": None},
                "current_identifier": None,
            },
        )

    def test_a_declaration_that_is_not_a_list_is_refused(self, dependencies: _Dependencies) -> None:
        with pytest.raises(InvalidPipelineDslError, match="Invalid dependencies in YAML content: must be a list"):
            dependencies.adapter.validate("text")

    def test_an_invalid_item_is_refused_with_the_validation_text(self, dependencies: _Dependencies) -> None:
        with pytest.raises(InvalidPipelineDslError) as error:
            dependencies.adapter.validate([{"type": "unknown"}])

        assert "validation error" in str(error.value)
        assert "PluginDependency" in str(error.value)

    def test_remembered_dependencies_are_checked_against_the_workspace(self, dependencies: _Dependencies) -> None:
        adapter = dependencies.adapter
        adapter.remember("pipeline-1", adapter.validate([MARKETPLACE_DEPENDENCY]))

        missing = adapter.missing("workspace-1", "pipeline-1")

        assert missing == [
            {
                "type": "marketplace",
                "value": {"marketplace_plugin_unique_identifier": "langgenius/openai:0.0.1@abc", "version": None},
                "current_identifier": None,
            }
        ]
        assert dependencies.runtime.missing_requests[0][0] == "workspace-1"

    def test_a_pipeline_without_a_record_has_nothing_missing(self, dependencies: _Dependencies) -> None:
        assert dependencies.adapter.missing("workspace-1", "pipeline-1") == []


class TestExportedDependencies:
    def test_resolved_dependencies_are_returned_as_json_values(self, dependencies: _Dependencies) -> None:
        exported = dependencies.adapter.for_export(
            "workspace-1",
            WorkflowDependencySource(graph={"nodes": [{"data": LLM_NODE}]}, llm_environment_models={}),
        )

        assert exported == [
            {
                "type": "package",
                "value": {"plugin_unique_identifier": "langgenius/openai:1.0.0@hash", "version": None},
                "current_identifier": None,
            }
        ]
        assert dependencies.runtime.resolve_requests == [("workspace-1", ["langgenius/openai"])]

    def test_a_plugin_that_cannot_be_declared_is_an_export_error(self, dependencies: _Dependencies) -> None:
        dependencies.runtime.resolve_error = UndeclarablePluginError("You used a remote plugin: x in the app")

        with pytest.raises(PipelineExportError, match="You used a remote plugin: x in the app"):
            dependencies.plugin_ids(LLM_NODE)

    def test_a_graph_without_nodes_needs_nothing(self, dependencies: _Dependencies) -> None:
        dependencies.adapter.for_export("workspace-1", WorkflowDependencySource(graph={}, llm_environment_models={}))

        assert dependencies.runtime.resolve_requests == [("workspace-1", [])]

    def test_model_nodes_need_their_providers_plugin(self, dependencies: _Dependencies) -> None:
        classifier = {
            "type": "question-classifier",
            "title": "Classifier",
            "query_variable_selector": ["start", "query"],
            "model": {"provider": "langgenius/anthropic/anthropic", "name": "claude", "mode": "chat"},
            "classes": [{"id": "1", "name": "a"}],
        }
        extractor = {
            "type": "parameter-extractor",
            "title": "Extractor",
            "query": ["start", "query"],
            "model": {"provider": "langgenius/gemini/google", "name": "gemini", "mode": "chat"},
            "reasoning_mode": "prompt",
            "parameters": list[object](),
        }

        assert dependencies.plugin_ids(LLM_NODE, classifier, extractor, {"type": "start"}) == [
            "langgenius/openai",
            "langgenius/anthropic",
            "langgenius/gemini",
        ]

    def test_tool_trigger_and_agent_nodes_need_their_plugins(self, dependencies: _Dependencies) -> None:
        tool = {
            "type": "tool",
            "title": "Tool",
            "provider_id": "langgenius/google/google",
            "provider_type": "builtin",
            "provider_name": "google",
            "tool_name": "search",
            "tool_label": "Search",
            "tool_configurations": dict[str, object](),
            "tool_parameters": dict[str, object](),
        }

        assert dependencies.plugin_ids(
            tool,
            {**tool, "plugin_id": "acme/tool"},
            {"type": "trigger-plugin", "plugin_id": "acme/trigger"},
            {"type": "agent", "agent_strategy_provider_name": "acme/strategy/provider"},
        ) == ["langgenius/google", "acme/tool", "acme/trigger", "acme/strategy"]

    def test_a_datasource_node_needs_its_plugin_unless_it_reads_local_files(self, dependencies: _Dependencies) -> None:
        datasource = {
            "type": "datasource",
            "title": "Datasource",
            "plugin_id": "acme/notion",
            "provider_name": "notion",
            "provider_type": "online_document",
            "datasource_name": "notion",
        }

        assert dependencies.plugin_ids(datasource, {**datasource, "provider_type": "local_file"}) == ["acme/notion"]

    def test_a_knowledge_index_node_needs_its_embedding_and_reranking_plugins(
        self, dependencies: _Dependencies
    ) -> None:
        assert dependencies.plugin_ids(KNOWLEDGE_INDEX_NODE) == ["langgenius/cohere", "langgenius/jina"]

    def test_an_economy_index_without_reranking_needs_nothing(self, dependencies: _Dependencies) -> None:
        node = {
            **KNOWLEDGE_INDEX_NODE,
            "indexing_technique": "economy",
            "retrieval_model": {"search_method": "keyword_search", "top_k": 3, "reranking_enable": False},
        }

        assert dependencies.plugin_ids(node) == []

    @pytest.mark.parametrize(
        ("retrieval", "expected"),
        [
            pytest.param(
                {
                    "retrieval_mode": "multiple",
                    "multiple_retrieval_config": {
                        "top_k": 3,
                        "reranking_mode": "reranking_model",
                        "reranking_model": {"provider": "langgenius/jina/jina", "model": "rerank"},
                    },
                },
                ["langgenius/jina"],
                id="reranking-model",
            ),
            pytest.param(
                {
                    "retrieval_mode": "multiple",
                    "multiple_retrieval_config": {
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
                },
                ["langgenius/cohere"],
                id="weighted-score",
            ),
            pytest.param(
                {
                    "retrieval_mode": "single",
                    "single_retrieval_config": {
                        "model": {"provider": "langgenius/openai/openai", "name": "gpt", "mode": "chat"}
                    },
                },
                ["langgenius/openai"],
                id="single",
            ),
            pytest.param({"retrieval_mode": "multiple"}, [], id="multiple-without-config"),
        ],
    )
    def test_a_knowledge_retrieval_node_needs_the_plugins_of_its_mode(
        self, dependencies: _Dependencies, retrieval: dict[str, object], expected: list[str]
    ) -> None:
        node = {
            "type": "knowledge-retrieval",
            "title": "Retrieval",
            "query_variable_selector": ["start", "query"],
            "dataset_ids": ["dataset-1"],
            **retrieval,
        }

        assert dependencies.plugin_ids(node) == expected

    @pytest.mark.parametrize(
        "node",
        [
            pytest.param({"type": "tool"}, id="rejected-by-its-model"),
            pytest.param({**LLM_NODE, "model": {"provider": "", "name": "gpt", "mode": "chat"}}, id="no-provider"),
            pytest.param(
                {
                    "type": "tool",
                    "title": "Tool",
                    "provider_id": "",
                    "provider_type": "builtin",
                    "provider_name": "",
                    "tool_name": "search",
                    "tool_label": "Search",
                    "tool_configurations": dict[str, object](),
                    "tool_parameters": dict[str, object](),
                },
                id="tool-without-a-provider",
            ),
            pytest.param(
                {**LLM_NODE, "model": {"provider": "a/b/c/d", "name": "gpt", "mode": "chat"}}, id="malformed-provider"
            ),
        ],
    )
    def test_a_node_that_cannot_be_read_is_skipped_and_logged(
        self, dependencies: _Dependencies, node: dict[str, object], caplog: pytest.LogCaptureFixture
    ) -> None:
        assert dependencies.plugin_ids(node, LLM_NODE) == ["langgenius/openai"]
        assert [(record.message, record.exc_info is not None) for record in caplog.records] == [
            ("Error extracting node dependency", True)
        ]

    def test_an_llm_node_takes_its_model_from_an_environment_variable(self, dependencies: _Dependencies) -> None:
        node = {**LLM_NODE, "model_selector": ["env", "shared_model"]}

        plugin_ids = dependencies.plugin_ids(
            node,
            llm_models={"shared_model": {"provider": "langgenius/anthropic/anthropic", "name": "c", "mode": "chat"}},
        )

        assert plugin_ids == ["langgenius/anthropic"]

    @pytest.mark.parametrize("selector", [[], ["env", "missing_model"], ["start", "MODEL"]])
    def test_an_unresolved_model_reference_falls_back_to_the_nodes_model(
        self, dependencies: _Dependencies, selector: list[str]
    ) -> None:
        assert dependencies.plugin_ids({**LLM_NODE, "model_selector": selector}) == ["langgenius/openai"]
