"""In-memory implementations of the knowledge pipeline DSL slice's ports."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from domain.rag_pipeline.errors import InvalidPipelineDslError, PipelineDslWorkflowError
from machinery.context import RequestContext
from services.knowledge.datasets.contracts import RagPipelineDatasetSettings
from services.rag_pipeline.dsl.contracts import (
    DeclaredDependencies,
    PendingPipelineImport,
    PipelineExportSource,
    PipelineImportWrite,
    PipelineImportWritten,
)
from services.rag_pipeline.dsl.errors import PipelineDslSourceError, PipelineNotFoundError

WORKSPACE_ID = "11111111-1111-1111-1111-111111111111"
ACCOUNT_ID = "22222222-2222-2222-2222-222222222222"


def request_context(*, workspace_id: str = WORKSPACE_ID, account_id: str = ACCOUNT_ID) -> RequestContext:
    return RequestContext(
        request_id="request-1", trace_id=None, account_id=account_id, active_workspace_id=workspace_id
    )


@dataclass
class InMemoryPipelines:
    """Pipelines by ``(workspace_id, pipeline_id)``. Records every write it accepts."""

    existing: set[tuple[str, str]] = field(default_factory=set)
    export_sources: dict[tuple[str, str], PipelineExportSource] = field(default_factory=dict)
    written: PipelineImportWritten = field(
        default_factory=lambda: PipelineImportWritten(
            pipeline_id="pipeline-1", dataset_id="dataset-1", dataset_created=True
        )
    )
    save_error: Exception | None = None
    writes: list[PipelineImportWrite] = field(default_factory=list)
    export_reads: list[tuple[str, str, bool]] = field(default_factory=list)

    def pipeline_exists(self, workspace_id: str, pipeline_id: str, *, dataset_id: str | None = None) -> bool:
        return (workspace_id, pipeline_id) in self.existing and dataset_id in (None, self.written.dataset_id)

    def save_import(self, write: PipelineImportWrite) -> PipelineImportWritten:
        if self.save_error is not None:
            raise self.save_error
        self.writes.append(write)
        return self.written

    def read_export_source(
        self, workspace_id: str, pipeline_id: str, *, include_secret: bool, dataset_id: str | None = None
    ) -> PipelineExportSource:
        self.export_reads.append((workspace_id, pipeline_id, include_secret))
        source = self.export_sources.get((workspace_id, pipeline_id))
        if source is None or dataset_id not in (None, self.written.dataset_id):
            raise PipelineNotFoundError("Pipeline not found")
        return source


@dataclass
class InMemoryPendingImports:
    held: dict[str, PendingPipelineImport] = field(default_factory=dict)
    load_error: Exception | None = None
    consume_error: Exception | None = None
    consumed: list[str] = field(default_factory=list)

    leases: set[tuple[str, str]] = field(default_factory=set)

    def acquire_confirmation(self, import_id: str, account_id: str) -> Callable[[], None] | None:
        key = (import_id, account_id)
        if key in self.leases:
            return None
        self.leases.add(key)
        return lambda: self.leases.remove(key)

    def hold(self, import_id: str, pending: PendingPipelineImport) -> None:
        self.held[import_id] = pending

    def load(self, import_id: str) -> PendingPipelineImport | None:
        if self.load_error is not None:
            raise self.load_error
        return self.held.get(import_id)

    def consume(self, import_id: str) -> None:
        if self.consume_error is not None:
            raise self.consume_error
        self.consumed.append(import_id)
        self.held.pop(import_id, None)


@dataclass
class RecordingDependencies:
    """Accepts a list of mappings as a declaration, and reports what it was asked to remember."""

    remembered: dict[str, DeclaredDependencies] = field(default_factory=dict)
    missing_by_pipeline: dict[tuple[str, str], Sequence[Mapping[str, object]]] = field(default_factory=dict)
    exported: Sequence[Mapping[str, object]] = ()
    export_error: Exception | None = None
    events: list[str] = field(default_factory=list)

    def validate(self, declared: object) -> DeclaredDependencies:
        self.events.append("validate")
        if not declared:
            return DeclaredDependencies(())
        if not isinstance(declared, list) or not all(isinstance(item, Mapping) for item in declared):
            raise InvalidPipelineDslError("invalid dependencies")
        return DeclaredDependencies(tuple(declared))

    def remember(self, pipeline_id: str, dependencies: DeclaredDependencies) -> None:
        self.events.append("remember")
        self.remembered[pipeline_id] = dependencies

    def missing(self, workspace_id: str, pipeline_id: str) -> Sequence[Mapping[str, object]]:
        return self.missing_by_pipeline.get((workspace_id, pipeline_id), ())

    def for_export(self, workspace_id: str, source: object) -> Sequence[Mapping[str, object]]:
        if self.export_error is not None:
            raise self.export_error
        return self.exported


class PlainSettingsReader:
    """Reads the settings a test wrote on a Knowledge Index node, and refuses a node marked ``invalid``."""

    def read(self, node_data: Mapping[str, Any]) -> RagPipelineDatasetSettings:
        if node_data.get("invalid"):
            raise PipelineDslWorkflowError("invalid knowledge index")
        return RagPipelineDatasetSettings(
            chunk_structure=node_data.get("chunk_structure", "text_model"),
            indexing_technique=node_data.get("indexing_technique", "economy"),
            embedding_model_provider=None,
            embedding_model=None,
            keyword_number=10,
            retrieval_model={},
        )


@dataclass
class StaticSources:
    """Serves documents by URL and records the URLs it was asked for."""

    documents: dict[str, str] = field(default_factory=dict)
    requested: list[str] = field(default_factory=list)

    def fetch(self, url: str) -> str:
        self.requested.append(url)
        if url not in self.documents:
            raise PipelineDslSourceError("Error fetching YAML from URL: 404 Not Found")
        return self.documents[url]


@dataclass
class RecordingCreatorAccess:
    granted: list[tuple[RequestContext, str]] = field(default_factory=list)

    def __call__(self, context: RequestContext, dataset_id: str) -> None:
        self.granted.append((context, dataset_id))
