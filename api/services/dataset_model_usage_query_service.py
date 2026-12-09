"""Read-only model-usage inventory across a workspace's knowledge bases.

A model provider can discontinue a model at any time, and a knowledge base keeps
its model selections on the dataset row instead of a workflow graph: the
embedding model that built the vector index, the summary-index LLM that writes
segment summaries, and the reranking model the retrieval settings call. None is
visible to the workflow inventory, yet each breaks indexing or retrieval when it
disappears, so the knowledge-base surface needs its own inventory and the reverse
lookup an operator needs after reading a deprecation notice — "which knowledge
bases still use this model?".

Invariants owned here:

- A reported usage belongs to a dataset the caller may see. Visibility is the
  same account-facing policy the dataset list applies, so the inventory never
  widens access to a knowledge base the caller cannot open.
- One usage is reported per ``(dataset, provider, model, model type)``. A
  knowledge base that selects the same model for both embedding and reranking
  keeps two rows because each editor field must be changed separately, while the
  same selection read twice is merged into one row.
- Counts and pages are derived from the same collected usages, so a summary and
  the reference list it links to can never disagree.
- Results are deterministically ordered. Equal inputs always produce equal
  output ordering, which keeps pagination stable across repeated requests.

The service performs no writes and keeps no cache: a knowledge base saved a
second from now is reflected by the next request.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Protocol

from domain.model_usage.dataset_model_reference import (
    DatasetModelReference,
    DatasetModelType,
    extract_dataset_model_references,
)
from domain.model_usage.model_reference import canonical_provider_id
from machinery.context import RequestContext
from services.knowledge.entities.datasets import DatasetModelConfigurationRecord

type _UsageKey = tuple[str, str, str, DatasetModelType]
type _SummaryKey = tuple[str, str, DatasetModelType]


@dataclass(frozen=True, slots=True)
class DatasetModelUsage:
    """One knowledge base field that selects a model.

    ``icon_*`` fields are the dataset's stored display icon; each is ``None``
    when the dataset has no usable icon of that part.
    """

    provider: str
    model: str
    model_type: DatasetModelType
    dataset_id: str
    dataset_name: str
    icon_type: str | None
    icon: str | None
    icon_background: str | None
    icon_url: str | None


@dataclass(frozen=True, slots=True)
class DatasetModelUsageSummary:
    """Aggregate of every knowledge base that selects one model."""

    provider: str
    model: str
    model_type: DatasetModelType
    dataset_count: int


@dataclass(frozen=True, slots=True)
class DatasetModelUsageReferencePage:
    """One page of usage rows plus the totals needed to page further."""

    items: tuple[DatasetModelUsage, ...]
    total: int
    page: int
    limit: int
    has_more: bool


@dataclass(frozen=True, slots=True)
class DatasetModelUsageFilters:
    """Optional narrowing of the inventory.

    ``provider`` matches the canonical provider identifier; ``model`` matches a
    case-insensitive substring of the model name, which is how an operator
    searches after reading a deprecation notice; ``model_type`` limits rows to one
    model runtime, such as ``text-embedding`` or ``llm``.
    """

    provider: str | None = None
    model: str | None = None
    model_type: DatasetModelType | None = None


class DatasetModelUsageSourceQuery(Protocol):
    """Visibility port that yields the dataset model configurations to inspect."""

    def list_model_usage_sources(self, context: RequestContext) -> Sequence[DatasetModelConfigurationRecord]: ...


class DatasetModelUsageQuery(Protocol):
    """Read-only inventory of the models a workspace's knowledge bases select."""

    def list_models(
        self, context: RequestContext, filters: DatasetModelUsageFilters
    ) -> tuple[DatasetModelUsageSummary, ...]: ...

    def list_references(
        self,
        context: RequestContext,
        filters: DatasetModelUsageFilters,
        *,
        page: int,
        limit: int,
    ) -> DatasetModelUsageReferencePage: ...


class DatasetModelUsageQueryService:
    """Answer knowledge-base model-usage questions from the visible dataset rows.

    The service owns aggregation and filtering, not persistence or visibility:
    it reads :class:`DatasetModelConfigurationRecord` values from its port, so the
    same rules can be exercised with fixtures and the database adapter stays a
    thin reader. It holds no cache, so a dataset saved a moment ago is reflected by
    the next request.
    """

    def __init__(self, *, sources: DatasetModelUsageSourceQuery) -> None:
        self._sources = sources

    def list_models(
        self, context: RequestContext, filters: DatasetModelUsageFilters
    ) -> tuple[DatasetModelUsageSummary, ...]:
        """Return one summary per ``(provider, model, model type)`` in the workspace.

        Precondition: ``context`` carries an active workspace and an account id.
        Postcondition: summaries cover exactly the usages ``list_references``
        returns for the same ``filters``, ordered by descending knowledge-base
        count and then by provider and model so equal inputs always order
        identically.
        """

        return _summarize(self._collect(context, filters))

    def list_references(
        self,
        context: RequestContext,
        filters: DatasetModelUsageFilters,
        *,
        page: int,
        limit: int,
    ) -> DatasetModelUsageReferencePage:
        """Return one page of usage rows for ``filters``.

        Precondition: ``page`` is at least 1 and ``limit`` is at least 1; the
        transport validates both before calling.
        Postcondition: ``items`` holds the rows at the requested offset of the
        deterministically ordered collection, ``total`` counts every row the
        filters select, and ``has_more`` is true exactly when rows follow the
        page. A request beyond the last page returns no items and ``has_more``
        false.
        """

        usages = self._collect(context, filters)
        start = (page - 1) * limit
        items = usages[start : start + limit]
        return DatasetModelUsageReferencePage(
            items=items,
            total=len(usages),
            page=page,
            limit=limit,
            has_more=start + len(items) < len(usages),
        )

    def _collect(self, context: RequestContext, filters: DatasetModelUsageFilters) -> tuple[DatasetModelUsage, ...]:
        """Collect, merge, filter, and order every visible knowledge-base usage.

        Precondition: ``context`` carries an active workspace and an account id.
        Postcondition: the result holds one row per ``(dataset, provider, model,
        model type)`` that the caller may see and that satisfies the provider,
        model, and model-type filters, sorted by :func:`_usage_sort_key`.
        """

        merged: dict[_UsageKey, DatasetModelUsage] = {}
        for usage in _iter_usages(self._sources.list_model_usage_sources(context), _canonical_filters(filters)):
            merged.setdefault(_usage_key(usage), usage)
        return tuple(sorted(merged.values(), key=_usage_sort_key))


def _iter_usages(
    sources: Iterable[DatasetModelConfigurationRecord],
    filters: DatasetModelUsageFilters,
) -> Iterable[DatasetModelUsage]:
    """Yield the visible usages of every source that satisfy ``filters``."""

    return (
        _usage(source, reference)
        for source in sources
        for reference in extract_dataset_model_references(
            dataset_provider=source.provider,
            indexing_technique=source.indexing_technique,
            embedding_model_provider=source.embedding_model_provider,
            embedding_model=source.embedding_model,
            retrieval_model=source.retrieval_model,
            summary_index_setting=source.summary_index_setting,
        )
        if _matches(reference, filters)
    )


def _usage(source: DatasetModelConfigurationRecord, reference: DatasetModelReference) -> DatasetModelUsage:
    """Build one usage row from a dataset projection and a model reference."""

    return DatasetModelUsage(
        provider=reference.provider,
        model=reference.model,
        model_type=reference.model_type,
        dataset_id=source.id,
        dataset_name=source.name,
        icon_type=_icon_field(source.icon_info, "icon_type"),
        icon=_icon_field(source.icon_info, "icon"),
        icon_background=_icon_field(source.icon_info, "icon_background"),
        icon_url=_icon_field(source.icon_info, "icon_url"),
    )


def _text(value: object) -> str | None:
    """Return a non-empty stripped string, or ``None`` for any other value."""

    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _icon_field(icon_info: Mapping[str, Any], key: str) -> str | None:
    """Return one string field of the stored dataset icon, or ``None``."""

    return _text(icon_info.get(key))


def _usage_key(usage: DatasetModelUsage) -> _UsageKey:
    return (usage.dataset_id, usage.provider, usage.model, usage.model_type)


def _matches(reference: DatasetModelReference, filters: DatasetModelUsageFilters) -> bool:
    """Return whether a reference satisfies the provider, model, and type filters."""

    if filters.model_type is not None and reference.model_type is not filters.model_type:
        return False
    if filters.model is not None and filters.model.casefold() not in reference.model.casefold():
        return False
    return filters.provider is None or reference.provider == filters.provider


def _canonical_filters(filters: DatasetModelUsageFilters) -> DatasetModelUsageFilters:
    """Normalize a provider filter the same way stored providers are normalized."""

    if filters.provider is None:
        return filters
    return replace(filters, provider=canonical_provider_id(filters.provider))


def _summarize(usages: Sequence[DatasetModelUsage]) -> tuple[DatasetModelUsageSummary, ...]:
    """Aggregate usages into one summary per provider, model, and model type.

    Postcondition: each summary's ``dataset_count`` counts the distinct knowledge
    bases that select the model, so a dataset contributing two rows for the same
    model still counts once.
    """

    datasets: dict[_SummaryKey, set[str]] = {}
    for usage in usages:
        datasets.setdefault(_summary_key(usage), set()).add(usage.dataset_id)
    summaries = (
        DatasetModelUsageSummary(
            provider=key[0],
            model=key[1],
            model_type=key[2],
            dataset_count=len(dataset_ids),
        )
        for key, dataset_ids in datasets.items()
    )
    return tuple(sorted(summaries, key=_summary_sort_key))


def _summary_key(usage: DatasetModelUsage) -> _SummaryKey:
    return (usage.provider, usage.model, usage.model_type)


def _summary_sort_key(summary: DatasetModelUsageSummary) -> tuple[int, str, str, str]:
    return (-summary.dataset_count, summary.provider, summary.model, summary.model_type.value)


def _usage_sort_key(usage: DatasetModelUsage) -> tuple[str, str, str, str, str]:
    return (
        usage.dataset_name.casefold(),
        usage.dataset_id,
        usage.model_type.value,
        usage.provider,
        usage.model,
    )
