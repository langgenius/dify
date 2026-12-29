from __future__ import annotations

import json
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, call

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from core.app.app_config.entities import (
    AdvancedChatMessageEntity,
    AdvancedChatPromptTemplateEntity,
    AdvancedCompletionPromptTemplateEntity,
    DatasetEntity,
    DatasetRetrieveConfigEntity,
    ExternalDataVariableEntity,
    ModelConfig,
    ModelConfigEntity,
    PromptTemplateEntity,
)
from core.app.entities.app_invoke_entities import UserFrom
from core.helper import encrypter
from core.prompt.utils.prompt_template_parser import PromptTemplateParser
from core.workflow.nodes.knowledge_retrieval.entities import KnowledgeRetrievalNodeData
from core.workflow.nodes.knowledge_retrieval.knowledge_retrieval_node import KnowledgeRetrievalNode
from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionStatus
from graphon.model_runtime.entities.llm_entities import LLMMode
from graphon.model_runtime.entities.message_entities import PromptMessageRole
from graphon.runtime import RuntimeState, VariablePool
from graphon.variables import StringSegment
from graphon.variables.input_entities import VariableEntity, VariableEntityType
from models.api_based_extension import APIBasedExtension, APIBasedExtensionPoint
from models.model import Account, App, AppMode, AppModelConfig, IconType
from models.workflow import Workflow, WorkflowType
from services.errors.file import UploadFileReferenceNotFoundError
from services.knowledge.entities.metadata import Condition, MetadataFilteringCondition
from services.workflow import workflow_converter as converter_module
from services.workflow.workflow_converter import WorkflowConverter, WorkflowGraph
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import RecordingKnowledgeRetriever
from tests.workflow_test_utils import build_test_graph_init_params


@pytest.fixture
def converter() -> WorkflowConverter:
    return WorkflowConverter()


def _app_model(**kwargs: Any) -> App:
    defaults: dict[str, Any] = {
        "id": "app-1",
        "tenant_id": "tenant-1",
        "name": "Source App",
        "description": "",
        "mode": AppMode.CHAT,
        "enable_site": True,
        "enable_api": True,
        "max_active_requests": 0,
    }
    defaults.update(kwargs)
    return App(**defaults)


def _account(**kwargs: Any) -> Account:
    account_id = kwargs.pop("id", "account-1")
    account = Account(
        name=kwargs.pop("name", "Converter user"),
        email=kwargs.pop("email", "user@example.com"),
        **kwargs,
    )
    account.id = account_id
    return account


def _app_model_config(**kwargs: Any) -> AppModelConfig:
    config_id = kwargs.pop("id", "config-1")
    config = AppModelConfig(app_id=kwargs.pop("app_id", "app-1"), **kwargs)
    config.id = config_id
    return config


def _build_start_graph() -> WorkflowGraph:
    return {
        "nodes": [
            {
                "id": "start",
                "position": None,
                "data": {"type": BuiltinNodeTypes.START, "variables": [{"variable": "name"}, {"variable": "city"}]},
            }
        ],
        "edges": [],
    }


def _build_model_config(mode: str | LLMMode) -> ModelConfigEntity:
    return ModelConfigEntity(provider="openai", model="gpt-4", mode=mode, parameters={}, stop=[])


@pytest.fixture
def default_variables() -> list[VariableEntity]:
    return [
        VariableEntity(variable="text_input", label="text-input", type=VariableEntityType.TEXT_INPUT),
        VariableEntity(variable="paragraph", label="paragraph", type=VariableEntityType.PARAGRAPH),
        VariableEntity(variable="select", label="select", type=VariableEntityType.SELECT),
    ]


def test__convert_to_start_node(default_variables: list[VariableEntity]) -> None:
    result = WorkflowConverter()._convert_to_start_node(default_variables)

    assert result["id"] == "start"
    assert result["data"]["type"] == BuiltinNodeTypes.START
    assert result["data"]["variables"][0]["type"] == "text-input"
    assert result["data"]["variables"][0]["variable"] == "text_input"


def test__convert_to_http_request_node_for_chatbot(
    default_variables: list[VariableEntity], unbound_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_model = _app_model(id="app_id", tenant_id="tenant_id", mode=AppMode.CHAT)

    extension = APIBasedExtension(
        tenant_id="tenant_id",
        name="api-1",
        api_key="encrypted_api_key",
        api_endpoint="https://dify.ai",
    )
    extension.id = "api_based_extension_id"

    workflow_converter = WorkflowConverter()
    monkeypatch.setattr(WorkflowConverter, "_get_api_based_extension", MagicMock(return_value=extension))
    monkeypatch.setattr(encrypter, "decrypt_token", MagicMock(return_value="api_key"))

    external_data_variables = [
        ExternalDataVariableEntity(
            variable="external_variable",
            type="api",
            config={"api_based_extension_id": "api_based_extension_id"},
        ),
    ]

    nodes, mapping = workflow_converter._convert_to_http_request_node(
        app_model=app_model,
        variables=default_variables,
        external_data_variables=external_data_variables,
        session=unbound_session,
    )

    assert len(nodes) == 2
    assert nodes[0]["data"]["type"] == BuiltinNodeTypes.HTTP_REQUEST
    assert nodes[1]["data"]["type"] == BuiltinNodeTypes.CODE
    body = json.loads(nodes[0]["data"]["body"]["data"])
    assert body["point"] == APIBasedExtensionPoint.APP_EXTERNAL_DATA_TOOL_QUERY
    assert body["params"]["query"] == "{{#sys.query#}}"
    assert body["params"]["inputs"]["text_input"] == "{{#start.text_input#}}"
    assert mapping == {"external_variable": "code_1"}


def test__convert_to_http_request_node_for_workflow_app(
    default_variables: list[VariableEntity], unbound_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_model = _app_model(id="app_id", tenant_id="tenant_id", mode=AppMode.WORKFLOW)

    extension = APIBasedExtension(
        tenant_id="tenant_id",
        name="api-1",
        api_key="encrypted_api_key",
        api_endpoint="https://dify.ai",
    )
    extension.id = "api_based_extension_id"

    workflow_converter = WorkflowConverter()
    monkeypatch.setattr(WorkflowConverter, "_get_api_based_extension", MagicMock(return_value=extension))
    monkeypatch.setattr(encrypter, "decrypt_token", MagicMock(return_value="api_key"))

    external_data_variables = [
        ExternalDataVariableEntity(
            variable="external_variable",
            type="api",
            config={"api_based_extension_id": "api_based_extension_id"},
        ),
    ]

    nodes, _ = workflow_converter._convert_to_http_request_node(
        app_model=app_model,
        variables=default_variables,
        external_data_variables=external_data_variables,
        session=unbound_session,
    )

    body = json.loads(nodes[0]["data"]["body"]["data"])
    assert body["params"]["query"] == ""


def test__convert_to_knowledge_retrieval_node_for_chatbot() -> None:
    dataset_config = DatasetEntity(
        dataset_ids=["dataset_id_1", "dataset_id_2"],
        retrieve_config=DatasetRetrieveConfigEntity(
            retrieve_strategy=DatasetRetrieveConfigEntity.RetrieveStrategy.MULTIPLE,
            top_k=5,
            score_threshold=0.8,
            reranking_model={"reranking_provider_name": "cohere", "reranking_model_name": "rerank-english-v2.0"},
            reranking_enabled=True,
        ),
    )
    model_config = ModelConfigEntity(provider="openai", model="gpt-4", mode="chat", parameters={}, stop=[])

    node = WorkflowConverter()._convert_to_knowledge_retrieval_node(
        new_app_mode=AppMode.ADVANCED_CHAT,
        dataset_config=dataset_config,
        model_config=model_config,
    )

    assert node is not None
    assert node["data"]["query_variable_selector"] == ["sys", "query"]
    assert node["data"]["multiple_retrieval_config"]["top_k"] == 5


def test__convert_to_knowledge_retrieval_node_for_workflow_app() -> None:
    dataset_config = DatasetEntity(
        dataset_ids=["dataset_id_1", "dataset_id_2"],
        retrieve_config=DatasetRetrieveConfigEntity(
            query_variable="query",
            retrieve_strategy=DatasetRetrieveConfigEntity.RetrieveStrategy.MULTIPLE,
            top_k=5,
            score_threshold=0.8,
            reranking_model={"reranking_provider_name": "cohere", "reranking_model_name": "rerank-english-v2.0"},
            reranking_enabled=True,
        ),
    )
    model_config = ModelConfigEntity(provider="openai", model="gpt-4", mode="chat", parameters={}, stop=[])

    node = WorkflowConverter()._convert_to_knowledge_retrieval_node(
        new_app_mode=AppMode.WORKFLOW,
        dataset_config=dataset_config,
        model_config=model_config,
    )

    assert node is not None
    assert node["data"]["query_variable_selector"] == ["start", "query"]


@pytest.mark.parametrize(
    ("new_app_mode", "query_variable", "expected_selector"),
    [
        (AppMode.ADVANCED_CHAT, None, ["sys", "query"]),
        (AppMode.WORKFLOW, "topic", ["start", "topic"]),
    ],
)
def test__convert_to_knowledge_retrieval_node_preserves_weighted_score_and_manual_metadata_filters(
    new_app_mode: AppMode,
    query_variable: str | None,
    expected_selector: list[str],
) -> None:
    weights = {
        "vector_setting": {
            "vector_weight": 0.1,
            "embedding_provider_name": "openai",
            "embedding_model_name": "text-embedding-3-small",
        },
        "keyword_setting": {
            "keyword_weight": 0.9,
        },
    }
    metadata_conditions = MetadataFilteringCondition(
        logical_operator="and",
        conditions=[
            Condition(name="category", comparison_operator="is", value="reports-{{topic}}"),
            Condition(name="tags", comparison_operator="in", value=["reports-{{topic}}", "archive"]),
            Condition(name="source", comparison_operator="is", value="{{ext_source}}"),
            Condition(name="year", comparison_operator="=", value=2025),
            Condition(name="note", comparison_operator="empty", value=None),
            Condition(name="unknown", comparison_operator="is", value="{{missing}}"),
        ],
    )
    dataset_config = DatasetEntity(
        dataset_ids=["dataset_id_1", "dataset_id_2"],
        retrieve_config=DatasetRetrieveConfigEntity(
            query_variable=query_variable,
            retrieve_strategy=DatasetRetrieveConfigEntity.RetrieveStrategy.MULTIPLE,
            top_k=1,
            score_threshold=None,
            rerank_mode="weighted_score",
            reranking_enabled=True,
            reranking_model=None,
            weights=weights,
            metadata_filtering_mode="manual",
            metadata_model_config=None,
            metadata_filtering_conditions=metadata_conditions,
        ),
    )
    model_config = _build_model_config(mode=LLMMode.CHAT)
    variables = [VariableEntity(variable="topic", label="Topic", type=VariableEntityType.TEXT_INPUT)]

    node = WorkflowConverter()._convert_to_knowledge_retrieval_node(
        new_app_mode=new_app_mode,
        dataset_config=dataset_config,
        model_config=model_config,
        variables=variables,
        external_data_variable_node_mapping={"ext_source": "code_1"},
    )

    assert node is not None
    data = node["data"]
    assert data["query_variable_selector"] == expected_selector
    assert data["multiple_retrieval_config"] == {
        "top_k": 1,
        "score_threshold": None,
        "reranking_mode": "weighted_score",
        "reranking_enable": True,
        "reranking_model": None,
        "weights": weights,
    }
    assert data["metadata_filtering_mode"] == "manual"
    assert data["metadata_model_config"] is None
    assert data["metadata_filtering_conditions"] == {
        "logical_operator": "and",
        "conditions": [
            {"name": "category", "comparison_operator": "is", "value": "reports-{{#start.topic#}}"},
            {"name": "tags", "comparison_operator": "in", "value": ["reports-{{#start.topic#}}", "archive"]},
            {"name": "source", "comparison_operator": "is", "value": "{{#code_1.result#}}"},
            {"name": "year", "comparison_operator": "=", "value": 2025},
            {"name": "note", "comparison_operator": "empty", "value": None},
            {"name": "unknown", "comparison_operator": "is", "value": "{{missing}}"},
        ],
    }

    # Source dataset config must not be mutated.
    assert dataset_config.retrieve_config.metadata_filtering_conditions is not None
    assert dataset_config.retrieve_config.metadata_filtering_conditions.conditions is not None
    assert dataset_config.retrieve_config.metadata_filtering_conditions.conditions[0].value == "reports-{{topic}}"

    # Validating and executing the converted node must send the effective settings.
    node_data = KnowledgeRetrievalNodeData.model_validate(data)
    pool = VariablePool()
    pool.add(["sys", "query"], StringSegment(value="refund"))
    pool.add(["start", "topic"], StringSegment(value="refund"))
    pool.add(["code_1", "result"], StringSegment(value="billing"))
    retriever = RecordingKnowledgeRetriever()
    kr_node = KnowledgeRetrievalNode(
        node_id="knowledge_retrieval",
        data=node_data,
        init_params=build_test_graph_init_params(
            tenant_id="tenant-1", app_id="app-1", user_id="user-1", user_from=UserFrom.ACCOUNT
        ),
        runtime_state=RuntimeState(workflow_id="wf-1", variable_pool=pool, start_at=time.perf_counter()),
        retrieval=retriever,
    )

    result = kr_node._run()

    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED, result.error
    assert len(retriever.requests) == 1
    req, _ = retriever.requests[0]
    assert req.reranking_mode == "weighted_score"
    assert req.reranking_enable is True
    assert req.weights == {
        "vector_setting": {
            "vector_weight": 0.1,
            "embedding_provider_name": "openai",
            "embedding_model_name": "text-embedding-3-small",
        },
        "keyword_setting": {"keyword_weight": 0.9},
    }
    assert req.metadata_filtering_mode == "manual"
    assert req.metadata_filtering_conditions == MetadataFilteringCondition(
        logical_operator="and",
        conditions=[
            Condition(name="category", comparison_operator="is", value="reports-refund"),
            Condition(name="tags", comparison_operator="in", value=["reports-refund", "archive"]),
            Condition(name="source", comparison_operator="is", value="billing"),
            Condition(name="year", comparison_operator="=", value=2025),
            Condition(name="note", comparison_operator="empty", value=None),
            Condition(name="unknown", comparison_operator="is", value="{{missing}}"),
        ],
    )

    # The node must not share nested weights with the source dataset config.
    data["multiple_retrieval_config"]["weights"]["vector_setting"]["vector_weight"] = 0.5
    assert dataset_config.retrieve_config.weights is not None
    assert dataset_config.retrieve_config.weights["vector_setting"]["vector_weight"] == 0.1


def test__convert_to_knowledge_retrieval_node_preserves_single_retrieval_manual_metadata_filters() -> None:
    dataset_config = DatasetEntity(
        dataset_ids=["dataset_id_1"],
        retrieve_config=DatasetRetrieveConfigEntity(
            retrieve_strategy=DatasetRetrieveConfigEntity.RetrieveStrategy.SINGLE,
            metadata_filtering_mode="manual",
            metadata_model_config=None,
            metadata_filtering_conditions=MetadataFilteringCondition(
                logical_operator="and",
                conditions=[Condition(name="category", comparison_operator="is", value="reports-{{topic}}")],
            ),
        ),
    )
    model_config = _build_model_config(mode=LLMMode.CHAT)
    variables = [VariableEntity(variable="topic", label="Topic", type=VariableEntityType.TEXT_INPUT)]

    node = WorkflowConverter()._convert_to_knowledge_retrieval_node(
        new_app_mode=AppMode.ADVANCED_CHAT,
        dataset_config=dataset_config,
        model_config=model_config,
        variables=variables,
    )

    assert node is not None
    data = node["data"]
    assert data["retrieval_mode"] == "single"
    assert data["multiple_retrieval_config"] is None
    assert data["single_retrieval_config"] is not None
    assert data["metadata_filtering_mode"] == "manual"
    assert data["metadata_model_config"] is None
    assert data["metadata_filtering_conditions"] == {
        "logical_operator": "and",
        "conditions": [{"name": "category", "comparison_operator": "is", "value": "reports-{{#start.topic#}}"}],
    }

    validated = KnowledgeRetrievalNodeData.model_validate(data)
    assert validated.metadata_filtering_mode == "manual"


def test__convert_to_knowledge_retrieval_node_preserves_single_retrieval_automatic_metadata_filters() -> None:
    dataset_config = DatasetEntity(
        dataset_ids=["dataset_id_1"],
        retrieve_config=DatasetRetrieveConfigEntity(
            retrieve_strategy=DatasetRetrieveConfigEntity.RetrieveStrategy.SINGLE,
            metadata_filtering_mode="automatic",
            metadata_model_config=ModelConfig(
                provider="openai", name="gpt-4o", mode=LLMMode.CHAT, completion_params={"temperature": 0.2}
            ),
            metadata_filtering_conditions=MetadataFilteringCondition(logical_operator="or", conditions=[]),
        ),
    )
    model_config = _build_model_config(mode=LLMMode.CHAT)

    node = WorkflowConverter()._convert_to_knowledge_retrieval_node(
        new_app_mode=AppMode.ADVANCED_CHAT,
        dataset_config=dataset_config,
        model_config=model_config,
    )

    assert node is not None
    data = node["data"]
    assert data["retrieval_mode"] == "single"
    assert data["multiple_retrieval_config"] is None
    assert data["single_retrieval_config"] is not None
    assert data["metadata_filtering_mode"] == "automatic"
    assert data["metadata_model_config"] == {
        "provider": "openai",
        "name": "gpt-4o",
        "mode": "chat",
        "completion_params": {"temperature": 0.2},
    }
    assert data["metadata_filtering_conditions"] == {"logical_operator": "or", "conditions": []}

    validated = KnowledgeRetrievalNodeData.model_validate(data)
    assert validated.metadata_filtering_mode == "automatic"


def test__convert_to_knowledge_retrieval_node_handles_disabled_reranking_and_missing_optional_fields() -> None:
    dataset_config = DatasetEntity(
        dataset_ids=["dataset_id_1"],
        retrieve_config=DatasetRetrieveConfigEntity(
            retrieve_strategy=DatasetRetrieveConfigEntity.RetrieveStrategy.MULTIPLE,
            top_k=4,
            score_threshold=0.5,
            rerank_mode=None,
            reranking_enabled=False,
            reranking_model=None,
            weights=None,
            metadata_filtering_mode=None,
            metadata_model_config=None,
            metadata_filtering_conditions=None,
        ),
    )

    node = WorkflowConverter()._convert_to_knowledge_retrieval_node(
        new_app_mode=AppMode.ADVANCED_CHAT,
        dataset_config=dataset_config,
        model_config=_build_model_config(mode=LLMMode.CHAT),
    )

    assert node is not None
    data = node["data"]
    assert data["multiple_retrieval_config"] == {
        "top_k": 4,
        "score_threshold": 0.5,
        "reranking_mode": "reranking_model",
        "reranking_enable": False,
        "reranking_model": None,
        "weights": None,
    }
    assert data["metadata_filtering_mode"] == "disabled"
    assert data["metadata_model_config"] is None
    assert data["metadata_filtering_conditions"] is None
    KnowledgeRetrievalNodeData.model_validate(data)


@pytest.mark.parametrize(
    ("source_mode", "expected_mode", "expected_selector"),
    [
        (AppMode.CHAT, AppMode.ADVANCED_CHAT, ["sys", "query"]),
        (AppMode.COMPLETION, AppMode.WORKFLOW, ["start", "topic"]),
    ],
)
def test_convert_to_workflow_preserves_knowledge_filters_and_weighted_ranking_end_to_end(
    converter: WorkflowConverter,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    source_mode: AppMode,
    expected_mode: AppMode,
    expected_selector: list[str],
) -> None:
    dataset_configs = {
        "retrieval_model": "multiple",
        "top_k": 1,
        "score_threshold_enabled": False,
        "reranking_mode": "weighted_score",
        "reranking_enable": False,
        "weights": {
            "weight_type": "customized",
            "vector_setting": {
                "vector_weight": 0.1,
                "embedding_provider_name": "openai",
                "embedding_model_name": "text-embedding-3-small",
            },
            "keyword_setting": {
                "keyword_weight": 0.9,
            },
        },
        "metadata_filtering_mode": "manual",
        "metadata_filtering_conditions": {
            "logical_operator": "and",
            "conditions": [
                {
                    "name": "category",
                    "comparison_operator": "is",
                    "value": "reports-{{topic}}",
                }
            ],
        },
        "datasets": {
            "strategy": "router",
            "datasets": [
                {"dataset": {"id": "ds-1", "enabled": True}},
                {"dataset": {"id": "ds-2", "enabled": True}},
            ],
        },
    }
    source_app = _app_model(
        id="source-app",
        tenant_id="tenant-1",
        name="Source Knowledge App",
        mode=source_mode,
        app_model_config_id="cfg-source",
    )
    source_config = _app_model_config(
        id="cfg-source",
        app_id="source-app",
        provider="openai",
        model_id="gpt-4o",
        model=json.dumps({"provider": "openai", "name": "gpt-4o", "mode": "chat", "completion_params": {}}),
        pre_prompt="Answer using context about {{topic}}.",
        user_input_form=json.dumps(
            [{"text-input": {"label": "Topic", "variable": "topic", "required": True, "default": ""}}]
        ),
        dataset_query_variable="topic" if source_mode == AppMode.COMPLETION else None,
        dataset_configs=json.dumps(dataset_configs),
    )
    sqlite_session.add_all([source_app, source_config])
    sqlite_session.commit()
    original_dataset_configs_json = source_config.dataset_configs

    monkeypatch.setattr(converter_module.app_was_created, "send", MagicMock())

    new_app = converter.convert_to_workflow(
        app_model=source_app,
        account=_account(id="account-1"),
        name="Converted Knowledge App",
        icon_type="emoji",
        icon="robot",
        icon_background="#ffffff",
        session=sqlite_session,
    )

    assert new_app.mode == expected_mode
    workflow = sqlite_session.scalar(select(Workflow).where(Workflow.app_id == new_app.id))
    assert workflow is not None
    graph = json.loads(workflow.graph)
    kr_node = next(n for n in graph["nodes"] if n["data"]["type"] == BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL)
    kr_data = kr_node["data"]

    assert kr_data["query_variable_selector"] == expected_selector
    assert kr_data["dataset_ids"] == ["ds-1", "ds-2"]
    assert kr_data["multiple_retrieval_config"]["top_k"] == 1
    assert kr_data["multiple_retrieval_config"]["reranking_mode"] == "weighted_score"
    assert kr_data["multiple_retrieval_config"]["reranking_enable"] is True
    assert kr_data["multiple_retrieval_config"]["weights"] == {
        "vector_setting": {
            "vector_weight": 0.1,
            "embedding_provider_name": "openai",
            "embedding_model_name": "text-embedding-3-small",
        },
        "keyword_setting": {
            "keyword_weight": 0.9,
        },
    }
    assert kr_data["metadata_filtering_mode"] == "manual"
    assert kr_data["metadata_filtering_conditions"] == {
        "logical_operator": "and",
        "conditions": [
            {
                "name": "category",
                "comparison_operator": "is",
                "value": "reports-{{#start.topic#}}",
            }
        ],
    }
    KnowledgeRetrievalNodeData.model_validate(kr_data)

    # Conversion must leave the source app and its config intact.
    sqlite_session.refresh(source_app)
    sqlite_session.refresh(source_config)
    assert source_app.mode == source_mode
    assert source_config.dataset_configs == original_dataset_configs_json


def test__convert_to_llm_node_for_chatbot_simple_chat_model(default_variables: list[VariableEntity]) -> None:
    workflow_converter = WorkflowConverter()
    graph = {"nodes": [workflow_converter._convert_to_start_node(default_variables)], "edges": []}
    model_config = ModelConfigEntity(provider="openai", model="gpt-4", mode=LLMMode.CHAT.value, parameters={}, stop=[])
    prompt_template = PromptTemplateEntity(
        prompt_type=PromptTemplateEntity.PromptType.SIMPLE,
        simple_prompt_template="You are a helper for {{text_input}} and {{paragraph}}",
    )

    node = workflow_converter._convert_to_llm_node(
        original_app_mode=AppMode.CHAT,
        new_app_mode=AppMode.ADVANCED_CHAT,
        model_config=model_config,
        graph=graph,
        prompt_template=prompt_template,
    )

    assert node["data"]["type"] == BuiltinNodeTypes.LLM
    assert node["data"]["memory"] is not None
    assert node["data"]["prompt_template"][0]["role"] == "user"
    assert "{{#start.text_input#}}" in node["data"]["prompt_template"][0]["text"]


def test__convert_to_llm_node_for_chatbot_simple_chat_model_with_empty_template(
    default_variables: list[VariableEntity],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workflow_converter = WorkflowConverter()
    graph = {"nodes": [workflow_converter._convert_to_start_node(default_variables)], "edges": []}
    model_config = ModelConfigEntity(provider="openai", model="gpt-4", mode=LLMMode.CHAT.value, parameters={}, stop=[])
    prompt_template = PromptTemplateEntity(
        prompt_type=PromptTemplateEntity.PromptType.SIMPLE,
        simple_prompt_template="ignored",
    )
    monkeypatch.setattr(
        converter_module.SimplePromptTransform,
        "get_prompt_template",
        lambda self, **kwargs: {"prompt_template": PromptTemplateParser(""), "prompt_rules": {}},
    )

    node = workflow_converter._convert_to_llm_node(
        original_app_mode=AppMode.CHAT,
        new_app_mode=AppMode.ADVANCED_CHAT,
        model_config=model_config,
        graph=graph,
        prompt_template=prompt_template,
    )

    assert node["data"]["prompt_template"] == []


def test__convert_to_llm_node_for_chatbot_advanced_chat_model(default_variables: list[VariableEntity]) -> None:
    workflow_converter = WorkflowConverter()
    graph = {"nodes": [workflow_converter._convert_to_start_node(default_variables)], "edges": []}
    model_config = ModelConfigEntity(provider="openai", model="gpt-4", mode=LLMMode.CHAT.value, parameters={}, stop=[])
    prompt_template = PromptTemplateEntity(
        prompt_type=PromptTemplateEntity.PromptType.ADVANCED,
        advanced_chat_prompt_template=AdvancedChatPromptTemplateEntity(
            messages=[AdvancedChatMessageEntity(text="Hello {{text_input}}", role=PromptMessageRole.USER)]
        ),
    )

    node = workflow_converter._convert_to_llm_node(
        original_app_mode=AppMode.CHAT,
        new_app_mode=AppMode.ADVANCED_CHAT,
        model_config=model_config,
        graph=graph,
        prompt_template=prompt_template,
    )

    assert isinstance(node["data"]["prompt_template"], list)
    assert node["data"]["prompt_template"][0]["role"] == PromptMessageRole.USER.value


def test__convert_to_llm_node_for_chatbot_advanced_chat_model_without_template(
    default_variables: list[VariableEntity],
) -> None:
    workflow_converter = WorkflowConverter()
    graph = {"nodes": [workflow_converter._convert_to_start_node(default_variables)], "edges": []}
    model_config = ModelConfigEntity(provider="openai", model="gpt-4", mode=LLMMode.CHAT.value, parameters={}, stop=[])
    prompt_template = PromptTemplateEntity(
        prompt_type=PromptTemplateEntity.PromptType.ADVANCED,
        advanced_chat_prompt_template=None,
    )

    node = workflow_converter._convert_to_llm_node(
        original_app_mode=AppMode.CHAT,
        new_app_mode=AppMode.WORKFLOW,
        model_config=model_config,
        graph=graph,
        prompt_template=prompt_template,
    )

    assert node["data"]["prompt_template"] == []
    assert node["data"]["memory"] is None


def test__convert_to_llm_node_for_workflow_advanced_completion_model(default_variables: list[VariableEntity]) -> None:
    workflow_converter = WorkflowConverter()
    graph = {"nodes": [workflow_converter._convert_to_start_node(default_variables)], "edges": []}
    model_config = ModelConfigEntity(
        provider="openai",
        model="gpt-3.5-turbo-instruct",
        mode=LLMMode.COMPLETION.value,
        parameters={},
        stop=[],
    )
    prompt_template = PromptTemplateEntity(
        prompt_type=PromptTemplateEntity.PromptType.ADVANCED,
        advanced_completion_prompt_template=AdvancedCompletionPromptTemplateEntity(
            prompt="Hello {{text_input}} and {{#query#}}",
            role_prefix=AdvancedCompletionPromptTemplateEntity.RolePrefixEntity(user="Human", assistant="Assistant"),
        ),
    )

    node = workflow_converter._convert_to_llm_node(
        original_app_mode=AppMode.COMPLETION,
        new_app_mode=AppMode.ADVANCED_CHAT,
        model_config=model_config,
        graph=graph,
        prompt_template=prompt_template,
    )

    assert node["data"]["prompt_template"]["text"].find("{{#sys.query#}}") != -1
    assert node["data"]["memory"]["role_prefix"]["user"] == "Human"


def test__convert_to_end_node() -> None:
    node = WorkflowConverter()._convert_to_end_node()
    assert node["id"] == "end"
    assert node["data"]["type"] == BuiltinNodeTypes.END


def test__convert_to_answer_node() -> None:
    node = WorkflowConverter()._convert_to_answer_node()
    assert node["id"] == "answer"
    assert node["data"]["type"] == BuiltinNodeTypes.ANSWER


def test_convert_to_workflow_should_raise_when_app_model_config_is_missing(
    converter: WorkflowConverter, unbound_session: Session
) -> None:
    app_model = _app_model(app_model_config_id=None)

    with pytest.raises(ValueError, match="App model config is required"):
        converter.convert_to_workflow(
            app_model=app_model,
            account=_account(id="account-1"),
            name="new-app",
            icon_type="emoji",
            icon="robot",
            icon_background="#fff",
            session=unbound_session,
        )

    assert not unbound_session.in_transaction()


@pytest.mark.parametrize(
    ("source_mode", "expected_mode"),
    [
        (AppMode.CHAT, AppMode.ADVANCED_CHAT),
        (AppMode.COMPLETION, AppMode.WORKFLOW),
    ],
)
def test_convert_to_workflow_should_create_new_app_with_fallback_fields(
    converter: WorkflowConverter,
    monkeypatch: pytest.MonkeyPatch,
    source_mode: AppMode,
    expected_mode: AppMode,
    sqlite_session: Session,
) -> None:
    app_model_config = AppModelConfig(app_id="source-app")
    app_model_config.id = "config-1"
    sqlite_session.add(app_model_config)
    sqlite_session.flush()
    workflow = Workflow(
        tenant_id="tenant-1",
        app_id="source-app",
        type=WorkflowType.WORKFLOW,
        version=Workflow.VERSION_DRAFT,
        graph="{}",
        _features="{}",
        created_by="account-1",
        _environment_variables=[],
        _conversation_variables=[],
    )
    monkeypatch.setattr(converter, "convert_app_model_config_to_workflow", MagicMock(return_value=workflow))
    phase_events: list[str] = []
    event.listen(sqlite_session, "after_commit", lambda _session: phase_events.append("commit"))

    send_mock = MagicMock(side_effect=lambda *_args, **_kwargs: phase_events.append("signal"))
    monkeypatch.setattr(converter_module.app_was_created, "send", send_mock)

    account = _account(id="account-1")
    app_model = _app_model(
        tenant_id="tenant-1",
        id="source-app",
        name="Source App",
        mode=source_mode,
        icon_type=IconType.EMOJI,
        icon="sparkles",
        icon_background="#123456",
        enable_site=True,
        enable_api=True,
        api_rpm=10,
        api_rph=100,
        is_public=False,
        app_model_config_id="config-1",
    )

    new_app = converter.convert_to_workflow(
        app_model=app_model,
        account=account,
        name="",
        icon_type="",
        icon="",
        icon_background="",
        session=sqlite_session,
    )

    assert new_app.name == "Source App(workflow)"
    assert new_app.mode == expected_mode
    assert new_app.icon_type == IconType.EMOJI
    assert new_app.icon == "sparkles"
    assert new_app.icon_background == "#123456"
    assert new_app.created_by == "account-1"
    assert workflow.app_id == new_app.id
    assert sqlite_session.get(App, new_app.id) is new_app
    assert phase_events == ["commit", "signal", "commit"]
    send_mock.assert_called_once_with(new_app, account=account, session=sqlite_session)


def test_convert_to_workflow_revalidates_new_image_icon(
    converter: WorkflowConverter,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    app_model_config = AppModelConfig(app_id="source-app")
    app_model_config.id = "config-1"
    sqlite_session.add(app_model_config)
    sqlite_session.flush()
    workflow = Workflow(
        tenant_id="tenant-1",
        app_id="source-app",
        type=WorkflowType.WORKFLOW,
        version=Workflow.VERSION_DRAFT,
        graph="{}",
        _features="{}",
        created_by="account-1",
        _environment_variables=[],
        _conversation_variables=[],
    )

    def convert_app_model_config_to_workflow(
        app_model: App,
        app_model_config: AppModelConfig,
        account_id: str,
        session: Session,
    ) -> Workflow:
        del app_model, app_model_config, account_id, session
        return workflow

    monkeypatch.setattr(converter, "convert_app_model_config_to_workflow", convert_app_model_config_to_workflow)
    app_model = _app_model(tenant_id="tenant-1", id="source-app", app_model_config_id="config-1")

    with pytest.raises(UploadFileReferenceNotFoundError):
        converter.convert_to_workflow(
            app_model=app_model,
            account=_account(id="account-1"),
            name="Converted",
            icon_type="image",
            icon="removed-upload",
            icon_background="#ffffff",
            session=sqlite_session,
        )
    sqlite_session.rollback()

    assert sqlite_session.scalars(select(App)).all() == []


def test_convert_app_model_config_to_workflow_should_build_advanced_chat_graph_and_features(
    converter: WorkflowConverter,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    app_model = _app_model(id="app-1", tenant_id="tenant-1", mode=AppMode.CHAT)
    sqlite_session.add(app_model)
    sqlite_session.flush()
    app_config = SimpleNamespace(
        variables=[SimpleNamespace(variable="name")],
        external_data_variables=[SimpleNamespace(variable="ext")],
        dataset=SimpleNamespace(id="dataset"),
        model=SimpleNamespace(),
        prompt_template=SimpleNamespace(),
        additional_features=SimpleNamespace(file_upload=SimpleNamespace()),
        app_model_config_dict={
            "opening_statement": "hello",
            "suggested_questions": ["q1"],
            "suggested_questions_after_answer": True,
            "speech_to_text": True,
            "text_to_speech": {"enabled": True},
            "file_upload": {"enabled": True},
            "sensitive_word_avoidance": {"enabled": True},
            "retriever_resource": {"enabled": True},
        },
    )

    monkeypatch.setattr(converter, "_get_new_app_mode", MagicMock(return_value=AppMode.ADVANCED_CHAT))
    monkeypatch.setattr(converter, "_convert_to_app_config", MagicMock(return_value=app_config))
    monkeypatch.setattr(
        converter,
        "_convert_to_start_node",
        MagicMock(
            return_value={"id": "start", "position": None, "data": {"type": BuiltinNodeTypes.START, "variables": []}}
        ),
    )
    monkeypatch.setattr(
        converter,
        "_convert_to_http_request_node",
        MagicMock(
            return_value=(
                [{"id": "http", "position": None, "data": {"type": BuiltinNodeTypes.HTTP_REQUEST}}],
                {"ext": "code_1"},
            )
        ),
    )
    monkeypatch.setattr(
        converter,
        "_convert_to_knowledge_retrieval_node",
        MagicMock(
            return_value={"id": "knowledge", "position": None, "data": {"type": BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL}}
        ),
    )
    monkeypatch.setattr(
        converter,
        "_convert_to_llm_node",
        MagicMock(return_value={"id": "llm", "position": None, "data": {"type": BuiltinNodeTypes.LLM}}),
    )
    monkeypatch.setattr(
        converter,
        "_convert_to_answer_node",
        MagicMock(return_value={"id": "answer", "position": None, "data": {"type": BuiltinNodeTypes.ANSWER}}),
    )
    workflow = converter.convert_app_model_config_to_workflow(
        app_model=app_model,
        app_model_config=_app_model_config(id="cfg"),
        account_id="account-1",
        session=sqlite_session,
    )

    graph = json.loads(workflow.graph)
    node_ids = [node["id"] for node in graph["nodes"]]
    assert node_ids == ["start", "http", "knowledge", "llm", "answer"]

    features = json.loads(workflow.features)
    assert "opening_statement" in features
    assert "retriever_resource" in features
    assert sqlite_session.scalar(select(Workflow).where(Workflow.id == workflow.id)) is workflow


def test_convert_app_model_config_to_workflow_should_build_workflow_mode_with_end_node(
    converter: WorkflowConverter,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    app_model = _app_model(id="app-1", tenant_id="tenant-1", mode=AppMode.COMPLETION)
    sqlite_session.add(app_model)
    sqlite_session.flush()
    app_config = SimpleNamespace(
        variables=[SimpleNamespace(variable="name")],
        external_data_variables=[],
        dataset=SimpleNamespace(id="dataset"),
        model=SimpleNamespace(),
        prompt_template=SimpleNamespace(),
        additional_features=None,
        app_model_config_dict={
            "text_to_speech": {"enabled": False},
            "file_upload": {"enabled": False},
            "sensitive_word_avoidance": {"enabled": False},
        },
    )

    monkeypatch.setattr(converter, "_get_new_app_mode", MagicMock(return_value=AppMode.WORKFLOW))
    monkeypatch.setattr(converter, "_convert_to_app_config", MagicMock(return_value=app_config))
    monkeypatch.setattr(
        converter,
        "_convert_to_start_node",
        MagicMock(
            return_value={"id": "start", "position": None, "data": {"type": BuiltinNodeTypes.START, "variables": []}}
        ),
    )
    monkeypatch.setattr(converter, "_convert_to_knowledge_retrieval_node", MagicMock(return_value=None))
    monkeypatch.setattr(
        converter,
        "_convert_to_llm_node",
        MagicMock(return_value={"id": "llm", "position": None, "data": {"type": BuiltinNodeTypes.LLM}}),
    )
    monkeypatch.setattr(
        converter,
        "_convert_to_end_node",
        MagicMock(return_value={"id": "end", "position": None, "data": {"type": BuiltinNodeTypes.END}}),
    )
    workflow = converter.convert_app_model_config_to_workflow(
        app_model=app_model,
        app_model_config=_app_model_config(id="cfg"),
        account_id="account-1",
        session=sqlite_session,
    )

    graph = json.loads(workflow.graph)
    node_ids = [node["id"] for node in graph["nodes"]]
    assert node_ids == ["start", "llm", "end"]

    features = json.loads(workflow.features)
    assert set(features.keys()) == {"text_to_speech", "file_upload", "sensitive_word_avoidance"}
    assert sqlite_session.scalar(select(Workflow).where(Workflow.id == workflow.id)) is workflow


def test_convert_to_app_config_should_route_to_correct_manager(
    converter: WorkflowConverter,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    agent_result = SimpleNamespace(kind="agent")
    chat_result = SimpleNamespace(kind="chat")
    completion_result = SimpleNamespace(kind="completion")
    agent_get_app_config = MagicMock(return_value=agent_result)
    chat_get_app_config = MagicMock(return_value=chat_result)
    completion_get_app_config = MagicMock(return_value=completion_result)
    load_annotation_reply = MagicMock(return_value={"enabled": False})
    monkeypatch.setattr(converter_module.AgentChatAppConfigManager, "get_app_config", agent_get_app_config)
    monkeypatch.setattr(converter_module.ChatAppConfigManager, "get_app_config", chat_get_app_config)
    monkeypatch.setattr(converter_module.CompletionAppConfigManager, "get_app_config", completion_get_app_config)
    monkeypatch.setattr(converter_module, "load_annotation_reply_config", load_annotation_reply)
    agent_mode_app = _app_model(id="app-1", mode=AppMode.AGENT_CHAT, app_model_config_id="cfg-1")
    agent_flag_app = _app_model(id="app-2", mode=AppMode.CHAT, app_model_config_id="cfg-2")
    chat_app = _app_model(id="app-3", mode=AppMode.CHAT, app_model_config_id="cfg-3")
    completion_app = _app_model(id="app-4", mode=AppMode.COMPLETION, app_model_config_id="cfg-4")
    agent_mode_config = _app_model_config(id="cfg-1", app_id="app-1")
    agent_flag_config = _app_model_config(
        id="cfg-2", app_id="app-2", agent_mode=json.dumps({"enabled": True, "strategy": "react"})
    )
    chat_config = _app_model_config(id="cfg-3", app_id="app-3")
    completion_config = _app_model_config(id="cfg-4", app_id="app-4")
    sqlite_session.add_all(
        [
            agent_mode_app,
            agent_flag_app,
            chat_app,
            completion_app,
            agent_mode_config,
            agent_flag_config,
            chat_config,
            completion_config,
        ]
    )
    sqlite_session.commit()

    from_agent_mode = converter._convert_to_app_config(
        app_model=agent_mode_app,
        app_model_config=agent_mode_config,
        session=sqlite_session,
    )
    from_agent_flag = converter._convert_to_app_config(
        app_model=agent_flag_app,
        app_model_config=agent_flag_config,
        session=sqlite_session,
    )
    from_chat_mode = converter._convert_to_app_config(
        app_model=chat_app,
        app_model_config=chat_config,
        session=sqlite_session,
    )
    from_completion_mode = converter._convert_to_app_config(
        app_model=completion_app,
        app_model_config=completion_config,
        session=sqlite_session,
    )

    assert from_agent_mode is agent_result
    assert from_agent_flag is agent_result
    assert from_chat_mode is chat_result
    assert from_completion_mode is completion_result
    load_annotation_reply.assert_has_calls(
        [
            call(sqlite_session, "app-1"),
            call(sqlite_session, "app-2"),
            call(sqlite_session, "app-3"),
            call(sqlite_session, "app-4"),
        ]
    )
    assert all(
        manager_call.kwargs["annotation_reply"] == {"enabled": False}
        for manager in (agent_get_app_config, chat_get_app_config, completion_get_app_config)
        for manager_call in manager.call_args_list
    )


def test_convert_to_app_config_should_raise_for_invalid_app_mode(
    converter: WorkflowConverter, unbound_session: Session
) -> None:
    app_model = _app_model(mode=AppMode.WORKFLOW)

    with pytest.raises(ValueError, match="Invalid app mode"):
        converter._convert_to_app_config(
            app_model=app_model, app_model_config=_app_model_config(id="cfg"), session=unbound_session
        )


def test_convert_to_http_request_node_should_skip_non_api_and_missing_extension_id(
    converter: WorkflowConverter,
    unbound_session: Session,
) -> None:
    app_model = _app_model(id="app-1", tenant_id="tenant-1", mode=AppMode.CHAT)
    external_data_variables = [
        ExternalDataVariableEntity(variable="skip_type", type="dataset", config={"api_based_extension_id": "x"}),
        ExternalDataVariableEntity(variable="skip_config", type="api", config={}),
    ]

    nodes, mapping = converter._convert_to_http_request_node(
        app_model=app_model,
        variables=[],
        external_data_variables=external_data_variables,
        session=unbound_session,
    )

    assert nodes == []
    assert mapping == {}


def test_convert_to_knowledge_retrieval_node_should_return_none_for_workflow_without_query_variable(
    converter: WorkflowConverter,
) -> None:
    dataset_config = DatasetEntity(
        dataset_ids=["ds-1"],
        retrieve_config=DatasetRetrieveConfigEntity(
            query_variable=None,
            retrieve_strategy=DatasetRetrieveConfigEntity.RetrieveStrategy.MULTIPLE,
        ),
    )
    model_config = _build_model_config(mode=LLMMode.CHAT)

    node = converter._convert_to_knowledge_retrieval_node(
        new_app_mode=AppMode.WORKFLOW,
        dataset_config=dataset_config,
        model_config=model_config,
    )

    assert node is None


def test_convert_to_llm_node_should_raise_when_simple_chat_template_missing(
    converter: WorkflowConverter,
) -> None:
    graph = _build_start_graph()
    model_config = _build_model_config(mode=LLMMode.CHAT)
    prompt_template = PromptTemplateEntity(prompt_type=PromptTemplateEntity.PromptType.SIMPLE)

    with pytest.raises(ValueError, match="Simple prompt template is required"):
        converter._convert_to_llm_node(
            original_app_mode=AppMode.CHAT,
            new_app_mode=AppMode.ADVANCED_CHAT,
            graph=graph,
            model_config=model_config,
            prompt_template=prompt_template,
        )


def test_convert_to_llm_node_should_raise_when_prompt_template_parser_type_is_invalid_for_chat(
    converter: WorkflowConverter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = _build_start_graph()
    model_config = _build_model_config(mode=LLMMode.CHAT)
    prompt_template = PromptTemplateEntity(
        prompt_type=PromptTemplateEntity.PromptType.SIMPLE,
        simple_prompt_template="Hello {{name}}",
    )
    monkeypatch.setattr(
        converter_module.SimplePromptTransform,
        "get_prompt_template",
        lambda self, **kwargs: {"prompt_template": "invalid"},
    )

    with pytest.raises(TypeError, match="Expected PromptTemplateParser"):
        converter._convert_to_llm_node(
            original_app_mode=AppMode.CHAT,
            new_app_mode=AppMode.ADVANCED_CHAT,
            graph=graph,
            model_config=model_config,
            prompt_template=prompt_template,
        )


def test_convert_to_llm_node_should_raise_when_simple_completion_template_missing(
    converter: WorkflowConverter,
) -> None:
    graph = _build_start_graph()
    model_config = _build_model_config(mode=LLMMode.COMPLETION)
    prompt_template = PromptTemplateEntity(prompt_type=PromptTemplateEntity.PromptType.SIMPLE)

    with pytest.raises(ValueError, match="Simple prompt template is required"):
        converter._convert_to_llm_node(
            original_app_mode=AppMode.COMPLETION,
            new_app_mode=AppMode.WORKFLOW,
            graph=graph,
            model_config=model_config,
            prompt_template=prompt_template,
        )


def test_convert_to_llm_node_should_raise_when_completion_prompt_rules_type_is_invalid(
    converter: WorkflowConverter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = _build_start_graph()
    model_config = _build_model_config(mode=LLMMode.COMPLETION)
    prompt_template = PromptTemplateEntity(
        prompt_type=PromptTemplateEntity.PromptType.SIMPLE,
        simple_prompt_template="Hello {{name}}",
    )
    monkeypatch.setattr(
        converter_module.SimplePromptTransform,
        "get_prompt_template",
        lambda self, **kwargs: {"prompt_template": PromptTemplateParser("Hello {{name}}"), "prompt_rules": "invalid"},
    )

    with pytest.raises(TypeError, match="Expected dict for prompt_rules"):
        converter._convert_to_llm_node(
            original_app_mode=AppMode.COMPLETION,
            new_app_mode=AppMode.ADVANCED_CHAT,
            graph=graph,
            model_config=model_config,
            prompt_template=prompt_template,
        )


def test_convert_to_llm_node_should_use_empty_text_for_advanced_completion_without_template(
    converter: WorkflowConverter,
) -> None:
    graph = _build_start_graph()
    model_config = _build_model_config(mode=LLMMode.COMPLETION)
    prompt_template = PromptTemplateEntity(
        prompt_type=PromptTemplateEntity.PromptType.ADVANCED,
        advanced_completion_prompt_template=None,
    )

    llm_node = converter._convert_to_llm_node(
        original_app_mode=AppMode.COMPLETION,
        new_app_mode=AppMode.WORKFLOW,
        graph=graph,
        model_config=model_config,
        prompt_template=prompt_template,
    )

    assert llm_node["data"]["prompt_template"]["text"] == ""
    assert llm_node["data"]["memory"] is None


def test_replace_template_variables_should_replace_start_and_external_references(converter: WorkflowConverter) -> None:
    template = "Hello {{name}} from {{city}} with {{weather}}"
    variables = [{"variable": "name"}, {"variable": "city"}]
    external_mapping = {"weather": "code_1"}

    result = converter._replace_template_variables(template, variables, external_mapping)

    assert result == "Hello {{#start.name#}} from {{#start.city#}} with {{#code_1.result#}}"


def test_graph_helpers_should_create_edges_append_nodes_and_choose_mode(converter: WorkflowConverter) -> None:
    nodes: list[converter_module._NodeType] = [
        {"id": "start", "position": None, "data": {"type": BuiltinNodeTypes.START}}
    ]
    edges: list[converter_module._EdgeType] = []
    graph: WorkflowGraph = {"nodes": nodes, "edges": edges}
    node: converter_module._NodeType = {"id": "llm", "position": None, "data": {"type": BuiltinNodeTypes.LLM}}

    edge = converter._create_edge("start", "llm")
    updated_graph = converter._append_node(graph, node)
    workflow_mode = converter._get_new_app_mode(_app_model(mode=AppMode.COMPLETION))
    advanced_chat_mode = converter._get_new_app_mode(_app_model(mode=AppMode.CHAT))

    assert edge == {"id": "start-llm", "source": "start", "target": "llm"}
    assert updated_graph["nodes"][-1]["id"] == "llm"
    assert updated_graph["edges"][-1]["source"] == "start"
    assert workflow_mode == AppMode.WORKFLOW
    assert advanced_chat_mode == AppMode.ADVANCED_CHAT


def test_get_api_based_extension_should_raise_when_extension_not_found(
    converter: WorkflowConverter,
    sqlite_session: Session,
) -> None:
    with pytest.raises(ValueError, match="API Based Extension not found"):
        converter._get_api_based_extension(tenant_id="tenant-1", api_based_extension_id="ext-1", session=sqlite_session)


def test_get_api_based_extension_should_return_entity_when_found(
    converter: WorkflowConverter,
    sqlite_session: Session,
) -> None:
    extension = APIBasedExtension(
        tenant_id="tenant-1",
        name="API extension",
        api_key="encrypted",
        api_endpoint="https://example.com",
    )
    extension.id = "ext-1"
    decoy = APIBasedExtension(
        tenant_id="other-tenant",
        name="Other tenant API extension",
        api_key="encrypted",
        api_endpoint="https://example.com",
    )
    decoy.id = "ext-other"
    sqlite_session.add_all([extension, decoy])
    sqlite_session.commit()

    result = converter._get_api_based_extension(
        tenant_id="tenant-1", api_based_extension_id="ext-1", session=sqlite_session
    )

    assert result is extension
