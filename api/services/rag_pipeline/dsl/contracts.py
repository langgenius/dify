"""Records and ports of the knowledge pipeline DSL slice.

Records are immutable values that cross the slice boundary. Ports are owned by the use cases in this
package; the pipeline repository, the pending-import store and the kernel-facing adapters implement them.

Every name here is defined here. Domain types appear in the signatures of the persistence port, whose
adapter maps them, and are imported from the domain by whoever needs them.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, NewType, Protocol

from domain.rag_pipeline.dsl import PipelineIcon, PipelineMetadata, PipelineWorkflowDsl
from machinery.context import RequestContext
from services.entities.dsl_import_status import ImportMode, ImportStatus
from services.knowledge.datasets.contracts import RagPipelineDatasetSettings

DeclaredDependencies = NewType("DeclaredDependencies", tuple[Mapping[str, object], ...])
"""Plugin dependencies a document declares, validated by ``PipelineDependencies.validate``."""

type GrantDatasetCreatorAccess = Callable[[RequestContext, str], None]
"""Give the caller creator access to the knowledge base with the given id. Best effort: never raises."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ImportPipelineCommand:
    """A request to import a document, inline or from a link, as a new pipeline or over an existing one.

    ``yaml_content`` is the document, required when ``mode`` is ``YAML_CONTENT``. ``yaml_url`` is where to
    fetch it, required when ``mode`` is ``YAML_URL``. ``target_pipeline_id`` is the pipeline to overwrite;
    None creates a new pipeline and knowledge base.
    """

    mode: ImportMode
    yaml_content: str | None = None
    yaml_url: str | None = None
    target_pipeline_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class DatasetIconChoice:
    """The knowledge base icon a caller chose. None means the field was not given."""

    icon: str | None = None
    icon_type: str | None = None
    icon_background: str | None = None
    icon_url: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ImportFailed:
    """The import was refused and nothing was written. ``error`` is the message for the caller."""

    import_id: str
    error: str
    current_dsl_version: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ImportPending:
    """The document's version needs the caller's confirmation. It is held and nothing else was written.

    ``pipeline_id`` is the pipeline the caller asked to overwrite, or None.
    """

    import_id: str
    pipeline_id: str | None
    imported_dsl_version: str
    current_dsl_version: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ImportCompleted:
    """The pipeline and its knowledge base were written.

    ``status`` is ``COMPLETED``, or ``COMPLETED_WITH_WARNINGS`` for a document of an older minor version.
    ``dataset_created`` tells whether this import created the knowledge base, as opposed to updating an
    existing one.
    """

    import_id: str
    status: ImportStatus
    pipeline_id: str
    dataset_id: str
    dataset_created: bool
    imported_dsl_version: str
    current_dsl_version: str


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
class ImportWriteRules:
    """What the use case decided about one write. The two import paths differ only in these.

    - ``target_required``: a target pipeline that is gone fails the write. Otherwise a new pipeline is created.
    - ``fallback_dataset_name``: the name of a new knowledge base whose pipeline has no name. Empty keeps
      the name empty.
    - ``number_dataset_name``: a new knowledge base's name gets a numeric suffix that is unique in the
      workspace.
    - ``keep_published_chunk_structure``: a published pipeline refuses a document with another chunk
      structure.
    - ``replace_dataset_settings``: an existing knowledge base takes the document's chunk structure,
      technique and retrieval settings.
    """

    target_required: bool
    fallback_dataset_name: str
    number_dataset_name: bool
    keep_published_chunk_structure: bool
    replace_dataset_settings: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class PipelineImportWrite:
    """Everything one import writes, validated before the write transaction opens.

    ``icon`` is the icon of a knowledge base this import creates. ``knowledge_index_settings`` holds the
    settings of each Knowledge Index node in graph order and is never empty.
    """

    workspace_id: str
    account_id: str
    rules: ImportWriteRules
    target_pipeline_id: str | None
    metadata: PipelineMetadata
    icon: PipelineIcon
    workflow: PipelineWorkflowDsl
    knowledge_index_settings: tuple[RagPipelineDatasetSettings, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class PipelineImportWritten:
    pipeline_id: str
    dataset_id: str
    dataset_created: bool


@dataclass(frozen=True, slots=True)
class WorkflowDependencySource:
    """What plugin dependencies of a draft workflow are derived from. Holds unmasked values: never export it.

    ``llm_environment_models`` is the model selection of each LLM environment variable, by variable name.
    """

    graph: Mapping[str, Any]
    llm_environment_models: Mapping[str, Mapping[str, Any]]


@dataclass(frozen=True, slots=True, kw_only=True)
class PipelineExportSource:
    """A pipeline's stored values, read in one short transaction.

    ``name`` is the knowledge base name, which is the name the document carries. ``icon`` is the knowledge
    base's stored icon, or None when it has none. ``workflow`` is the draft workflow's content, with secret
    values blanked unless they were asked for.
    """

    name: str
    description: str
    icon: Mapping[str, Any] | None
    workflow: Mapping[str, Any]
    dependency_source: WorkflowDependencySource


class PipelineDslRepository(Protocol):
    """Pipelines, their draft workflows and their knowledge bases, scoped by workspace."""

    def pipeline_exists(self, workspace_id: str, pipeline_id: str) -> bool:
        """Whether the workspace has the pipeline. An id that cannot be a pipeline id is not found."""
        ...

    def save_import(
        self, write: PipelineImportWrite, *, before_commit: Callable[[], None] | None = None
    ) -> PipelineImportWritten:
        """Write the pipeline, its draft workflow and its knowledge base in one transaction.

        ``before_commit`` runs after the writes and before the commit; an error it raises rolls the writes
        back and propagates. On failure nothing is written. Raises ``PipelineNotFoundError`` when the rules
        require the target and it is gone, ``ChunkStructureConflictError`` when the rules protect a published pipeline's
        chunk structure, ``InvalidPipelineDslError`` when the pipeline or knowledge base name is longer than
        it can be stored, and ``PipelineDslWorkflowError`` when a workflow variable is invalid, a value cannot
        be stored as JSON, or the workflow references an uploaded file the workspace does not own.
        """
        ...

    def read_export_source(self, workspace_id: str, pipeline_id: str, *, include_secret: bool) -> PipelineExportSource:
        """Read what an export needs. Secret values are blanked unless ``include_secret`` is set.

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
        """Forget a confirmed document. Raises ``PendingImportError`` when the store cannot remove it."""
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
