from collections.abc import Mapping, Sequence

from pydantic import JsonValue

from domain.model_usage.dataset_model_reference import DatasetModelType
from machinery.context import RequestContext
from services.dataset_model_usage_query_service import (
    DatasetModelUsage,
    DatasetModelUsageFilters,
    DatasetModelUsageQueryService,
    DatasetModelUsageSummary,
)
from services.knowledge.entities.datasets import DatasetModelConfigurationRecord

CONTEXT = RequestContext(
    request_id="request-1",
    trace_id=None,
    account_id="account-1",
    active_workspace_id="workspace-1",
)


def _record(
    *,
    dataset_id: str,
    name: str | None = None,
    provider: str = "vendor",
    indexing_technique: str | None = "high_quality",
    embedding_model_provider: str | None = "langgenius/openai/openai",
    embedding_model: str | None = "text-embedding-3-small",
    retrieval_model: Mapping[str, JsonValue] | None = None,
    summary_index_setting: Mapping[str, JsonValue] | None = None,
    icon_info: Mapping[str, JsonValue] | None = None,
) -> DatasetModelConfigurationRecord:
    return DatasetModelConfigurationRecord(
        id=dataset_id,
        name=name or dataset_id,
        provider=provider,
        indexing_technique=indexing_technique,
        embedding_model=embedding_model,
        embedding_model_provider=embedding_model_provider,
        retrieval_model=retrieval_model or {},
        summary_index_setting=summary_index_setting or {},
        icon_info=icon_info or {},
    )


def _reranking_retrieval(
    *,
    provider: str = "langgenius/cohere/cohere",
    model: str = "rerank-english-v3.0",
) -> dict[str, JsonValue]:
    return {
        "reranking_enable": True,
        "reranking_mode": "reranking_model",
        "reranking_model": {
            "reranking_provider_name": provider,
            "reranking_model_name": model,
        },
    }


def _summary_index_setting(
    *,
    provider: str = "langgenius/openai/openai",
    model: str = "gpt-4o-mini",
) -> dict[str, JsonValue]:
    return {
        "enable": True,
        "model_provider_name": provider,
        "model_name": model,
    }


class _FakeSources:
    def __init__(self, records: Sequence[DatasetModelConfigurationRecord]) -> None:
        self._records = tuple(records)
        self.requested_workspaces: list[str] = []

    def list_model_usage_sources(self, context: RequestContext) -> Sequence[DatasetModelConfigurationRecord]:
        self.requested_workspaces.append(context.active_workspace_id)
        return self._records


def _service(
    records: Sequence[DatasetModelConfigurationRecord],
) -> tuple[DatasetModelUsageQueryService, _FakeSources]:
    sources = _FakeSources(records)
    return DatasetModelUsageQueryService(sources=sources), sources


def _summaries(
    service: DatasetModelUsageQueryService,
    filters: DatasetModelUsageFilters | None = None,
) -> tuple[DatasetModelUsageSummary, ...]:
    return service.list_models(CONTEXT, filters or DatasetModelUsageFilters())


def _references(
    service: DatasetModelUsageQueryService,
    filters: DatasetModelUsageFilters | None = None,
    *,
    page: int = 1,
    limit: int = 20,
) -> tuple[DatasetModelUsage, ...]:
    return service.list_references(CONTEXT, filters or DatasetModelUsageFilters(), page=page, limit=limit).items


def test_summary_counts_the_knowledge_bases_that_select_each_model() -> None:
    service, sources = _service(
        [
            _record(dataset_id="dataset-1"),
            _record(dataset_id="dataset-2", retrieval_model=_reranking_retrieval()),
        ]
    )

    assert _summaries(service) == (
        DatasetModelUsageSummary(
            provider="langgenius/openai/openai",
            model="text-embedding-3-small",
            model_type=DatasetModelType.TEXT_EMBEDDING,
            dataset_count=2,
        ),
        DatasetModelUsageSummary(
            provider="langgenius/cohere/cohere",
            model="rerank-english-v3.0",
            model_type=DatasetModelType.RERANK,
            dataset_count=1,
        ),
    )
    assert sources.requested_workspaces == ["workspace-1"]


def test_the_same_model_counts_once_per_model_type() -> None:
    service, _ = _service(
        [
            _record(
                dataset_id="dataset-1",
                embedding_model_provider="langgenius/openai/openai",
                embedding_model="shared-model",
                retrieval_model=_reranking_retrieval(
                    provider="langgenius/openai/openai",
                    model="shared-model",
                ),
            )
        ]
    )

    summaries = _summaries(service)

    assert [(summary.model_type, summary.dataset_count) for summary in summaries] == [
        (DatasetModelType.RERANK, 1),
        (DatasetModelType.TEXT_EMBEDDING, 1),
    ]
    assert len(_references(service)) == 2


def test_summary_index_model_is_counted() -> None:
    service, _ = _service(
        [
            _record(
                dataset_id="dataset-1",
                summary_index_setting=_summary_index_setting(),
            ),
            _record(
                dataset_id="dataset-2",
                summary_index_setting=_summary_index_setting(model="gpt-4o"),
            ),
        ]
    )

    assert _summaries(service, DatasetModelUsageFilters(model_type=DatasetModelType.LLM)) == (
        DatasetModelUsageSummary(
            provider="langgenius/openai/openai",
            model="gpt-4o",
            model_type=DatasetModelType.LLM,
            dataset_count=1,
        ),
        DatasetModelUsageSummary(
            provider="langgenius/openai/openai",
            model="gpt-4o-mini",
            model_type=DatasetModelType.LLM,
            dataset_count=1,
        ),
    )
    assert [reference.model_type for reference in _references(service)] == [
        DatasetModelType.LLM,
        DatasetModelType.TEXT_EMBEDDING,
        DatasetModelType.LLM,
        DatasetModelType.TEXT_EMBEDDING,
    ]


def test_summary_index_model_is_not_counted_for_keyword_indexing() -> None:
    service, _ = _service(
        [
            _record(
                dataset_id="dataset-1",
                indexing_technique="economy",
                embedding_model_provider=None,
                embedding_model=None,
                summary_index_setting=_summary_index_setting(),
            ),
        ]
    )

    assert _summaries(service) == ()
    assert _references(service) == ()


def test_disabled_summary_index_is_not_counted() -> None:
    service, _ = _service(
        [
            _record(
                dataset_id="dataset-1",
                embedding_model_provider=None,
                embedding_model=None,
                summary_index_setting={**_summary_index_setting(), "enable": False},
            ),
        ]
    )

    assert _summaries(service) == ()
    assert _references(service) == ()


def test_external_dataset_contributes_no_usage() -> None:
    service, _ = _service(
        [
            _record(dataset_id="dataset-1", provider="external"),
        ]
    )

    assert _summaries(service) == ()
    assert _references(service) == ()


def test_model_filter_matches_a_case_insensitive_substring() -> None:
    service, _ = _service(
        [
            _record(dataset_id="dataset-1"),
            _record(dataset_id="dataset-2", embedding_model="bge-m3"),
        ]
    )

    summaries = _summaries(service, DatasetModelUsageFilters(model="M3"))

    assert [summary.model for summary in summaries] == ["bge-m3"]


def test_provider_filter_is_canonicalized() -> None:
    service, _ = _service([_record(dataset_id="dataset-1", embedding_model_provider="openai")])

    for provider in ("openai", "langgenius/openai/openai"):
        assert [summary.provider for summary in _summaries(service, DatasetModelUsageFilters(provider=provider))] == [
            "langgenius/openai/openai"
        ]


def test_model_type_filter_limits_rows_to_one_runtime() -> None:
    service, _ = _service(
        [
            _record(dataset_id="dataset-1", retrieval_model=_reranking_retrieval()),
        ]
    )

    references = _references(service, DatasetModelUsageFilters(model_type=DatasetModelType.RERANK))

    assert [(reference.model_type, reference.model) for reference in references] == [
        (DatasetModelType.RERANK, "rerank-english-v3.0"),
    ]


def test_references_are_ordered_and_paginated() -> None:
    service, _ = _service(
        [
            _record(dataset_id="dataset-b", name="Beta"),
            _record(dataset_id="dataset-a", name="Alpha"),
            _record(dataset_id="dataset-c", name="Gamma"),
        ]
    )

    assert [reference.dataset_name for reference in _references(service)] == ["Alpha", "Beta", "Gamma"]

    first_page = service.list_references(CONTEXT, DatasetModelUsageFilters(), page=1, limit=2)
    second_page = service.list_references(CONTEXT, DatasetModelUsageFilters(), page=2, limit=2)

    assert (first_page.total, first_page.has_more) == (3, True)
    assert [reference.dataset_name for reference in first_page.items] == ["Alpha", "Beta"]
    assert (second_page.total, second_page.has_more) == (3, False)
    assert [reference.dataset_name for reference in second_page.items] == ["Gamma"]


def test_icon_fields_are_reported_from_the_stored_payload() -> None:
    service, _ = _service(
        [
            _record(
                dataset_id="dataset-1",
                icon_info={
                    "icon_type": "emoji",
                    "icon": "📚",
                    "icon_background": "#FFEAD5",
                    "icon_url": "https://example.test/icon.png",
                },
            )
        ]
    )

    (reference,) = _references(service)

    assert (reference.icon_type, reference.icon, reference.icon_background, reference.icon_url) == (
        "emoji",
        "📚",
        "#FFEAD5",
        "https://example.test/icon.png",
    )


def test_missing_icon_payload_reports_no_icon_fields() -> None:
    service, _ = _service([_record(dataset_id="dataset-1")])

    (reference,) = _references(service)

    assert (reference.icon_type, reference.icon, reference.icon_background, reference.icon_url) == (
        None,
        None,
        None,
        None,
    )


def test_empty_workspace_reports_no_usage() -> None:
    service, _ = _service([])

    assert _summaries(service) == ()
    assert _references(service) == ()
