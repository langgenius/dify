"""Importing knowledge pipeline DSL documents.

Invariants:

- Nothing is written before the document, its dependencies, its workflow and its Knowledge Index settings
  are valid. The pipeline, its draft workflow and its knowledge base are then written in one transaction.
- Effects that cannot join that transaction happen after it commits and never fail the import: the
  dependency record, the removal of a confirmed pending import, and creator access.
- Only ``PipelineDslError`` becomes a failed import. Any other exception is a fault and propagates.
"""

import logging
import uuid
from functools import partial
from urllib.parse import urlparse

import yaml

from domain.rag_pipeline.dataset_reference import restore_dataset_reference
from domain.rag_pipeline.dsl import PipelineDsl, pending_import_owned_by
from libs.url_utils import github_blob_to_raw_url
from machinery.context import RequestContext
from services.dsl_content import DSL_MAX_SIZE, dsl_content_size
from services.dsl_version import check_version_compatibility
from services.rag_pipeline.dsl.contracts import (
    CURRENT_PIPELINE_DSL_VERSION,
    CreateDatasetFromDslCommand,
    DslSourceFetcher,
    GrantDatasetCreatorAccess,
    ImportCompleted,
    ImportFailed,
    ImportMode,
    ImportPending,
    ImportPhase,
    ImportPipelineCommand,
    ImportStatus,
    KnowledgeIndexSettingsReader,
    PendingImportStore,
    PendingPipelineImport,
    PipelineDependencies,
    PipelineDslRepository,
    PipelineIcon,
    PipelineImportResult,
    PipelineImportWrite,
    PipelineImportWritten,
)
from services.rag_pipeline.dsl.errors import (
    InvalidPipelineDslError,
    PendingImportError,
    PipelineDslError,
    PipelineDslSourceError,
    PipelineNotFoundError,
    domain_rules,
)

logger = logging.getLogger(__name__)

_YAML_SUFFIXES = (".yml", ".yaml")


class PipelineDslImportService:
    """Imports documents as pipelines with their knowledge bases."""

    def __init__(
        self,
        *,
        pipelines: PipelineDslRepository,
        pending_imports: PendingImportStore,
        dependencies: PipelineDependencies,
        knowledge_index_settings: KnowledgeIndexSettingsReader,
        sources: DslSourceFetcher,
        grant_creator_access: GrantDatasetCreatorAccess,
    ) -> None:
        self._pipelines = pipelines
        self._pending_imports = pending_imports
        self._dependencies = dependencies
        self._knowledge_index_settings = knowledge_index_settings
        self._sources = sources
        self._grant_creator_access = grant_creator_access

    def import_pipeline(self, context: RequestContext, command: ImportPipelineCommand) -> PipelineImportResult:
        """Import a document, or hold it when its version needs confirmation.

        Returns ``ImportFailed`` for every expected failure, with nothing written. On ``ImportCompleted``
        the caller has creator access to a knowledge base the import created.
        """
        import_id = str(uuid.uuid4())
        try:
            content = self._resolve_source(command)
            result = self._import_content(
                context,
                import_id=import_id,
                mode=command.mode,
                content=content,
                target_pipeline_id=command.target_pipeline_id,
                icon=None,
            )
        except PipelineDslError as error:
            return _failed(import_id, error)
        self._grant_access_to_created_dataset(context, result)
        return result

    def create_dataset_from_dsl(
        self, context: RequestContext, command: CreateDatasetFromDslCommand
    ) -> PipelineImportResult:
        """Create a knowledge base and its pipeline from an inline document, with the caller's icon.

        Same results as ``import_pipeline``, except that access to the new knowledge base is left to the
        caller, which sets its visibility first.
        """
        import_id = str(uuid.uuid4())
        try:
            return self._import_content(
                context,
                import_id=import_id,
                mode=ImportMode.YAML_CONTENT,
                content=self._resolve_source(
                    ImportPipelineCommand(mode=ImportMode.YAML_CONTENT, yaml_content=command.yaml_content)
                ),
                target_pipeline_id=None,
                icon=command.icon,
            )
        except PipelineDslError as error:
            return _failed(import_id, error)

    def confirm_import(self, context: RequestContext, import_id: str) -> PipelineImportResult:
        """Import a held document on its importer's confirmation.

        Returns ``ImportFailed`` when the pending import is unknown, expired or someone else's, and for
        every failure of the document itself. A failed confirmation keeps the pending import, so it can be
        retried until it expires.
        """
        try:
            pending = self._pending_imports.load(import_id)
            if pending is None or not pending_import_owned_by(
                owner_workspace_id=pending.workspace_id,
                owner_account_id=pending.account_id,
                workspace_id=context.active_workspace_id,
                account_id=context.account_id,
            ):
                raise PendingImportError("Import information expired or does not exist")
            dsl = _parse(pending.yaml_content)
            written = self._save(
                context,
                dsl,
                phase=ImportPhase.CONFIRMED,
                target_pipeline_id=pending.target_pipeline_id,
                icon=None,
            )
        except PipelineDslError as error:
            return _failed(import_id, error)
        self._pending_imports.consume(import_id)
        result = ImportCompleted(
            import_id=import_id,
            status=ImportStatus.COMPLETED,
            pipeline_id=written.pipeline_id,
            dataset_id=written.dataset_id,
            dataset_created=written.dataset_created,
            imported_dsl_version=dsl.version,
        )
        self._grant_access_to_created_dataset(context, result)
        return result

    def _resolve_source(self, command: ImportPipelineCommand) -> str:
        """Return the document text. Raises ``PipelineDslSourceError``."""
        match command.mode:
            case ImportMode.YAML_CONTENT:
                if not command.yaml_content:
                    raise PipelineDslSourceError("yaml_content is required when import_mode is yaml-content")
                return _inline_content(command.yaml_content)
            case ImportMode.YAML_URL:
                if not command.yaml_url:
                    raise PipelineDslSourceError("yaml_url is required when import_mode is yaml-url")
                return self._fetch(command.yaml_url)

    def _fetch(self, url: str) -> str:
        # A link to a YAML file on a GitHub page is read from the raw file it shows.
        if urlparse(url).path.endswith(_YAML_SUFFIXES):
            url = github_blob_to_raw_url(url)
        try:
            raw = self._sources.fetch(url.strip())
        except PipelineDslSourceError as error:
            raise PipelineDslSourceError(f"Error fetching YAML from URL: {error}") from error
        if dsl_content_size(raw) > DSL_MAX_SIZE:
            raise PipelineDslSourceError("File size exceeds the limit of 10MB")
        try:
            content = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise PipelineDslSourceError(f"Error fetching YAML from URL: {error}") from error
        if not content:
            raise PipelineDslSourceError("Empty content from url")
        return content

    def _import_content(
        self,
        context: RequestContext,
        *,
        import_id: str,
        mode: ImportMode,
        content: str,
        target_pipeline_id: str | None,
        icon: PipelineIcon | None,
    ) -> PipelineImportResult:
        """Import a document's text. Raises ``PipelineDslError`` with nothing written."""
        dsl = _parse(content)
        status = check_version_compatibility(dsl.version, CURRENT_PIPELINE_DSL_VERSION)
        if status == ImportStatus.FAILED:
            raise InvalidPipelineDslError(f"Invalid DSL version: {dsl.version}")
        workspace_id = context.active_workspace_id
        if target_pipeline_id and not self._pipelines.pipeline_exists(workspace_id, target_pipeline_id):
            raise PipelineNotFoundError("Pipeline not found")
        if status == ImportStatus.PENDING:
            self._pending_imports.hold(
                import_id,
                PendingPipelineImport(
                    workspace_id=workspace_id,
                    account_id=context.account_id,
                    mode=mode,
                    yaml_content=content,
                    target_pipeline_id=target_pipeline_id,
                ),
            )
            return ImportPending(import_id=import_id, pipeline_id=target_pipeline_id, imported_dsl_version=dsl.version)

        declared = self._dependencies.validate(dsl.dependencies)
        written = self._save(context, dsl, phase=ImportPhase.DIRECT, target_pipeline_id=target_pipeline_id, icon=icon)
        if declared:
            self._dependencies.remember(written.pipeline_id, declared)
        return ImportCompleted(
            import_id=import_id,
            status=status,
            pipeline_id=written.pipeline_id,
            dataset_id=written.dataset_id,
            dataset_created=written.dataset_created,
            imported_dsl_version=dsl.version,
        )

    def _save(
        self,
        context: RequestContext,
        dsl: PipelineDsl,
        *,
        phase: ImportPhase,
        target_pipeline_id: str | None,
        icon: PipelineIcon | None,
    ) -> PipelineImportWritten:
        """Validate the document's parts and write them. ``icon`` None uses the document's icon."""
        with domain_rules():
            metadata = dsl.metadata()
            workflow = (
                dsl.require_workflow()
                .without_viewport()
                .with_dataset_references(partial(_restore_reference, context.active_workspace_id))
            )
            knowledge_index_nodes = workflow.knowledge_index_nodes()
        return self._pipelines.save_import(
            PipelineImportWrite(
                workspace_id=context.active_workspace_id,
                account_id=context.account_id,
                phase=phase,
                target_pipeline_id=target_pipeline_id,
                metadata=metadata,
                icon=icon or metadata.icon,
                workflow=workflow,
                knowledge_index_settings=tuple(
                    self._knowledge_index_settings.read(node_data) for node_data in knowledge_index_nodes
                ),
            )
        )

    def _grant_access_to_created_dataset(self, context: RequestContext, result: PipelineImportResult) -> None:
        if isinstance(result, ImportCompleted) and result.dataset_created:
            self._grant_creator_access(context, result.dataset_id)


def _restore_reference(workspace_id: str, reference: object) -> str | None:
    return restore_dataset_reference(reference=reference, workspace_id=workspace_id)


def _inline_content(content: str) -> str:
    if dsl_content_size(content) > DSL_MAX_SIZE:
        raise PipelineDslSourceError("File size exceeds the limit of 10MB")
    return content


def _parse(content: str) -> PipelineDsl:
    """Parse a document's text into a DSL with a valid envelope. Raises ``InvalidPipelineDslError``."""
    try:
        document = yaml.safe_load(content)
    except yaml.YAMLError as error:
        raise InvalidPipelineDslError(f"Invalid YAML format: {error}") from error
    with domain_rules():
        return PipelineDsl.parse(document)


def _failed(import_id: str, error: PipelineDslError) -> ImportFailed:
    logger.warning("Knowledge pipeline DSL import %s failed: %s", import_id, error)
    return ImportFailed(import_id=import_id, error=str(error))
