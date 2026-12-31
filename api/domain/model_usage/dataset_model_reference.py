"""Locate the model selections a knowledge base dataset depends on.

Workflow nodes store their models in an untyped graph, but a knowledge base keeps
its model selections on the ``datasets`` row itself: the embedding model that
built the vector index, the optional summary-index LLM that writes segment
summaries, and the optional reranking model the retrieval settings call. They are
plugin models a provider can discontinue, and none appears in a workflow graph
unless a knowledge-retrieval node happens to select a reranking model of its own,
so the workflow inventory cannot see them.

Invariants preserved by :func:`extract_dataset_model_references`:

- Every reference names a non-empty provider and model, normalized the same way
  the workflow inventory normalizes graph providers, so one model never splits
  into two inventory rows.
- A dataset reports at most one reference per runtime: one embedding model, one
  summary-index LLM, and one reranking model. A blank provider or model
  contributes nothing instead of a guessed pair.
- A reranking model is reported only when the retrieval settings actually call
  it: reranking must be enabled and must use a model rather than weighted-score
  fusion, which combines scores arithmetically and calls no external model.
- A summary-index LLM is reported only when summary indexing is enabled and the
  dataset is indexed with high-quality (vector) indexing. The editor keeps the
  selected model when the feature is switched off, and the indexing executor
  only generates summaries for vector indexes, so neither the stored selection
  alone nor keyword-only indexing proves that the model runs.
- An external knowledge base indexes no local vector store and embeds nothing,
  so it reports no reference even if a legacy row still carries model columns.
- Extraction is pure: it reads its arguments only and never mutates the stored
  settings.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, NamedTuple

from domain.model_usage.model_reference import canonical_provider_id

#: ``datasets.provider`` value of a knowledge base that delegates retrieval to an
#: external API instead of a local vector store.
EXTERNAL_DATASET_PROVIDER = "external"

#: ``retrieval_model.reranking_mode`` value in which the stored reranking model is
#: the one that runs. The weighted-score alternative fuses vector and keyword
#: scores arithmetically and calls no model.
RERANKING_MODEL_MODE = "reranking_model"

#: ``datasets.indexing_technique`` value whose documents get summaries. The
#: indexing executor embeds segments and generates summaries only for vector
#: indexes; ``economy`` builds a keyword index instead.
HIGH_QUALITY_INDEXING_TECHNIQUE = "high_quality"


class DatasetModelType(StrEnum):
    """The model runtime a knowledge-base reference belongs to.

    ``LLM`` is the summary-index model today; no other knowledge-base setting
    selects an LLM, so the runtime identifies why the model is used.
    """

    TEXT_EMBEDDING = "text-embedding"
    RERANK = "rerank"
    LLM = "llm"


@dataclass(frozen=True, slots=True)
class DatasetModelReference:
    """One model selection stored on one knowledge base dataset."""

    provider: str
    model: str
    model_type: DatasetModelType


class _ModelSelection(NamedTuple):
    """A validated provider/model pair."""

    provider: str
    model: str


def extract_dataset_model_references(
    *,
    dataset_provider: str,
    indexing_technique: str | None,
    embedding_model_provider: str | None,
    embedding_model: str | None,
    retrieval_model: Mapping[str, Any] | None,
    summary_index_setting: Mapping[str, Any] | None,
) -> tuple[DatasetModelReference, ...]:
    """Collect every model selection one dataset row declares.

    Precondition: ``dataset_provider`` is the stored ``datasets.provider`` value
    and ``indexing_technique`` the stored one (``None`` for a dataset that never
    selected an index technique); ``retrieval_model`` and
    ``summary_index_setting`` are the decoded
    ``datasets.retrieval_model`` and ``datasets.summary_index_setting`` payloads,
    or ``None`` when the dataset never saved them. Blank column values represent a
    dataset that never selected a model.
    Postcondition: references are ordered embedding, summary index, then
    reranking, are immutable, and satisfy the module invariants. The function
    raises nothing for malformed payloads; the parts it cannot interpret are
    skipped.
    """

    if dataset_provider == EXTERNAL_DATASET_PROVIDER:
        return ()
    candidates = (
        _embedding_reference(embedding_model_provider, embedding_model),
        _summary_index_reference(indexing_technique, summary_index_setting),
        _reranking_reference(retrieval_model),
    )
    return tuple(reference for reference in candidates if reference is not None)


def _embedding_reference(provider: object, model: object) -> DatasetModelReference | None:
    """Return the embedding reference of one dataset, or ``None`` when absent."""

    selection = _model_selection(provider, model)
    if selection is None:
        return None
    return DatasetModelReference(
        provider=selection.provider,
        model=selection.model,
        model_type=DatasetModelType.TEXT_EMBEDDING,
    )


def _summary_index_reference(
    indexing_technique: str | None,
    summary_index_setting: Mapping[str, Any] | None,
) -> DatasetModelReference | None:
    """Return the LLM that writes summary-index segments, when it runs.

    The editor stores the whole setting with ``model_name`` and
    ``model_provider_name``; ``enable`` decides whether summaries are requested
    and the index technique decides whether the indexing executor generates
    them at all. Postcondition: ``None`` unless the dataset uses high-quality
    indexing, summary indexing is enabled, and the setting names both a provider
    and a model.
    """

    if indexing_technique != HIGH_QUALITY_INDEXING_TECHNIQUE:
        return None
    if not isinstance(summary_index_setting, Mapping):
        return None
    if not summary_index_setting.get("enable"):
        return None
    selection = _model_selection(
        summary_index_setting.get("model_provider_name"),
        summary_index_setting.get("model_name"),
    )
    if selection is None:
        return None
    return DatasetModelReference(
        provider=selection.provider,
        model=selection.model,
        model_type=DatasetModelType.LLM,
    )


def _reranking_reference(retrieval_model: Mapping[str, Any] | None) -> DatasetModelReference | None:
    """Return the reranking reference a retrieval configuration calls.

    Postcondition: ``None`` unless reranking is enabled, the mode selects a
    model, and that selection names both a provider and a model.
    """

    if not isinstance(retrieval_model, Mapping):
        return None
    if retrieval_model.get("reranking_enable") is not True:
        return None
    mode = retrieval_model.get("reranking_mode")
    if mode is not None and mode != RERANKING_MODEL_MODE:
        return None
    reranking = retrieval_model.get("reranking_model")
    if not isinstance(reranking, Mapping):
        return None
    selection = _model_selection(
        reranking.get("reranking_provider_name"),
        reranking.get("reranking_model_name"),
    )
    if selection is None:
        return None
    return DatasetModelReference(
        provider=selection.provider,
        model=selection.model,
        model_type=DatasetModelType.RERANK,
    )


def _model_selection(provider: object, model: object) -> _ModelSelection | None:
    """Read a provider and model pair, or ``None`` when it is not a selection."""

    provider_name = _text(provider)
    model_name = _text(model)
    if provider_name is None or model_name is None:
        return None
    return _ModelSelection(provider=canonical_provider_id(provider_name), model=model_name)


def _text(value: object) -> str | None:
    """Return a non-empty stripped string, or ``None`` for any other value."""

    if isinstance(value, str) and value.strip():
        return value.strip()
    return None
