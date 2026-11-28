"""Metadata selection and validation at the workflow retrieval boundary."""

import json
from collections.abc import Mapping

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from core.app.app_config.entities import DatasetRetrieveConfigEntity
from core.app.apps.message_based_app_queue_manager import MessageBasedAppQueueManager
from core.app.entities.app_invoke_entities import InvokeFrom
from core.rag.entities.metadata_entities import Condition, MetadataFilteringCondition
from core.rag.models.document import Document
from core.workflow.nodes.knowledge_retrieval.retrieval import KnowledgeRetrievalRequest
from extensions.application_services.retrieval import build_dataset_retrieval
from models.dataset import DatasetQuery, ExternalKnowledgeApis, ExternalKnowledgeBindings
from models.enums import IndexingStatus
from services.entities.external_knowledge_entities.external_knowledge_entities import ExternalKnowledgeApiSetting
from services.knowledge.external.service import ExternalDatasetService
from services.knowledge.retrieval.adapters.resource_events import DatasetIndexToolCallbackHandler
from services.knowledge.retrieval.dataset_retrieval import DatasetRetrieval
from services.knowledge.retrieval.ports import DatasetRetriever
from tests.helpers.unit.model_factories import make_dataset, make_document


@pytest.fixture
def retrieval(sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> DatasetRetriever:
    with sqlite_session_factory.begin() as session:
        session.add(make_dataset())
        for code in ("manual", "internal"):
            doc = make_document(document_id=code, doc_metadata={"category": code})
            doc.indexing_status = IndexingStatus.COMPLETED
            session.add(doc)
    instance = build_dataset_retrieval(sqlite_session_factory)()
    monkeypatch.setattr(instance, "_check_knowledge_rate_limit", lambda _tenant_id: None)
    return instance


def request(**options: object) -> KnowledgeRetrievalRequest:
    return KnowledgeRetrievalRequest.model_validate(
        {
            "tenant_id": "tenant-1",
            "user_id": "account-1",
            "app_id": "app-1",
            "user_from": "account",
            "dataset_ids": ["dataset-1"],
            "query": "diagram",
            "retrieval_mode": "multiple",
            **options,
        }
    )


@pytest.mark.parametrize("attachment_only", [False, True])
def test_manual_workflow_filter_selects_matching_documents(
    retrieval: DatasetRetriever,
    monkeypatch: pytest.MonkeyPatch,
    attachment_only: bool,
) -> None:
    calls: list[Mapping[str, object]] = []

    def search(**kwargs: object) -> list[Document]:
        calls.append(kwargs)
        return []

    monkeypatch.setattr(retrieval, "multiple_retrieve", search)
    condition = MetadataFilteringCondition(
        conditions=[Condition(name="category", comparison_operator="is", value="manual")]
    )
    choice = request(
        metadata_filtering_mode="manual",
        metadata_filtering_conditions=condition,
        query=None if attachment_only else "diagram",
        attachment_ids=["image-1"] if attachment_only else [],
    )
    assert retrieval.knowledge_retrieval(choice) == []
    [call] = calls
    assert call["metadata_filter_document_ids"] == {"dataset-1": ["manual"]}
    assert call["metadata_condition"] == condition
    assert call["attachment_ids"] == choice.attachment_ids
    assert call["query"] == choice.query


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"metadata_filtering_mode": "automatic"}, "metadata_model_config is required"),
        (
            {"retrieval_mode": "single", "model_provider": "provider"},
            "model_provider, model_name, and query are required",
        ),
    ],
)
def test_incomplete_retrieval_settings_fail_before_model_lookup(
    retrieval: DatasetRetriever,
    options: dict[str, str],
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        retrieval.knowledge_retrieval(request(**options))


def test_external_dataset_sends_bound_request_and_ranks_published_sources(
    retrieval: DatasetRetriever,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with sqlite_session_factory.begin() as session:
        dataset = make_dataset(dataset_id="catalog", provider="external")
        dataset.retrieval_model = {"top_k": 3, "score_threshold_enabled": True, "score_threshold": 0.4}
        api = ExternalKnowledgeApis(
            tenant_id=dataset.tenant_id,
            name="Catalog",
            description="",
            settings=json.dumps({"endpoint": "https://catalog.example/", "api_key": "fixture"}),
            created_by="account-1",
            updated_by=None,
        )
        session.add_all([dataset, api])
        session.flush()
        session.add(
            ExternalKnowledgeBindings(
                tenant_id=dataset.tenant_id,
                external_knowledge_api_id=api.id,
                dataset_id=dataset.id,
                external_knowledge_id="catalog-v2",
                created_by="account-1",
            )
        )

    sent: list[ExternalKnowledgeApiSetting] = []

    def execute(setting: ExternalKnowledgeApiSetting) -> list[dict[str, object]]:
        sent.append(setting)
        return [
            {"title": "Related", "content": "Further reading", "metadata": {}, "score": 0.5},
            {"title": "Matched", "content": "Diagram", "metadata": {"document_id": "entry-3"}, "score": 0.9},
        ]

    monkeypatch.setattr(ExternalDatasetService, "execute_external_knowledge_retrieval", staticmethod(execute))
    response = retrieval.knowledge_retrieval(request(dataset_ids=["catalog"], top_k=3))
    [setting] = sent
    assert setting.url == "https://catalog.example/retrieval"
    assert setting.params == {
        "retrieval_setting": {"top_k": 3, "score_threshold": 0.4},
        "query": "diagram",
        "knowledge_id": "catalog-v2",
        "metadata_condition": None,
    }
    assert [(item.metadata.document_id, item.metadata.position, item.content) for item in response] == [
        ("entry-3", 1, "Diagram"),
        ("Related", 2, "Further reading"),
    ]


@pytest.mark.parametrize("dataset_id", ["missing", "dataset-1"])
def test_agent_tool_skips_search_when_no_dataset_or_document_matches(
    retrieval: DatasetRetriever,
    agent_queue_manager: MessageBasedAppQueueManager,
    sqlite_session_factory: sessionmaker[Session],
    dataset_id: str,
) -> None:
    assert isinstance(retrieval, DatasetRetrieval)
    condition = MetadataFilteringCondition(
        conditions=[Condition(name="category", comparison_operator="is", value="absent")]
    )
    context = retrieval.retrieve_dataset(
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="e2e4c91d-bbf0-4266-a085-7d37d3717e44",
        dataset_id=dataset_id,
        query="diagram",
        config=DatasetRetrieveConfigEntity(
            retrieve_strategy=DatasetRetrieveConfigEntity.RetrieveStrategy.SINGLE,
            metadata_filtering_mode="manual",
            metadata_filtering_conditions=condition,
        ),
        top_k=5,
        inputs={},
        invoke_from=InvokeFrom.DEBUGGER,
        return_resource=False,
        hit_callback=DatasetIndexToolCallbackHandler(agent_queue_manager),
    )
    assert context == ""
    with sqlite_session_factory() as session:
        audit = session.scalars(select(DatasetQuery)).all()
        assert [entry.dataset_id for entry in audit] == (["dataset-1"] if dataset_id == "dataset-1" else [])
