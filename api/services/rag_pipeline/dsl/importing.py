"""Import knowledge pipeline DSL documents and confirm version changes.

A pending document belongs to its originating account and workspace. Confirmation checks the
current dataset grant and binding again, holds an exclusive lease across the database commit,
and consumes the document only after the write and creator access setup succeed.
"""

import logging
import uuid
from collections.abc import Callable
from contextlib import ExitStack
from functools import partial

from domain.rag_pipeline.dsl import CURRENT_PIPELINE_DSL_VERSION, PipelineDsl, PipelineIcon
from domain.rag_pipeline.errors import (
    InvalidPipelineDslError,
    PipelineDslEnvelopeError,
    PipelineDslError,
    PipelineDslSyntaxError,
)
from libs.emoji_normalization import normalize_icon_for_storage
from machinery.context import RequestContext
from services.dsl_content import DSL_MAX_SIZE, dsl_content_size
from services.dsl_dataset_reference import restore_dataset_reference
from services.dsl_version import check_version_compatibility
from services.entities.dsl_import_status import ImportMode, ImportStatus
from services.knowledge.datasets.contracts import DatasetCreationRecoveryError
from services.rag_pipeline.dsl.contracts import (
    DatasetIconChoice,
    DslSourceFetcher,
    GrantDatasetCreatorAccess,
    ImportCompleted,
    ImportFailed,
    ImportPending,
    ImportPipelineCommand,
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
    PendingImportError,
    PendingImportNotFoundError,
    PipelineDslOperationError,
    PipelineDslSourceError,
    PipelineImportCommitUnknownError,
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
        initialize_private_dataset: Callable[[RequestContext, str], object],
    ) -> None:
        self._initialize_private_dataset = initialize_private_dataset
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
                expected_dataset_id=command.expected_dataset_id,
                dataset_name=command.dataset_name,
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
                expected_dataset_id=None,
                dataset_name=None,
                icon=icon,
            )
        except (PipelineDslError, PipelineDslOperationError) as error:
            return _failed(import_id, error)

    def confirm_import(
        self, context: RequestContext, import_id: str, authorize_target: Callable[[str | None, bool], str | None]
    ) -> PipelineImportResult:
        """Reauthorize the held target, commit it once and then consume its pending record.

        A definite write failure releases the lease for retry. An uncertain commit or failed
        acknowledgement keeps the lease until the pending record expires.
        """
        release = self._pending_imports.acquire_confirmation(import_id, context.account_id)
        if release is None:
            return ImportFailed(
                import_id=import_id,
                error="Import confirmation in progress",
                current_dsl_version=CURRENT_PIPELINE_DSL_VERSION,
            )
        with ExitStack() as lease:
            lease.callback(release)
            try:
                pending = self._pending_imports.load(import_id)
                if pending is None or (pending.workspace_id, pending.account_id) != (
                    context.active_workspace_id,
                    context.account_id,
                ):
                    raise PendingImportNotFoundError("Import information expired or does not exist")
                dataset_id = authorize_target(
                    pending.target_pipeline_id, pending.icon is not None and pending.target_pipeline_id is None
                )
                if pending.expected_dataset_id is not None and dataset_id != pending.expected_dataset_id:
                    raise PipelineNotFoundError("Pipeline dataset changed")
                dsl = PipelineDsl.from_yaml(pending.yaml_content)
                result = self._complete_import(
                    context,
                    import_id=import_id,
                    status=ImportStatus.COMPLETED,
                    dsl=dsl,
                    target_pipeline_id=pending.target_pipeline_id,
                    expected_dataset_id=dataset_id,
                    dataset_name=pending.dataset_name,
                    icon=pending.icon,
                    replace_dataset_settings=pending.target_pipeline_id is not None,
                )
            except PipelineImportCommitUnknownError:
                lease.pop_all()
                raise
            except (PipelineDslError, PipelineDslOperationError) as error:
                return _failed(import_id, error)
            try:
                if result.dataset_created and pending.icon is not None:
                    self._initialize_private_dataset(context, result.dataset_id)
                else:
                    self._grant_access_to_created_dataset(context, result)
            except DatasetCreationRecoveryError:
                lease.pop_all()
                raise
            lease.pop_all()
            try:
                self._pending_imports.consume(import_id)
            except PendingImportError:
                logger.exception("Failed to clear committed pipeline confirmation %s", import_id)
            else:
                release()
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
        icon: DatasetIconChoice | None,
        expected_dataset_id: str | None,
        dataset_name: str | None,
    ) -> PipelineImportResult:
        """Import a document's text. Raises an import refusal with nothing written."""
        dsl = PipelineDsl.from_yaml(content)
        status = check_version_compatibility(dsl.version, CURRENT_PIPELINE_DSL_VERSION)
        if status == ImportStatus.FAILED:
            # The version policy is shared by every DSL kind, so it is not the pipeline domain's to own.
            raise InvalidPipelineDslError(f"Invalid DSL version: {dsl.version}")
        workspace_id = context.active_workspace_id
        if target_pipeline_id and not self._pipelines.pipeline_exists(
            workspace_id, target_pipeline_id, dataset_id=expected_dataset_id
        ):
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
                    expected_dataset_id=expected_dataset_id,
                    dataset_name=dataset_name,
                    icon=icon,
                ),
            )
            return ImportPending(
                import_id=import_id,
                pipeline_id=target_pipeline_id,
                imported_dsl_version=dsl.version,
                current_dsl_version=CURRENT_PIPELINE_DSL_VERSION,
            )

        return self._complete_import(
            context,
            import_id=import_id,
            status=status,
            dsl=dsl,
            target_pipeline_id=target_pipeline_id,
            expected_dataset_id=expected_dataset_id,
            dataset_name=dataset_name,
            icon=icon,
            replace_dataset_settings=False,
        )

    def _complete_import(
        self,
        context: RequestContext,
        *,
        import_id: str,
        status: ImportStatus,
        dsl: PipelineDsl,
        target_pipeline_id: str | None,
        expected_dataset_id: str | None,
        dataset_name: str | None,
        icon: DatasetIconChoice | None,
        replace_dataset_settings: bool,
    ) -> ImportCompleted:
        """Validate the same document and persist its dependencies for direct and confirmed imports."""
        declared = self._dependencies.validate(dsl.dependencies)
        written = self._save(
            context,
            dsl,
            target_pipeline_id=target_pipeline_id,
            expected_dataset_id=expected_dataset_id,
            dataset_name=dataset_name,
            icon=icon,
            replace_dataset_settings=replace_dataset_settings,
        )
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
        target_pipeline_id: str | None,
        icon: DatasetIconChoice | None,
        expected_dataset_id: str | None,
        dataset_name: str | None,
        replace_dataset_settings: bool,
    ) -> PipelineImportWritten:
        """Validate the document's parts and write them. ``icon`` None uses the document's icon."""
        metadata = dsl.metadata()
        workflow = (
            dsl.require_workflow()
            .without_viewport()
            .with_dataset_references(partial(_restore_reference, context.active_workspace_id))
        )
        knowledge_index_nodes = workflow.knowledge_index_nodes()
        resolved_icon = (
            metadata.icon
            if icon is None
            else PipelineIcon(
                icon=icon.icon,
                icon_type=icon.icon_type,
                icon_background=icon.icon_background,
                icon_url=icon.icon_url,
            )
        )
        normalized_icon = (
            PipelineIcon(
                icon=normalize_icon_for_storage(resolved_icon.icon_type, resolved_icon.icon),
                icon_type=resolved_icon.icon_type,
                icon_background=resolved_icon.icon_background,
                icon_url=resolved_icon.icon_url,
            )
            if isinstance(resolved_icon.icon, str)
            else resolved_icon
        )
        return self._pipelines.save_import(
            PipelineImportWrite(
                workspace_id=context.active_workspace_id,
                account_id=context.account_id,
                expected_dataset_id=expected_dataset_id,
                dataset_name=dataset_name,
                selected_icon=icon is not None,
                replace_dataset_settings=replace_dataset_settings,
                target_pipeline_id=target_pipeline_id,
                metadata=metadata,
                icon=normalized_icon,
                workflow=workflow,
                knowledge_index_settings=tuple(
                    self._knowledge_index_settings.read(node_data) for node_data in knowledge_index_nodes
                ),
            ),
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
