"""Records and ports of the knowledge pipeline DSL slice.

Records are immutable values that cross the slice boundary. Ports are owned by the use cases in this
package; the pipeline repository, the pending-import store and the kernel-facing adapters implement them.
Other slices take what they need from here, not from the domain package.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, NewType, Protocol

from domain.rag_pipeline.dsl import (
    CURRENT_PIPELINE_DSL_VERSION,
    KNOWLEDGE_INDEX_NODE_TYPE,
    ImportPhase,
    PipelineIcon,
    PipelineMetadata,
    PipelineWorkflowDsl,
)
from machinery.context import RequestContext
from services.entities.dsl_import_status import ImportMode, ImportStatus
from services.knowledge.datasets.contracts import RagPipelineDatasetSettings

__all__ = [
    "CURRENT_PIPELINE_DSL_VERSION",
    "KNOWLEDGE_INDEX_NODE_TYPE",
    "CreateDatasetFromDslCommand",
    "DeclaredDependencies",
    "DslSourceFetcher",
    "GrantDatasetCreatorAccess",
    "ImportCompleted",
    "ImportFailed",
    "ImportMode",
    "ImportPending",
    "ImportPhase",
    "ImportPipelineCommand",
    "ImportStatus",
    "KnowledgeIndexSettingsReader",
    "PendingImportStore",
    "PendingPipelineImport",
    "PipelineDependencies",
    "PipelineDslExporter",
    "PipelineDslRepository",
    "PipelineExportSource",
    "PipelineIcon",
    "PipelineImportResult",
    "PipelineImportWrite",
    "PipelineImportWritten",
    "PipelineMetadata",
    "PipelineWorkflowDsl",
    "RagPipelineDatasetSettings",
    "WorkflowDependencySource",
]

DeclaredDependencies = NewType("DeclaredDependencies", tuple[Mapping[str, object], ...])
"""Plugin dependencies a document declares, validated by ``PipelineDependencies.validate``."""

type GrantDatasetCreatorAccess = Callable[[RequestContext, str], None]
"""Give the caller creator access to the knowledge base with the given id. Best effort: never raises."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ImportPipelineCommand:
    """A request to import a document, inline or from a link, as a new pipeline or over an existing one."""

    mode: ImportMode
    yaml_content: str | None = None
    """The document. Required when ``mode`` is ``YAML_CONTENT``."""
    yaml_url: str | None = None
    """Where to fetch the document. Required when ``mode`` is ``YAML_URL``."""
    target_pipeline_id: str | None = None
    """The pipeline to overwrite. None creates a new pipeline and knowledge base."""


@dataclass(frozen=True, slots=True, kw_only=True)
class CreateDatasetFromDslCommand:
    """A request to create a knowledge base and its pipeline from an inline document."""

    yaml_content: str
    icon: PipelineIcon
    """The knowledge base icon. It replaces the icon the document states."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ImportFailed:
    """The import was refused and nothing was written. ``error`` is the message for the caller."""

    import_id: str
    error: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ImportPending:
    """The document's version needs the caller's confirmation. It is held and nothing else was written."""

    import_id: str
    pipeline_id: str | None
    """The pipeline the caller asked to overwrite, or None."""
    imported_dsl_version: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ImportCompleted:
    """The pipeline and its knowledge base were written."""

    import_id: str
    status: ImportStatus
    """``COMPLETED``, or ``COMPLETED_WITH_WARNINGS`` for a document of an older minor version."""
    pipeline_id: str
    dataset_id: str
    dataset_created: bool
    """Whether this import created the knowledge base, as opposed to updating an existing one."""
    imported_dsl_version: str


type PipelineImportResult = ImportFailed | ImportPending | ImportCompleted


@dataclass(frozen=True, slots=True, kw_only=True)
class PendingPipelineImport:
    """A document held until its importer confirms it."""

    workspace_id: str
    account_id: str
    mode: ImportMode
    yaml_content: str
    target_pipeline_id: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class PipelineImportWrite:
    """Everything one import writes, validated before the write transaction opens."""

    workspace_id: str
    account_id: str
    phase: ImportPhase
    target_pipeline_id: str | None
    metadata: PipelineMetadata
    icon: PipelineIcon
    """The icon of a knowledge base this import creates."""
    workflow: PipelineWorkflowDsl
    knowledge_index_settings: tuple[RagPipelineDatasetSettings, ...]
    """The settings of each Knowledge Index node in graph order. Never empty."""


@dataclass(frozen=True, slots=True, kw_only=True)
class PipelineImportWritten:
    pipeline_id: str
    dataset_id: str
    dataset_created: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class WorkflowDependencySource:
    """What plugin dependencies of a draft workflow are derived from. Holds unmasked values: never export it."""

    graph: Mapping[str, Any]
    llm_environment_models: Mapping[str, Mapping[str, Any]]
    """The model selection of each LLM environment variable, by variable name."""


@dataclass(frozen=True, slots=True, kw_only=True)
class PipelineExportSource:
    """A pipeline's stored values, read in one short transaction."""

    name: str
    """The knowledge base name, which is the name the document carries."""
    description: str
    icon: Mapping[str, Any] | None
    """The knowledge base's stored icon, or None when it has none."""
    workflow: Mapping[str, Any]
    """The draft workflow's content. Secret variables are masked unless the read asked for secrets."""
    dependency_source: WorkflowDependencySource


class PipelineDslRepository(Protocol):
    """Pipelines, their draft workflows and their knowledge bases, scoped by workspace."""

    def pipeline_exists(self, workspace_id: str, pipeline_id: str) -> bool:
        """Whether the workspace has the pipeline. An id that cannot be a pipeline id is not found."""
        ...

    def save_import(self, write: PipelineImportWrite) -> PipelineImportWritten:
        """Write the pipeline, its draft workflow and its knowledge base in one transaction.

        On failure nothing is written. Raises ``PipelineNotFoundError`` when the phase requires the target
        and it is gone, ``ChunkStructureConflictError`` when the phase protects a published pipeline's
        chunk structure, and ``PipelineDslWorkflowError`` when a workflow variable is invalid or the
        workflow references an uploaded file the workspace does not own.
        """
        ...

    def read_export_source(self, workspace_id: str, pipeline_id: str, *, include_secret: bool) -> PipelineExportSource:
        """Read what an export needs.

        Raises ``PipelineNotFoundError`` when the workspace has no such pipeline, and
        ``PipelineExportError`` when the pipeline has no knowledge base or no draft workflow.
        """
        ...


class PendingImportStore(Protocol):
    """Short-lived storage for documents awaiting confirmation."""

    def hold(self, import_id: str, pending: PendingPipelineImport) -> None: ...

    def load(self, import_id: str) -> PendingPipelineImport | None:
        """Return the held document, or None when it is unknown or expired.

        Raises ``PendingImportError`` when the stored record cannot be read.
        """
        ...

    def consume(self, import_id: str) -> None:
        """Forget a confirmed document. Best effort: a store failure is logged, not raised."""
        ...


class PipelineDependencies(Protocol):
    """Plugin dependencies of pipelines: declared by documents, remembered per pipeline, derived on export."""

    def validate(self, declared: object) -> DeclaredDependencies:
        """Validate the dependencies a document declares. A document that declares none yields an empty value.

        Raises ``InvalidPipelineDslError`` when the declaration is malformed.
        """
        ...

    def remember(self, pipeline_id: str, dependencies: DeclaredDependencies) -> None:
        """Remember an imported pipeline's dependencies for a later check.

        Best effort: a store failure is logged, not raised.
        """
        ...

    def missing(self, workspace_id: str, pipeline_id: str) -> Sequence[Mapping[str, object]]:
        """Return the remembered dependencies that the workspace has not installed.

        Raises ``PipelineDslDependencyError`` when the remembered record cannot be read.
        """
        ...

    def for_export(self, workspace_id: str, source: WorkflowDependencySource) -> Sequence[Mapping[str, object]]:
        """Derive the dependencies an exported document declares.

        Raises ``PipelineExportError`` when the workflow uses a plugin that cannot be declared.
        """
        ...


class KnowledgeIndexSettingsReader(Protocol):
    """Reads knowledge base settings from a Knowledge Index node."""

    def read(self, node_data: Mapping[str, Any]) -> RagPipelineDatasetSettings:
        """Raises ``PipelineDslWorkflowError`` when the node data is not a valid Knowledge Index configuration."""
        ...


class DslSourceFetcher(Protocol):
    """Fetches a document from a link."""

    def fetch(self, url: str) -> str:
        """Return the document's text.

        Raises ``PipelineDslSourceError``, with the message the importer is shown, when the link cannot be
        fetched or what it returns is too large, not UTF-8 text, or empty.
        """
        ...


class PipelineDslExporter(Protocol):
    """What other slices need from this one: a pipeline as a DSL document."""

    def export(self, context: RequestContext, pipeline_id: str, *, include_secret: bool) -> str:
        """Return the pipeline as YAML.

        Raises ``PipelineNotFoundError`` and ``PipelineExportError``.
        """
        ...
