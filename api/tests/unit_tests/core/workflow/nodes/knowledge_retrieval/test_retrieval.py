import threading
from collections.abc import Callable, Generator, Sequence
from dataclasses import replace
from unittest.mock import create_autospec, patch
from uuid import uuid4

import pytest
from flask import Flask
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode, get_current_span
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from core.app.apps.exc import ModerationInvocationError
from core.rag.datasource.retrieval_service import RetrievalService
from core.rag.models.document import Document
from core.rag.rerank.rerank_type import RerankMode
from core.rag.retrieval.retrieval_methods import RetrievalMethod
from graphon.model_runtime.entities.llm_entities import LLMUsage
from graphon.nodes.llm.entities import ModelConfig
from libs.datetime_utils import Timing
from models.dataset import Dataset
from services.knowledge.admission.application import DatasetAdmissionLimits
from services.knowledge.entities.metadata import Condition
from services.knowledge.entities.retrieval import KnowledgeRetrievalRequest, RetrievalMode
from services.knowledge.retrieval.adapters import DatasetCandidateRetriever
from services.knowledge.retrieval.application import KnowledgeRetrievalApplicationService
from services.knowledge.retrieval.candidate_search import (
    CandidateReranker,
    CandidateSearch,
    DatasetDocumentFilter,
    InternalDatasetCandidateRetriever,
)
from services.knowledge.retrieval.metadata_filtering import MetadataFilterPlanner
from services.knowledge.retrieval.records import RetrievalFinalizer
from services.knowledge.retrieval.retrieval import (
    ExternalDatasetRetriever,
    RetrievalDatasetSnapshot,
)
from services.knowledge.retrieval.routing_model import RoutingModelConfig
from services.moderation_service import ModerationPhase
from tests.helpers.unit.core.datasource.hybrid_search import (
    DATASET_EMBEDDING_MODEL,
    DATASET_EMBEDDING_PROVIDER,
    KEYWORD_HIT,
    QUERY,
    SEMANTIC_HIT,
    stub_hybrid_providers,
    ui_hybrid_model,
)
from tests.helpers.unit.core.model_moderation_fixtures import make_failing_moderated_model


@pytest.fixture
def memory_span_exporter() -> InMemorySpanExporter:
    """Provide a fresh exporter per test so assertions cannot observe another test's spans."""
    return InMemorySpanExporter()


@pytest.fixture
def tracer_provider_with_memory_exporter(
    memory_span_exporter: InMemorySpanExporter,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[TracerProvider]:
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(memory_span_exporter))
    monkeypatch.setattr("extensions.otel.decorators.base.get_tracer", provider.get_tracer)
    yield provider
    provider.shutdown()


def _candidate_search() -> CandidateSearch:
    internal_retrieval = create_autospec(InternalDatasetCandidateRetriever, instance=True, spec_set=True)
    no_documents: list[Document] = []
    internal_retrieval.retrieve.return_value = no_documents
    return CandidateSearch(
        internal_retrieval=internal_retrieval,
        external_retrieval=create_autospec(ExternalDatasetRetriever, instance=True, spec_set=True),
        reranker=create_autospec(CandidateReranker, instance=True, spec_set=True),
    )


class EmptyRetrievalRepository:
    def __init__(self) -> None:
        self.available_datasets: list[RetrievalDatasetSnapshot] = []

    def list_available_datasets(self, *, tenant_id: str, dataset_ids: Sequence[str]) -> list[RetrievalDatasetSnapshot]:
        del tenant_id, dataset_ids
        return self.available_datasets

    def get_available_dataset(self, *, tenant_id: str, dataset_id: str) -> RetrievalDatasetSnapshot | None:
        del tenant_id, dataset_id
        return None

    def list_metadata_field_names(self, *, tenant_id: str, dataset_ids: Sequence[str]) -> list[str]:
        del tenant_id, dataset_ids
        return []

    def filter_document_ids(
        self,
        *,
        tenant_id: str,
        dataset_ids: Sequence[str],
        logical_operator: str,
        conditions: Sequence[Condition] | None,
    ) -> dict[str, list[str]]:
        del tenant_id, dataset_ids, logical_operator, conditions
        return {}

    def expand_document_ids_filter(
        self, *, tenant_id: str, dataset_id: str, document_ids: Sequence[str]
    ) -> tuple[str, ...]:
        del tenant_id, dataset_id
        return tuple(document_ids)

    def record_app_query(
        self,
        *,
        tenant_id: str,
        dataset_ids: Sequence[str],
        query: str | None,
        attachment_ids: Sequence[str] | None,
        app_id: str,
        user_from: str,
        user_id: str,
    ) -> None:
        del tenant_id, dataset_ids, query, attachment_ids, app_id, user_from, user_id

    def increment_segment_hit_counts(self, segment_ids: Sequence[str]) -> None:
        del segment_ids


def _retrieval_application() -> tuple[KnowledgeRetrievalApplicationService, EmptyRetrievalRepository]:
    repository = EmptyRetrievalRepository()
    retrieval = KnowledgeRetrievalApplicationService(
        repository=repository,
        candidate_search=_candidate_search(),
        metadata_filters=create_autospec(MetadataFilterPlanner, instance=True, spec_set=True),
        finalizer=create_autospec(RetrievalFinalizer, instance=True, spec_set=True),
        limits=create_autospec(DatasetAdmissionLimits, instance=True, spec_set=True),
    )
    return retrieval, repository


@pytest.fixture(autouse=True)
def _otel_enabled(config_overrides: Callable[..., None]) -> None:
    config_overrides(ENABLE_OTEL=True)


@pytest.fixture
def retrieval_dataset() -> RetrievalDatasetSnapshot:
    return RetrievalDatasetSnapshot(
        id=str(uuid4()),
        tenant_id=str(uuid4()),
        name="Tracing test dataset",
        description=None,
        provider="dify",
        retrieval_model=None,
        indexing_technique="high_quality",
        embedding_model_provider="openai",
        embedding_model="text-embedding-3-small",
    )


def _request(dataset: RetrievalDatasetSnapshot) -> KnowledgeRetrievalRequest:
    return KnowledgeRetrievalRequest(
        tenant_id=dataset.tenant_id,
        user_id=str(uuid4()),
        app_id=str(uuid4()),
        user_from="account",
        dataset_ids=[dataset.id],
        retrieval_mode=RetrievalMode.MULTIPLE,
        query="test query",
        reranking_enable=False,
    )


@pytest.fixture
def dataset_candidate_search() -> CandidateSearch:
    return CandidateSearch(
        internal_retrieval=DatasetCandidateRetriever(),
        external_retrieval=create_autospec(ExternalDatasetRetriever, instance=True, spec_set=True),
        reranker=create_autospec(CandidateReranker, instance=True, spec_set=True),
    )


@pytest.mark.parametrize(
    ("method", "mode", "reranking_enabled", "expected_mode"),
    [
        pytest.param(
            RetrievalMethod.HYBRID_SEARCH,
            RerankMode.WEIGHTED_SCORE,
            False,
            RerankMode.WEIGHTED_SCORE,
            id="saved-hybrid-weights",
        ),
        pytest.param(
            RetrievalMethod.HYBRID_SEARCH,
            RerankMode.WEIGHTED_SCORE,
            True,
            RerankMode.WEIGHTED_SCORE,
            id="enabled-weighted-score",
        ),
        pytest.param(
            RetrievalMethod.HYBRID_SEARCH,
            RerankMode.RERANKING_MODEL,
            False,
            RerankMode.RERANKING_MODEL,
            id="disabled-rerank-model",
        ),
        pytest.param(
            RetrievalMethod.SEMANTIC_SEARCH,
            RerankMode.WEIGHTED_SCORE,
            False,
            RerankMode.RERANKING_MODEL,
            id="semantic-with-leftover-weights",
        ),
        pytest.param(
            RetrievalMethod.FULL_TEXT_SEARCH,
            RerankMode.WEIGHTED_SCORE,
            False,
            RerankMode.RERANKING_MODEL,
            id="full-text-with-leftover-weights",
        ),
    ],
)
def test_candidate_search_dispatches_saved_reranking_settings(
    app: Flask,
    retrieval_dataset: RetrievalDatasetSnapshot,
    dataset_candidate_search: CandidateSearch,
    monkeypatch: pytest.MonkeyPatch,
    method: RetrievalMethod,
    mode: RerankMode,
    reranking_enabled: bool,
    expected_mode: RerankMode,
) -> None:
    weights = {
        "vector_setting": {
            "vector_weight": 0.3,
            "embedding_provider_name": "" if reranking_enabled else "saved/embedding/provider",
            "embedding_model_name": "" if reranking_enabled else "saved-embedding-model",
        },
        "keyword_setting": {"keyword_weight": 0.7},
    }
    dataset = replace(
        retrieval_dataset,
        embedding_model_provider=DATASET_EMBEDDING_PROVIDER,
        embedding_model=DATASET_EMBEDDING_MODEL,
        retrieval_model={
            "search_method": method,
            "top_k": 4,
            "score_threshold_enabled": False,
            "reranking_enable": reranking_enabled,
            "reranking_mode": mode,
            "reranking_model": {
                "reranking_provider_name": "test-provider",
                "reranking_model_name": "test-reranker",
            },
            "weights": weights,
        },
    )
    retrieval = create_autospec(RetrievalService.retrieve, spec_set=True, return_value=[])
    monkeypatch.setattr(RetrievalService, "retrieve", retrieval)

    request = _request(dataset).model_copy(update={"top_k": 4, "query": "vacation policy"})
    with app.app_context():
        dataset_candidate_search.search_multiple(
            request=request, datasets=[dataset], document_filters={}, metadata_condition=None
        )

    retrieval.assert_called_once()
    options = retrieval.call_args.kwargs
    assert options["retrieval_method"] == method
    assert options["reranking_model"] == (
        {"reranking_provider_name": "", "reranking_model_name": ""} if reranking_enabled else None
    )
    assert (options["reranking_mode"], options["weights"]) == (
        expected_mode,
        weights if expected_mode == RerankMode.WEIGHTED_SCORE else None,
    )


@pytest.mark.parametrize(
    ("method", "enabled"),
    [
        pytest.param(RetrievalMethod.HYBRID_SEARCH, False, id="disabled-model-no-weights"),
        pytest.param(RetrievalMethod.HYBRID_SEARCH, True, id="enabled-model-no-weights"),
        pytest.param(RetrievalMethod.SEMANTIC_SEARCH, False, id="plain-semantic"),
        pytest.param(RetrievalMethod.FULL_TEXT_SEARCH, False, id="plain-full-text"),
    ],
)
def test_candidate_search_without_weights(
    retrieval_dataset: RetrievalDatasetSnapshot,
    dataset_candidate_search: CandidateSearch,
    monkeypatch: pytest.MonkeyPatch,
    method: RetrievalMethod,
    enabled: bool,
) -> None:
    """Given a stored model without weights, dispatch only the enabled reranker."""
    dataset = replace(
        retrieval_dataset,
        retrieval_model={
            "search_method": method,
            "reranking_enable": enabled,
            "reranking_mode": RerankMode.RERANKING_MODEL,
            "reranking_model": _RERANKING_MODEL,
        },
    )
    retrieval = create_autospec(RetrievalService.retrieve, spec_set=True, return_value=[])
    monkeypatch.setattr(RetrievalService, "retrieve", retrieval)
    request = _request(dataset).model_copy(update={"retrieval_mode": RetrievalMode.DIRECT, "top_k": 4})

    dataset_candidate_search.search_direct(
        request=request, dataset=dataset, document_filter=None, metadata_condition=None
    )

    retrieval.assert_called_once()
    options = retrieval.call_args.kwargs
    assert options["retrieval_method"] == method
    assert options["reranking_mode"] == RerankMode.RERANKING_MODEL
    assert options["reranking_model"] == (_RERANKING_MODEL if enabled else None)
    assert options["weights"] is None


@pytest.mark.parametrize("mode", list(RetrievalMode))
def test_candidate_search_uses_dataset_embedding_for_unscored_hybrid_hit(
    retrieval_dataset: RetrievalDatasetSnapshot,
    dataset_candidate_search: CandidateSearch,
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    mode: RetrievalMode,
) -> None:
    dataset = replace(
        retrieval_dataset,
        embedding_model_provider=DATASET_EMBEDDING_PROVIDER,
        embedding_model=DATASET_EMBEDDING_MODEL,
        retrieval_model=ui_hybrid_model(),
    )
    with sqlite_session_factory.begin() as session:
        session.add(
            Dataset(
                id=dataset.id,
                tenant_id=dataset.tenant_id,
                name=dataset.name,
                created_by="actor",
                indexing_technique=dataset.indexing_technique,
                embedding_model_provider=dataset.embedding_model_provider,
                embedding_model=dataset.embedding_model,
                retrieval_model=dataset.retrieval_model,
            )
        )
    assert_embedding_lookup = stub_hybrid_providers(monkeypatch, sqlite_engine, "document")
    request = _request(dataset).model_copy(update={"retrieval_mode": mode, "top_k": 4, "query": QUERY})

    if mode == RetrievalMode.DIRECT:
        result = dataset_candidate_search.search_direct(
            request=request, dataset=dataset, document_filter=None, metadata_condition=None
        )
    elif mode == RetrievalMode.SINGLE:
        result = dataset_candidate_search.search_selected(
            request=request,
            dataset=dataset,
            document_filter=None,
            metadata_condition=None,
            routing_usage=LLMUsage.empty_usage(),
        )
    else:
        result = dataset_candidate_search.search_multiple(
            request=request, datasets=[dataset], document_filters={}, metadata_condition=None
        )

    assert_embedding_lookup(dataset.tenant_id)
    assert [candidate.page_content for candidate in result.candidates] == [KEYWORD_HIT, SEMANTIC_HIT]


@pytest.mark.parametrize(
    "weights",
    [
        pytest.param({}, id="empty"),
        pytest.param({"weight_type": None, "vector_setting": None, "keyword_setting": None}, id="null-settings"),
    ],
)
def test_candidate_search_ignores_incomplete_hybrid_weights(
    retrieval_dataset: RetrievalDatasetSnapshot,
    dataset_candidate_search: CandidateSearch,
    monkeypatch: pytest.MonkeyPatch,
    weights: dict[str, object],
) -> None:
    dataset = replace(retrieval_dataset, retrieval_model={**ui_hybrid_model(), "weights": weights})
    retrieval = create_autospec(RetrievalService.retrieve, spec_set=True, return_value=[])
    monkeypatch.setattr(RetrievalService, "retrieve", retrieval)
    request = _request(dataset).model_copy(update={"retrieval_mode": RetrievalMode.DIRECT, "top_k": 4, "query": QUERY})

    dataset_candidate_search.search_direct(
        request=request, dataset=dataset, document_filter=None, metadata_condition=None
    )

    retrieval.assert_called_once()
    options = retrieval.call_args.kwargs
    assert options["reranking_mode"] == RerankMode.RERANKING_MODEL
    assert options["weights"] is None


def test_knowledge_retrieval_creates_a_child_otel_span(
    memory_span_exporter: InMemorySpanExporter,
    tracer_provider_with_memory_exporter: TracerProvider,
) -> None:
    """The retrieval entry point must be visible beneath its workflow node span."""
    request = KnowledgeRetrievalRequest(
        tenant_id=str(uuid4()),
        user_id=str(uuid4()),
        app_id=str(uuid4()),
        user_from="account",
        dataset_ids=[str(uuid4())],
        retrieval_mode=RetrievalMode.MULTIPLE,
        query="test query",
    )
    retrieval, repository = _retrieval_application()
    no_datasets: list[RetrievalDatasetSnapshot] = []
    repository.available_datasets = no_datasets

    with tracer_provider_with_memory_exporter.get_tracer(__name__).start_as_current_span(
        "knowledge-retrieval-node"
    ) as node_span:
        assert retrieval.retrieve(request, request_metadata=None).sources == []

    retrieval_span = next(
        span
        for span in memory_span_exporter.get_finished_spans()
        if span.name == "services.knowledge.retrieval.application.KnowledgeRetrievalApplicationService.retrieve"
    )
    node_span_context = node_span.get_span_context()
    assert retrieval_span.context is not None
    assert retrieval_span.context.trace_id == node_span_context.trace_id
    assert retrieval_span.parent is not None
    assert retrieval_span.parent.span_id == node_span_context.span_id


def test_multiple_retrieve_preserves_otel_context_in_dataset_thread(
    app: Flask,
    tracer_provider_with_memory_exporter: TracerProvider,
    retrieval_dataset: RetrievalDatasetSnapshot,
) -> None:
    """Per-query retrieval spans must remain in the workflow node trace."""
    retrieval = _candidate_search()
    observed_trace_ids: list[int] = []

    def record_active_trace(**_kwargs: object) -> None:
        observed_trace_ids.append(get_current_span().get_span_context().trace_id)

    with (
        app.app_context(),
        patch.object(retrieval, "_search_across_datasets", side_effect=record_active_trace),
        tracer_provider_with_memory_exporter.get_tracer(__name__).start_as_current_span(
            "knowledge-retrieval-node"
        ) as node_span,
    ):
        result = retrieval.search_multiple(
            request=_request(retrieval_dataset),
            datasets=[retrieval_dataset],
            document_filters={retrieval_dataset.id: DatasetDocumentFilter(None, None)},
            metadata_condition=None,
        )

    assert observed_trace_ids == [node_span.get_span_context().trace_id]
    assert isinstance(result.timer, Timing)
    assert result.timer.ended_at >= result.timer.started_at


def test_retriever_thread_exception_sets_error_span_and_is_collected(
    app: Flask,
    memory_span_exporter: InMemorySpanExporter,
    tracer_provider_with_memory_exporter: TracerProvider,
) -> None:
    retrieval = _candidate_search()
    dataset = RetrievalDatasetSnapshot(
        id=str(uuid4()),
        tenant_id=str(uuid4()),
        name="Economy dataset",
        description=None,
        provider="dify",
        retrieval_model=None,
        indexing_technique="economy",
        embedding_model_provider=None,
        embedding_model=None,
    )
    cancel_event = threading.Event()
    thread_exceptions: list[Exception] = []
    expected_error = RuntimeError("retrieval failed")

    with patch.object(retrieval, "calculate_keyword_score", side_effect=expected_error):
        retrieval._search_across_datasets_safely(
            flask_app=app,
            datasets=[dataset],
            document_filters={dataset.id: DatasetDocumentFilter(None, None)},
            metadata_condition=None,
            all_documents=[],
            request=_request(dataset),
            weights=None,
            query="test query",
            attachment_id=None,
            cancel_event=cancel_event,
            exceptions=thread_exceptions,
        )

    retrieval_span = next(
        span
        for span in memory_span_exporter.get_finished_spans()
        if span.name.endswith("CandidateSearch._search_across_datasets")
    )
    assert retrieval_span.status.status_code == StatusCode.ERROR
    assert cancel_event.is_set()
    assert thread_exceptions == [expected_error]


def test_retriever_thread_exception_emits_skip_event_when_requested(
    app: Flask,
    memory_span_exporter: InMemorySpanExporter,
    tracer_provider_with_memory_exporter: TracerProvider,
    retrieval_dataset: RetrievalDatasetSnapshot,
) -> None:
    retrieval = _candidate_search()
    expected_error = RuntimeError("retrieval failed")
    documents: list[Document] = []

    with (
        patch.object(retrieval, "_retrieve_dataset", side_effect=expected_error),
        tracer_provider_with_memory_exporter.get_tracer(__name__).start_as_current_span("dataset-retrieval-parent"),
    ):
        retrieval._retrieve_dataset_safely(
            flask_app=app,
            dataset=retrieval_dataset,
            query="test query",
            top_k=4,
            document_filter=None,
            metadata_condition=None,
            attachment_ids=None,
            all_documents=documents,
        )

    parent_span = next(
        span for span in memory_span_exporter.get_finished_spans() if span.name == "dataset-retrieval-parent"
    )
    assert isinstance(parent_span, ReadableSpan)
    skip_event = next(event for event in parent_span.events if event.name == "dataset_retrieval.skipped")
    assert skip_event.attributes is not None
    assert skip_event.attributes["dataset_id"] == retrieval_dataset.id
    assert skip_event.attributes["error.message"] == "retrieval failed"
    assert documents == []


_RERANKING_MODEL = {"reranking_provider_name": "langgenius/tongyi/tongyi", "reranking_model_name": "qwen3-vl-rerank"}


@pytest.mark.parametrize(
    ("stored_mode", "expected_mode", "expected_model"),
    [
        pytest.param(None, "reranking_model", _RERANKING_MODEL, id="null-mode"),
        pytest.param(..., "reranking_model", _RERANKING_MODEL, id="missing-mode"),
        pytest.param("reranking_model", "reranking_model", _RERANKING_MODEL, id="reranking-model"),
        pytest.param("unknown_mode", "unknown_mode", None, id="unknown-mode"),
    ],
)
def test_dataset_retrieval_treats_null_reranking_mode_as_reranking_model(
    stored_mode: object,
    expected_mode: str,
    expected_model: dict[str, str] | None,
) -> None:
    """A stored ``reranking_mode: null`` with reranking on must rerank with the model, not fail validation."""
    retrieval_model: dict[str, object] = {
        "search_method": "semantic_search",
        "reranking_enable": True,
        "reranking_model": _RERANKING_MODEL,
        "top_k": 3,
        "score_threshold_enabled": False,
    }
    if stored_mode is not ...:
        retrieval_model["reranking_mode"] = stored_mode
    dataset = RetrievalDatasetSnapshot(
        id=str(uuid4()),
        tenant_id=str(uuid4()),
        name="Refund policy",
        description=None,
        provider="dify",
        retrieval_model=retrieval_model,
        indexing_technique="high_quality",
        embedding_model_provider="openai",
        embedding_model="text-embedding-3-small",
    )
    internal_retrieval = create_autospec(InternalDatasetCandidateRetriever, instance=True, spec_set=True)
    no_documents: list[Document] = []
    internal_retrieval.retrieve.return_value = no_documents
    search = CandidateSearch(
        internal_retrieval=internal_retrieval,
        external_retrieval=create_autospec(ExternalDatasetRetriever, instance=True, spec_set=True),
        reranker=create_autospec(CandidateReranker, instance=True, spec_set=True),
    )

    search._retrieve_dataset(
        dataset=dataset,
        query="refund policy version",
        top_k=4,
        document_filter=None,
        metadata_condition=None,
        attachment_ids=None,
    )

    call = internal_retrieval.retrieve.call_args.kwargs
    assert call["reranking_mode"] == expected_mode
    expected_reranking_model = expected_model or {"reranking_provider_name": "", "reranking_model_name": ""}
    assert call["reranking_model"] == expected_reranking_model
    assert call["top_k"] == 3


@pytest.mark.parametrize("phase", ["input", "output"])
@pytest.mark.parametrize("unavailable", [False, True])
def test_automatic_filters_propagate_model_moderation(
    monkeypatch: pytest.MonkeyPatch, phase: ModerationPhase, unavailable: bool
) -> None:
    model, provider = make_failing_moderated_model(phase=phase, unavailable=unavailable)
    planner = MetadataFilterPlanner(repository=EmptyRetrievalRepository())
    config = RoutingModelConfig(mode="chat", parameters={}, stop=[])
    monkeypatch.setattr(planner, "_fetch_model_config", lambda *_args, **_kwargs: (model, config))
    with pytest.raises(ModerationInvocationError) as rejected:
        planner._automatic_filters(
            dataset_ids=["dataset-1"],
            query="content",
            tenant_id="test-tenant-id",
            user_id="user-1",
            model=ModelConfig(provider="test-provider", name="test-model", mode="chat"),
        )
    assert rejected.value.error_code == ("moderation_unavailable" if unavailable else "moderation_rejected")
    assert provider.invocations == (0 if phase == "input" else 1)
    assert len(model.reservations) == (0 if phase == "input" else 1)
    if model.reservations:
        assert model.reservations[0].commits
