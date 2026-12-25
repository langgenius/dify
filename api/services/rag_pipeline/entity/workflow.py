"""Owner identifiers and detached inputs for console pipeline workflows."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, NamedTuple, TypedDict

from machinery.context import RequestContext
from services.knowledge.entities.resource_scope import DatasetRef


class PipelineScope(NamedTuple):
    context: RequestContext
    dataset_id: str
    pipeline_id: str

    @property
    def dataset(self) -> DatasetRef:
        return DatasetRef(self.context.active_workspace_id, self.dataset_id)


@dataclass(frozen=True, slots=True)
class DraftChanges:
    graph: dict[str, Any]
    expected_hash: str | None
    environment: list[dict[str, Any]] | None
    conversation: list[dict[str, Any]] | None
    variables: list[dict[str, Any]] | None


class DraftRevision(NamedTuple):
    hash: str
    updated_at: datetime


class PublicationSource(NamedTuple):
    """All persisted fields copied by publication, used to detect changes during preparation."""

    draft_id: str
    graph: str
    features: str
    environment: str
    conversation: str
    variables: str
    active_version: str | None
    is_published: bool


class TransformSource(NamedTuple):
    pipeline_id: str | None
    provider: str
    datasource_type: str | None
    doc_form: str | None
    indexing_technique: str | None
    embedding_model: str | None
    embedding_model_provider: str | None
    keyword_number: int | None
    retrieval_model: dict[str, Any] | None
    summary_index_setting: dict[str, Any] | None


class StepInputs(NamedTuple):
    nodes: list[dict[str, Any]]
    variables: list[dict[str, Any]]


WEBSITE_NODES = {"firecrawl": "1752565402678", "jinareader": "1752491761974", "watercrawl": "watercrawl"}


class PipelineRetryInputs(TypedDict):
    inputs: dict[str, object]
    start_node_id: str
    datasource_type: str
    datasource_info_list: list[dict[str, object]]
    original_document_id: str
