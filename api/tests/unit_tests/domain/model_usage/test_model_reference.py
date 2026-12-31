import copy

import pytest

from domain.model_usage.model_reference import (
    ModelReference,
    ModelReferenceKind,
    ModelReferenceType,
    canonical_provider_id,
    extract_model_references,
)


def _llm_node(
    *,
    node_id: str = "llm-node",
    node_type: str = "llm",
    title: str = "LLM",
    model: object = None,
    model_selector: object = None,
) -> dict[str, object]:
    data: dict[str, object] = {"type": node_type, "title": title}
    if model is not None:
        data["model"] = model
    if model_selector is not None:
        data["model_selector"] = model_selector
    return {"id": node_id, "data": data}


def _graph(*nodes: dict[str, object]) -> dict[str, object]:
    return {"nodes": list(nodes), "edges": []}


def _environment_variable(provider: str, name: str, mode: str | None = "chat") -> dict[str, object]:
    value: dict[str, object] = {"provider": provider, "name": name}
    if mode is not None:
        value["mode"] = mode
    return {"name": "shared_model", "value_type": "llm", "value": value}


@pytest.mark.parametrize("node_type", ["llm", "question-classifier", "parameter-extractor"])
def test_llm_shaped_nodes_report_their_model(node_type: str) -> None:
    graph = _graph(
        _llm_node(
            node_type=node_type,
            model={"provider": "langgenius/openai/openai", "name": "gpt-4o", "mode": "chat"},
        )
    )

    references = extract_model_references(graph, {})

    assert references == (
        ModelReference(
            provider="langgenius/openai/openai",
            model="gpt-4o",
            mode="chat",
            model_type=ModelReferenceType.LLM,
            kind=ModelReferenceKind.LLM,
            node_id="llm-node",
            node_title="LLM",
            node_type=node_type,
            dynamic=False,
        ),
    )


def test_knowledge_retrieval_reports_query_metadata_and_reranking_models() -> None:
    graph = _graph(
        {
            "id": "retrieval-node",
            "data": {
                "type": "knowledge-retrieval",
                "title": "Retrieval",
                "dataset_ids": ["dataset-1"],
                "retrieval_mode": "single",
                "metadata_filtering_mode": "automatic",
                "single_retrieval_config": {
                    "model": {"provider": "langgenius/openai/openai", "name": "gpt-4o", "mode": "chat"}
                },
                "metadata_model_config": {
                    "provider": "langgenius/openai/openai",
                    "name": "gpt-4o-mini",
                    "mode": "chat",
                },
                "multiple_retrieval_config": {
                    "reranking_enable": True,
                    "reranking_mode": "reranking_model",
                    "reranking_model": {
                        "provider": "langgenius/cohere/cohere",
                        "model": "rerank-multilingual-v3.0",
                    },
                },
            },
        }
    )

    references = extract_model_references(graph, {})

    assert [(reference.kind, reference.model, reference.model_type) for reference in references] == [
        (ModelReferenceKind.LLM, "gpt-4o", ModelReferenceType.LLM),
        (ModelReferenceKind.METADATA, "gpt-4o-mini", ModelReferenceType.LLM),
        (ModelReferenceKind.RERANK, "rerank-multilingual-v3.0", ModelReferenceType.RERANK),
    ]


def test_knowledge_retrieval_without_optional_models_reports_only_present_ones() -> None:
    graph = _graph(
        {
            "id": "retrieval-node",
            "data": {
                "type": "knowledge-retrieval",
                "title": "Retrieval",
                "dataset_ids": ["dataset-1"],
                "retrieval_mode": "multiple",
                "multiple_retrieval_config": {"top_k": 4, "reranking_enable": False},
            },
        }
    )

    assert extract_model_references(graph, {}) == ()


def test_disabled_reranking_model_is_not_reported() -> None:
    graph = _graph(
        {
            "id": "retrieval-node",
            "data": {
                "type": "knowledge-retrieval",
                "title": "Retrieval",
                "dataset_ids": ["dataset-1"],
                "retrieval_mode": "multiple",
                "multiple_retrieval_config": {
                    "reranking_enable": False,
                    "reranking_mode": "reranking_model",
                    "reranking_model": {"provider": "langgenius/cohere/cohere", "model": "rerank-v3"},
                },
            },
        }
    )

    assert extract_model_references(graph, {}) == ()


def test_weighted_score_retrieval_does_not_run_the_reranking_model() -> None:
    graph = _graph(
        {
            "id": "retrieval-node",
            "data": {
                "type": "knowledge-retrieval",
                "title": "Retrieval",
                "dataset_ids": ["dataset-1"],
                "retrieval_mode": "multiple",
                "multiple_retrieval_config": {
                    "reranking_enable": True,
                    "reranking_mode": "weighted_score",
                    "reranking_model": {"provider": "langgenius/cohere/cohere", "model": "rerank-v3"},
                    "weights": {"weight_type": "customized", "vector_setting": {"vector_weight": 0.7}},
                },
            },
        }
    )

    assert extract_model_references(graph, {}) == ()


def test_stale_single_retrieval_config_of_a_multiple_mode_node_is_ignored() -> None:
    graph = _graph(
        {
            "id": "retrieval-node",
            "data": {
                "type": "knowledge-retrieval",
                "title": "Retrieval",
                "dataset_ids": ["dataset-1"],
                "retrieval_mode": "multiple",
                "single_retrieval_config": {
                    "model": {"provider": "langgenius/openai/openai", "name": "gpt-4o", "mode": "chat"}
                },
            },
        }
    )

    assert extract_model_references(graph, {}) == ()


@pytest.mark.parametrize("metadata_filtering_mode", ["disabled", "manual", None])
def test_metadata_model_is_not_reported_unless_filtering_is_automatic(
    metadata_filtering_mode: str | None,
) -> None:
    graph = _graph(
        {
            "id": "retrieval-node",
            "data": {
                "type": "knowledge-retrieval",
                "title": "Retrieval",
                "dataset_ids": ["dataset-1"],
                "retrieval_mode": "multiple",
                "metadata_filtering_mode": metadata_filtering_mode,
                "metadata_model_config": {
                    "provider": "langgenius/openai/openai",
                    "name": "gpt-4o-mini",
                    "mode": "chat",
                },
            },
        }
    )

    assert extract_model_references(graph, {}) == ()


def test_knowledge_retrieval_v2_reports_top_level_metadata_and_reranking_models() -> None:
    graph = _graph(
        {
            "id": "retrieval-v2-node",
            "data": {
                "type": "knowledge-retrieval-v2",
                "title": "Retrieval",
                "control_space_ids": ["space-1"],
                "metadata_filtering_mode": "automatic",
                "reranking_model": {
                    "provider": "langgenius/cohere/cohere",
                    "model": "rerank-multilingual-v3.0",
                },
                "metadata_model_config": {
                    "provider": "langgenius/openai/openai",
                    "name": "gpt-4o-mini",
                    "mode": "chat",
                },
            },
        }
    )

    references = extract_model_references(graph, {})

    assert sorted((reference.kind, reference.model) for reference in references) == [
        (ModelReferenceKind.METADATA, "gpt-4o-mini"),
        (ModelReferenceKind.RERANK, "rerank-multilingual-v3.0"),
    ]


def test_knowledge_retrieval_v2_without_models_reports_nothing() -> None:
    graph = _graph(
        {
            "id": "retrieval-v2-node",
            "data": {
                "type": "knowledge-retrieval-v2",
                "title": "Retrieval",
                "control_space_ids": ["space-1"],
                "top_n": 4,
            },
        }
    )

    assert extract_model_references(graph, {}) == ()


def test_agent_parameter_model_selector_is_reported() -> None:
    graph = _graph(
        {
            "id": "agent-node",
            "data": {
                "type": "agent",
                "title": "Agent",
                "agent_parameters": {
                    "model": {
                        "type": "constant",
                        "value": {
                            "provider": "langgenius/openai/openai",
                            "model": "gpt-4.1",
                            "model_type": "llm",
                        },
                    }
                },
            },
        }
    )

    references = extract_model_references(graph, {})

    assert [(reference.kind, reference.provider, reference.model) for reference in references] == [
        (ModelReferenceKind.AGENT, "langgenius/openai/openai", "gpt-4.1")
    ]


@pytest.mark.parametrize(
    "parameter_value",
    [
        ["start", "tools"],
        {"type": "variable", "value": ["start", "tools"]},
        {"provider": "langgenius/openai/openai", "model": "gpt-4o", "model_type": "rerank"},
        "gpt-4o",
        None,
    ],
)
def test_agent_parameters_that_are_not_model_selectors_are_ignored(parameter_value: object) -> None:
    graph = _graph(
        {
            "id": "agent-node",
            "data": {
                "type": "agent",
                "title": "Agent",
                "agent_parameters": {"tools": {"type": "variable", "value": parameter_value}},
            },
        }
    )

    assert extract_model_references(graph, {}) == ()


def test_agent_v2_binding_contributes_no_reference() -> None:
    graph = _graph(
        {
            "id": "agent-v2-node",
            "data": {
                "type": "agent",
                "title": "Agent",
                "version": "2",
                "agent_node_kind": "dify_agent",
                "agent_binding": {"binding_type": "roster_agent", "agent_id": "agent-1"},
            },
        }
    )

    assert extract_model_references(graph, {}) == ()


def test_environment_variable_selector_uses_the_declared_model() -> None:
    graph = _graph(
        _llm_node(
            model={"provider": "langgenius/openai/openai", "name": "gpt-4o", "mode": "chat"},
            model_selector=["env", "shared_model"],
        )
    )

    references = extract_model_references(graph, {"shared_model": _environment_variable("qwen", "qwen-max")})

    assert [(reference.provider, reference.model, reference.dynamic) for reference in references] == [
        ("langgenius/qwen/qwen", "qwen-max", True)
    ]


def test_environment_variable_selector_without_declaration_falls_back_to_node_model() -> None:
    graph = _graph(
        _llm_node(
            model={"provider": "langgenius/openai/openai", "name": "gpt-4o", "mode": "chat"},
            model_selector=["env", "missing_model"],
        )
    )

    references = extract_model_references(graph, {})

    assert [(reference.model, reference.dynamic) for reference in references] == [("gpt-4o", True)]


@pytest.mark.parametrize(
    "selector",
    [
        ["start", "MODEL"],
        ["env"],
        ["env", ""],
        "env.shared_model",
        None,
    ],
)
def test_non_environment_selectors_do_not_mark_the_node_dynamic(selector: object) -> None:
    graph = _graph(
        _llm_node(
            model={"provider": "langgenius/openai/openai", "name": "gpt-4o", "mode": "chat"},
            model_selector=selector,
        )
    )

    references = extract_model_references(graph, {})

    assert [reference.dynamic for reference in references] == [False]


def test_environment_variables_of_other_types_are_not_models() -> None:
    graph = _graph(
        _llm_node(
            model={"provider": "langgenius/openai/openai", "name": "gpt-4o", "mode": "chat"},
            model_selector=["env", "shared_model"],
        )
    )

    references = extract_model_references(
        graph,
        {"shared_model": {"name": "shared_model", "value_type": "string", "value": "gpt-4o"}},
    )

    assert [(reference.model, reference.dynamic) for reference in references] == [("gpt-4o", True)]


def test_legacy_provider_names_are_canonicalized() -> None:
    graph = _graph(
        {
            "id": "legacy-llm",
            "data": {
                "type": "llm",
                "title": "Legacy",
                "model": {"provider": "openai", "name": "gpt-4", "mode": "chat"},
            },
        }
    )

    assert [reference.provider for reference in extract_model_references(graph, {})] == ["langgenius/openai/openai"]


def test_tool_node_fields_are_not_read_as_models() -> None:
    graph = _graph(
        {
            "id": "tool-node",
            "data": {
                "type": "tool",
                "title": "Tool",
                "provider_id": "langgenius/openai/openai",
                "provider_name": "openai",
                "tool_name": "gpt-4o",
                "tool_parameters": {"model": {"value": "gpt-4o", "type": "constant"}},
            },
        }
    )

    assert extract_model_references(graph, {}) == ()


@pytest.mark.parametrize(
    "graph",
    [
        {},
        {"nodes": None},
        {"nodes": "not-a-list"},
        {"nodes": []},
        {"nodes": [None, 1, "text"]},
        {"nodes": [{"id": "no-data"}]},
        {"nodes": [{"id": "bad-data", "data": "text"}]},
        {"nodes": [{"data": {"type": "llm", "model": {"provider": "openai", "name": "gpt-4o"}}}]},
        {"nodes": [{"id": "blank-model", "data": {"type": "llm", "model": {"provider": "", "name": " "}}}]},
    ],
)
def test_malformed_graphs_yield_no_references(graph: dict[str, object]) -> None:
    assert extract_model_references(graph, {}) == ()


def test_duplicate_models_on_distinct_nodes_stay_separate_references() -> None:
    model = {"provider": "langgenius/openai/openai", "name": "gpt-4o", "mode": "chat"}
    graph = _graph(_llm_node(node_id="first", model=model), _llm_node(node_id="second", model=model))

    references = extract_model_references(graph, {})

    assert [reference.node_id for reference in references] == ["first", "second"]


def test_extraction_does_not_mutate_its_inputs() -> None:
    graph = _graph(
        _llm_node(
            model={"provider": "langgenius/openai/openai", "name": "gpt-4o", "mode": "chat"},
            model_selector=["env", "shared_model"],
        )
    )
    environment_variables = {"shared_model": _environment_variable("qwen", "qwen-max")}
    graph_snapshot = copy.deepcopy(graph)
    environment_snapshot = copy.deepcopy(environment_variables)

    extract_model_references(graph, environment_variables)

    assert graph == graph_snapshot
    assert environment_variables == environment_snapshot


@pytest.mark.parametrize(
    ("provider", "expected"),
    [
        ("openai", "langgenius/openai/openai"),
        (" langgenius/openai/openai ", "langgenius/openai/openai"),
        ("langgenius/azure/azure", "langgenius/azure/azure"),
        ("custom_provider", "langgenius/custom_provider/custom_provider"),
        ("Weird Provider", "Weird Provider"),
        ("", ""),
    ],
)
def test_canonical_provider_id(provider: str, expected: str) -> None:
    assert canonical_provider_id(provider) == expected
