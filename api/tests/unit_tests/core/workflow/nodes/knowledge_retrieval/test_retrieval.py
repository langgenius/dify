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

from core.app.apps.exc import ModerationInvocationError
from core.rag.models.document import Document
from core.rag.retrieval.retrieval_methods import RetrievalMethod
from graphon.nodes.llm.entities import ModelConfig
from libs.datetime_utils import Timing
from services.knowledge.admission.application import DatasetAdmissionLimits
from services.knowledge.entities.metadata import Condition
from services.knowledge.entities.retrieval import KnowledgeRetrievalRequest, RetrievalMode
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
    ExternalRetrievalCandidate,
    RetrievalDatasetSnapshot,
)
from services.knowledge.retrieval.routing_model import RoutingModelConfig
from services.moderation_service import ModerationPhase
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
            outcomes=[],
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
            outcomes=[],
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


@pytest.mark.parametrize("reranking_mode", [None, "reranking_model"])
def test_economy_workflow_retrieval_accepts_legacy_null_reranker(
    app: Flask, retrieval_dataset: RetrievalDatasetSnapshot, reranking_mode: str | None
) -> None:
    settings: dict[str, object] = {
        "search_method": "keyword_search",
        "reranking_enable": True,
        "reranking_mode": reranking_mode,
        "reranking_model": None,
        "top_k": 3,
        "score_threshold_enabled": False,
    }
    dataset = replace(
        retrieval_dataset,
        indexing_technique="economy",
        retrieval_model=settings,
        embedding_model_provider=None,
        embedding_model=None,
    )
    document = Document(page_content="test query", metadata={"doc_id": "matching-chunk"}, provider="dify")
    internal = create_autospec(InternalDatasetCandidateRetriever, instance=True, spec_set=True)
    internal.retrieve.return_value = [document]
    search = CandidateSearch(
        internal_retrieval=internal,
        external_retrieval=create_autospec(ExternalDatasetRetriever, instance=True, spec_set=True),
        reranker=create_autospec(CandidateReranker, instance=True, spec_set=True),
    )
    with app.app_context():
        result = search.search_multiple(
            request=_request(dataset).model_copy(update={"top_k": 4}),
            datasets=[dataset],
            document_filters={},
            metadata_condition=None,
        )
    assert [candidate.metadata["doc_id"] for candidate in result.candidates] == ["matching-chunk"]
    internal.retrieve.assert_called_once_with(
        retrieval_method=RetrievalMethod.KEYWORD_SEARCH,
        dataset_id=dataset.id,
        query="test query",
        top_k=4,
        document_ids_filter=None,
        allowed_document_ids_filter=None,
    )
    assert settings["reranking_enable"] is True
    assert settings["reranking_model"] is None


@pytest.mark.parametrize("failures", [0, 1, 2])
@pytest.mark.parametrize("fail_on_total_failure", [False, True])
def test_multiple_retrieval_distinguishes_all_failures_from_empty_hits(
    app: Flask, retrieval_dataset: RetrievalDatasetSnapshot, failures: int, fail_on_total_failure: bool
) -> None:
    first = retrieval_dataset
    second = replace(first, id=str(uuid4()))
    datasets = [first, second]
    failed_ids = {dataset.id for dataset in datasets[:failures]}
    internal = create_autospec(InternalDatasetCandidateRetriever, instance=True, spec_set=True)

    def retrieve(*, dataset_id: str, **_kwargs: object) -> list[Document]:
        if dataset_id in failed_ids:
            raise RuntimeError("provider unavailable")
        return []

    internal.retrieve.side_effect = retrieve
    search = CandidateSearch(
        internal_retrieval=internal,
        external_retrieval=create_autospec(ExternalDatasetRetriever, instance=True, spec_set=True),
        reranker=create_autospec(CandidateReranker, instance=True, spec_set=True),
    )
    request = _request(first).model_copy(
        update={"dataset_ids": [first.id, second.id], "top_k": 4, "fail_on_total_failure": fail_on_total_failure}
    )
    with app.app_context():
        if failures == len(datasets) and fail_on_total_failure:
            with pytest.raises(RuntimeError, match="Retrieval failed for all selected knowledge bases"):
                search.search_multiple(
                    request=request,
                    datasets=datasets,
                    document_filters={},
                    metadata_condition=None,
                )
        else:
            result = search.search_multiple(
                request=request,
                datasets=datasets,
                document_filters={},
                metadata_condition=None,
            )
            assert result.candidates == ()
    assert internal.retrieve.call_count == len(datasets)


@pytest.mark.parametrize("strict", [False, True])
@pytest.mark.parametrize("external_fails", [False, True])
def test_external_attachment_noop_does_not_mask_failed_text_retrieval(
    app: Flask, retrieval_dataset: RetrievalDatasetSnapshot, strict: bool, external_fails: bool
) -> None:
    dataset = replace(retrieval_dataset, provider="external")
    external = create_autospec(ExternalDatasetRetriever, instance=True, spec_set=True)
    no_hits: list[ExternalRetrievalCandidate] = []
    external.retrieve.return_value = no_hits
    if external_fails:
        external.retrieve.side_effect = RuntimeError("external provider unavailable")
    internal = create_autospec(InternalDatasetCandidateRetriever, instance=True, spec_set=True)
    search = CandidateSearch(
        internal_retrieval=internal,
        external_retrieval=external,
        reranker=create_autospec(CandidateReranker, instance=True, spec_set=True),
    )
    request = _request(dataset).model_copy(
        update={"attachment_ids": ["image"], "top_k": 4, "fail_on_total_failure": strict}
    )
    with app.app_context():
        if strict and external_fails:
            with pytest.raises(RuntimeError, match="Retrieval failed for all selected knowledge bases"):
                search.search_multiple(
                    request=request, datasets=[dataset], document_filters={}, metadata_condition=None
                )
        else:
            result = search.search_multiple(
                request=request, datasets=[dataset], document_filters={}, metadata_condition=None
            )
            assert result.candidates == ()
        attachment_only = search.search_multiple(
            request=request.model_copy(update={"query": None}),
            datasets=[dataset],
            document_filters={},
            metadata_condition=None,
        )
        assert attachment_only.candidates == ()
    external.retrieve.assert_called_once()
    internal.retrieve.assert_not_called()


@pytest.mark.parametrize("image_matches", [False, True])
def test_external_text_failure_preserves_successful_internal_image_lookup(
    app: Flask, retrieval_dataset: RetrievalDatasetSnapshot, image_matches: bool
) -> None:
    external_dataset = replace(retrieval_dataset, id=str(uuid4()), provider="external")
    external = create_autospec(ExternalDatasetRetriever, instance=True, spec_set=True)
    external.retrieve.side_effect = RuntimeError("external provider unavailable")
    internal = create_autospec(InternalDatasetCandidateRetriever, instance=True, spec_set=True)

    def retrieve(*, attachment_ids: list[str] | None = None, **_kwargs: object) -> list[Document]:
        if not attachment_ids:
            raise RuntimeError("internal text provider unavailable")
        if image_matches:
            return [Document(page_content="image match", metadata={"doc_id": "image-doc", "score": 0.9})]
        return []

    internal.retrieve.side_effect = retrieve
    search = CandidateSearch(
        internal_retrieval=internal,
        external_retrieval=external,
        reranker=create_autospec(CandidateReranker, instance=True, spec_set=True),
    )
    request = _request(retrieval_dataset).model_copy(
        update={
            "dataset_ids": [external_dataset.id, retrieval_dataset.id],
            "attachment_ids": ["image"],
            "top_k": 4,
            "fail_on_total_failure": True,
        }
    )
    with app.app_context():
        result = search.search_multiple(
            request=request,
            datasets=[external_dataset, retrieval_dataset],
            document_filters={},
            metadata_condition=None,
        )
    assert [candidate.page_content for candidate in result.candidates] == (["image match"] if image_matches else [])
    assert internal.retrieve.call_count == 2
    external.retrieve.assert_called_once()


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
