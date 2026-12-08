"""Importing knowledge pipeline DSL documents.

Invariants:

- The document, its dependencies and its Knowledge Index settings are checked before the write. The
  pipeline, its draft workflow and its knowledge base are then written in one transaction, which also
  checks what only the write can (variables, stored sizes, JSON) and rolls back on any refusal, so a
  refused import leaves nothing written.
- A confirmed pending import is removed inside that transaction, before it commits, as on ``main``: a
  failed removal fails the import and nothing is written.
- Effects that cannot join that transaction happen after it commits and never fail the import: the
  dependency record and creator access.
- Only the domain's ``PipelineDslError`` and this slice's ``PipelineDslOperationError`` become a failed
  import. Any other exception is a fault and propagates.
- The two ways a document reaches the write, directly or from a confirmed pending import, differ only in
  the ``ImportWriteRules`` this module gives the write. Nothing else knows which way it came.
"""

import logging
import uuid
from collections.abc import Callable
from functools import partial

from domain.rag_pipeline.dsl import CURRENT_PIPELINE_DSL_VERSION, PipelineDsl, PipelineIcon
from domain.rag_pipeline.errors import (
    InvalidPipelineDslError,
    PipelineDslEnvelopeError,
    PipelineDslError,
    PipelineDslSyntaxError,
)
from machinery.context import RequestContext
from services.dsl_content import DSL_MAX_SIZE, dsl_content_size
from services.dsl_dataset_reference import restore_dataset_reference
from services.dsl_version import check_version_compatibility
from services.entities.dsl_import_status import ImportMode, ImportStatus
from services.rag_pipeline.dsl.contracts import (
    DatasetIconChoice,
    DslSourceFetcher,
    GrantDatasetCreatorAccess,
    ImportCompleted,
    ImportFailed,
    ImportPending,
    ImportPipelineCommand,
    ImportWriteRules,
    KnowledgeIndexSettingsReader,
    PendingImportStore,
    PendingPipelineImport,
    PipelineDependencies,
    PipelineDslRepository,
    PipelineImportResult,
    PipelineImportWrite,
    PipelineImportWritten,
)
from services.rag_pipeline.dsl.errors import (
    PendingImportNotFoundError,
    PipelineDslOperationError,
    PipelineDslSourceError,
    PipelineNotFoundError,
)

logger = logging.getLogger(__name__)

type _ImportRefusal = PipelineDslError | PipelineDslOperationError

# Refusals main answered without logging: a missing, unreadable, oversized or empty source, text that is not
# YAML, a document without a pipeline section, an unknown target and an unknown pending import. A source
# error can carry the URL, and a YAML error can quote the document, secrets included.
_UNLOGGED_REFUSALS = (
    PipelineDslSourceError,
    PipelineDslSyntaxError,
    PipelineDslEnvelopeError,
    PipelineNotFoundError,
    PendingImportNotFoundError,
)

_DIRECT_IMPORT = ImportWriteRules(
    target_required=True,
    fallback_dataset_name="Untitled",
    number_dataset_name=True,
    keep_published_chunk_structure=True,
    replace_dataset_settings=False,
)
_CONFIRMED_IMPORT = ImportWriteRules(
    target_required=False,
    fallback_dataset_name="",
    number_dataset_name=False,
    keep_published_chunk_structure=False,
    replace_dataset_settings=True,
)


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
        except (PipelineDslError, PipelineDslOperationError) as error:
            return _failed(import_id, error)
        self._grant_access_to_created_dataset(context, result)
        return result

    def import_as_new_dataset(
        self, context: RequestContext, *, yaml_content: str, icon: DatasetIconChoice
    ) -> PipelineImportResult:
        """Import an inline document as a new pipeline whose knowledge base takes the caller's icon.

        Same results as ``import_pipeline``, except that access to the new knowledge base is left to the
        caller, which decides its visibility first.
        """
        import_id = str(uuid.uuid4())
        try:
            return self._import_content(
                context,
                import_id=import_id,
                mode=ImportMode.YAML_CONTENT,
                content=self._resolve_source(
                    ImportPipelineCommand(mode=ImportMode.YAML_CONTENT, yaml_content=yaml_content)
                ),
                target_pipeline_id=None,
                icon=PipelineIcon(
                    icon=icon.icon,
                    icon_type=icon.icon_type,
                    icon_background=icon.icon_background,
                    icon_url=icon.icon_url,
                ),
            )
        except (PipelineDslError, PipelineDslOperationError) as error:
            return _failed(import_id, error)

    def confirm_import(self, context: RequestContext, import_id: str) -> PipelineImportResult:
        """Import a held document on its importer's confirmation.

        Returns ``ImportFailed`` when the pending import is unknown, expired or someone else's, and for
        every failure of the document itself. A failed confirmation keeps the pending import, so it can be
        retried until it expires.
        """
        try:
            pending = self._pending_imports.load(import_id)
            # Only the account that started the import, in the workspace it started it in, may confirm it.
            if pending is None or (pending.workspace_id, pending.account_id) != (
                context.active_workspace_id,
                context.account_id,
            ):
                raise PendingImportNotFoundError("Import information expired or does not exist")
            dsl = PipelineDsl.from_yaml(pending.yaml_content)
            written = self._save(
                context,
                dsl,
                rules=_CONFIRMED_IMPORT,
                target_pipeline_id=pending.target_pipeline_id,
                icon=None,
                before_commit=partial(self._pending_imports.consume, import_id),
            )
        except (PipelineDslError, PipelineDslOperationError) as error:
            return _failed(import_id, error)
        result = ImportCompleted(
            import_id=import_id,
            status=ImportStatus.COMPLETED,
            pipeline_id=written.pipeline_id,
            dataset_id=written.dataset_id,
            dataset_created=written.dataset_created,
            imported_dsl_version=dsl.version,
            current_dsl_version=CURRENT_PIPELINE_DSL_VERSION,
        )
        self._grant_access_to_created_dataset(context, result)
        return result

    def _resolve_source(self, command: ImportPipelineCommand) -> str:
        """Return the document text. Raises ``PipelineDslSourceError``."""
        match command.mode:
            case ImportMode.YAML_CONTENT:
                if not command.yaml_content:
                    raise PipelineDslSourceError(f"yaml_content is required when import_mode is {command.mode}")
                return _inline_content(command.yaml_content)
            case ImportMode.YAML_URL:
                if not command.yaml_url:
                    raise PipelineDslSourceError(f"yaml_url is required when import_mode is {command.mode}")
                return self._sources.fetch(command.yaml_url)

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
        """Import a document's text. Raises an import refusal with nothing written."""
        dsl = PipelineDsl.from_yaml(content)
        status = check_version_compatibility(dsl.version, CURRENT_PIPELINE_DSL_VERSION)
        if status == ImportStatus.FAILED:
            # The version policy is shared by every DSL kind, so it is not the pipeline domain's to own.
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
            return ImportPending(
                import_id=import_id,
                pipeline_id=target_pipeline_id,
                imported_dsl_version=dsl.version,
                current_dsl_version=CURRENT_PIPELINE_DSL_VERSION,
            )

        declared = self._dependencies.validate(dsl.dependencies)
        written = self._save(context, dsl, rules=_DIRECT_IMPORT, target_pipeline_id=target_pipeline_id, icon=icon)
        if declared:
            self._dependencies.remember(written.pipeline_id, declared)
        return ImportCompleted(
            import_id=import_id,
            status=status,
            pipeline_id=written.pipeline_id,
            dataset_id=written.dataset_id,
            dataset_created=written.dataset_created,
            imported_dsl_version=dsl.version,
            current_dsl_version=CURRENT_PIPELINE_DSL_VERSION,
        )

    def _save(
        self,
        context: RequestContext,
        dsl: PipelineDsl,
        *,
        rules: ImportWriteRules,
        target_pipeline_id: str | None,
        icon: PipelineIcon | None,
        before_commit: Callable[[], None] | None = None,
    ) -> PipelineImportWritten:
        """Validate the document's parts and write them. ``icon`` None uses the document's icon."""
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
                rules=rules,
                target_pipeline_id=target_pipeline_id,
                metadata=metadata,
                icon=icon or metadata.icon,
                workflow=workflow,
                knowledge_index_settings=tuple(
                    self._knowledge_index_settings.read(node_data) for node_data in knowledge_index_nodes
                ),
            ),
            before_commit=before_commit,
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


def _failed(import_id: str, error: _ImportRefusal) -> ImportFailed:
    """Called while the refusal is being handled, so the log carries its traceback, as main's did.

    Refusals main did not log are not logged.
    """
    if not isinstance(error, _UNLOGGED_REFUSALS):
        logger.exception("Knowledge pipeline DSL import %s failed: %s", import_id, error)
    return ImportFailed(import_id=import_id, error=str(error), current_dsl_version=CURRENT_PIPELINE_DSL_VERSION)
