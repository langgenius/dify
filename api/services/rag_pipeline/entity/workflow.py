"""Owner identifiers and detached inputs for console pipeline workflows."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, NamedTuple, NotRequired, TypedDict

from pydantic import ConfigDict, TypeAdapter, with_config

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


@with_config(ConfigDict(extra="allow"))
class _LocalFile(TypedDict, total=False):
    reference: str
    related_id: str
    name: str | None


class _Page(TypedDict):
    page_id: str
    type: str
    page_name: NotRequired[str | None]
    page_icon: NotRequired[object]


@with_config(ConfigDict(extra="allow"))
class _OnlineDocument(TypedDict, total=False):
    # Some historical logs contain only the selected credential.
    workspace_id: str
    page: _Page
    credential_id: str | None


@with_config(ConfigDict(extra="allow"))
class _Website(TypedDict, total=False):
    source_url: str
    url: str
    title: str | None
    source_document_id: str
    content: str | None


@with_config(ConfigDict(extra="allow"))
class _Drive(TypedDict):
    id: str
    type: str
    credential_id: NotRequired[str | None]
    bucket: NotRequired[str | None]
    name: NotRequired[str | None]


type PipelineDatasource = _LocalFile | _OnlineDocument | _Website | _Drive

_local_file = TypeAdapter(_LocalFile)
_online_document = TypeAdapter(_OnlineDocument)
_website = TypeAdapter(_Website)
_drive = TypeAdapter(_Drive)


def read_pipeline_datasource(kind: str, payload: str) -> PipelineDatasource:
    """Validate stored identities by source kind while retaining opaque plugin parameters."""
    match kind:
        case "local_file":
            return _local_file.validate_json(payload)
        case "online_document":
            return _online_document.validate_json(payload)
        case "website_crawl":
            return _website.validate_json(payload)
        case "online_drive":
            return _drive.validate_json(payload)
        case _:
            raise ValueError(f"Unsupported datasource type: {kind}")


class PipelineRetryInputs(TypedDict):
    inputs: dict[str, object]
    start_node_id: str
    datasource_type: str
    datasource_info_list: list[PipelineDatasource]
    original_document_id: str
