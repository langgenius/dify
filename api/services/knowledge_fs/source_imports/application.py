"""Source import use cases: authorize each operation on the knowledge base, forward it, and commit imports.

Every console method takes the caller's ``RequestContext`` and the control space the knowledge
base is reached through. A refused authorization raises the shared space access errors before
anything is forwarded; KnowledgeFS refusals and unreadable replies raise the shared KnowledgeFS
errors.

An import committed here keeps the markers of ``domain.knowledge_fs.source_import_markers``:
the source is marked as syncing with a ``pendingImport`` marker of the run, and the background
task that ``ImportFinisher`` schedules writes ``lastImport`` and the sync policy once the run ends.
"""

from collections.abc import Mapping

from domain.knowledge_fs.source_import_markers import (
    INITIAL_IMPORT_KEY,
    LAST_IMPORT_KEY,
    PENDING_IMPORT_KEY,
    PREVIEW_KEY,
    ImportMarkerKind,
    completed_import_marker,
    failed_import_marker,
    is_completed_marker,
    marker_sync_policy,
    matching_import_marker,
    matching_initial_website_import_marker,
    pending_import_marker,
    sync_policy_marker,
)
from enums.knowledge_fs import KnowledgeFSSourceStatus
from machinery.context import RequestContext
from services.knowledge_fs.errors import KnowledgeFSProductRequestRejectedError
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.source_imports.contracts import (
    AtomicSourceUpdate,
    ImportCommit,
    ImportFinisher,
    ImportOutcome,
    KnowledgeFSSourceWorkflowState,
    OnlineDocumentCommit,
    OnlineDocumentImport,
    OnlineDriveCommit,
    OnlineDriveImport,
    PreviewPagePage,
    PreviewSelectionCommit,
    ProviderItemsImport,
    ReselectionCommit,
    SourceFiles,
    SourceFileSelection,
    SourceImportsGateway,
    SourceImportState,
    SourcePages,
    SourcePageSelection,
    WebsiteCommit,
    WebsiteCrawlImport,
)
from services.knowledge_fs.source_imports.errors import (
    ImportWorkflowSourceMismatchError,
    PreviewWorkflowSourceMismatchError,
    SourceImportNotReadyError,
)
from services.knowledge_fs.sources.contracts import ImportedSourceUpdate, SourceWorkflow, SyncPolicySetting
from services.knowledge_fs.space_access.contracts import SpaceAccess, SpaceGrant

_ACTIVE_STATES = frozenset(
    {
        KnowledgeFSSourceWorkflowState.QUEUED,
        KnowledgeFSSourceWorkflowState.RUNNING,
        KnowledgeFSSourceWorkflowState.CRAWLING,
        KnowledgeFSSourceWorkflowState.IMPORTING,
        KnowledgeFSSourceWorkflowState.SYNCING,
    }
)
_CONFLICT = 409
_BAD_REQUEST = 400


class SourceImportsService:
    def __init__(self, *, space_access: SpaceAccess, gateway: SourceImportsGateway, finisher: ImportFinisher) -> None:
        self._space_access = space_access
        self._gateway = gateway
        self._finisher = finisher

    def preview_crawl(
        self, *, context: RequestContext, control_space_id: str, source_id: str, idempotency_key: str
    ) -> SourceWorkflow:
        """Start a crawl of the website source whose pages are only previewed, not imported."""
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.PREVIEW_SOURCE_CRAWL, source_id)
        return self._gateway.preview_crawl(grant=grant, source_id=source_id, idempotency_key=idempotency_key)

    def import_website_crawl(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        source_id: str,
        crawl: WebsiteCrawlImport,
        idempotency_key: str,
    ) -> SourceWorkflow:
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.IMPORT_SELECTED_SOURCE_CRAWL, source_id)
        return self._gateway.import_website_crawl(
            grant=grant, source_id=source_id, crawl=crawl, idempotency_key=idempotency_key
        )

    def import_provider_items(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        source_id: str,
        items: ProviderItemsImport,
        idempotency_key: str,
    ) -> SourceWorkflow:
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.IMPORT_SOURCE_WORKFLOW, source_id)
        return self._gateway.import_provider_items(
            grant=grant, source_id=source_id, items=items, idempotency_key=idempotency_key
        )

    def get_workflow(self, *, context: RequestContext, control_space_id: str, run_id: str) -> SourceWorkflow:
        return self._get_workflow(context.active_workspace_id, context.account_id, control_space_id, run_id)

    def cancel_workflow(
        self, *, context: RequestContext, control_space_id: str, run_id: str, reason: str | None
    ) -> SourceWorkflow:
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.CANCEL_SOURCE_WORKFLOW, run_id)
        return self._gateway.cancel_workflow(grant=grant, run_id=run_id, reason=reason)

    def retry_workflow(self, *, context: RequestContext, control_space_id: str, run_id: str) -> SourceWorkflow:
        """Retry a run that did not complete, or reconcile one that completed, then resume its import.

        A run that completed is not retried. A retry KnowledgeFS refuses with a conflict counts when a
        fresh read shows the run completed meanwhile; otherwise the refusal is raised. When the run
        belongs to a committed import (``lastImport``, ``pendingImport`` or a first website crawl
        names it), the source is marked as syncing with the run's pending marker again and the run
        is handed to the background task that finishes it; a conflict on that marking is left to
        that task, which reads the source again.
        """
        workspace_id, account_id = context.active_workspace_id, context.account_id
        workflow = self._get_workflow(workspace_id, account_id, control_space_id, run_id)
        if workflow.state != KnowledgeFSSourceWorkflowState.COMPLETED:
            grant = self._grant_for(
                workspace_id, account_id, control_space_id, KnowledgeFSOperation.RETRY_SOURCE_WORKFLOW, run_id
            )
            try:
                workflow = self._gateway.retry_workflow(grant=grant, run_id=run_id)
            except KnowledgeFSProductRequestRejectedError as error:
                if error.status_code != _CONFLICT:
                    raise
                # A concurrent retry may have completed the run between the read and the retry.
                workflow = self._get_workflow(workspace_id, account_id, control_space_id, run_id)
                if workflow.state != KnowledgeFSSourceWorkflowState.COMPLETED:
                    raise
        self._resume(workspace_id, account_id, control_space_id, workflow)
        return workflow

    def list_preview_pages(
        self, *, context: RequestContext, control_space_id: str, run_id: str, cursor: str | None, limit: int
    ) -> PreviewPagePage:
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.LIST_CRAWL_PREVIEW_PAGES, run_id)
        return self._gateway.list_preview_pages(grant=grant, run_id=run_id, cursor=cursor, limit=limit)

    def select_preview_pages(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        run_id: str,
        page_ids: tuple[str, ...],
        idempotency_key: str,
    ) -> SourceWorkflow:
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.SELECT_CRAWL_PREVIEW_PAGES, run_id)
        return self._gateway.select_preview_pages(
            grant=grant, run_id=run_id, page_ids=page_ids, idempotency_key=idempotency_key
        )

    def commit_import(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        source_id: str,
        commit: ImportCommit,
        idempotency_key: str,
    ) -> SourceWorkflow:
        """Start an import and leave finishing it to the background task.

        After the run starts, the source is marked as syncing with the run's ``pendingImport``
        marker (skipped when it already is), and the run is handed to ``ImportFinisher``.

        Raises ``PreviewWorkflowSourceMismatchError`` when a crawl preview selection names a run of
        another source, before anything is imported, and ``ImportWorkflowSourceMismatchError`` when
        KnowledgeFS starts the run for another source; the source is not marked then.
        """
        return self._start(
            context.active_workspace_id,
            context.account_id,
            control_space_id,
            source_id,
            commit,
            None,
            idempotency_key,
        )

    def reimport(
        self,
        *,
        workspace_id: str,
        account_id: str,
        control_space_id: str,
        source_id: str,
        commit: ReselectionCommit,
        source_update: ImportedSourceUpdate,
        idempotency_key: str,
    ) -> SourceWorkflow:
        """Start a new import that applies ``source_update`` and the commit's sync policy in the same step.

        KnowledgeFS updates the source with the import, so the source is not marked here; the run
        is handed to ``ImportFinisher``. Raises ``ImportWorkflowSourceMismatchError`` when the run
        belongs to another source.
        """
        atomic = AtomicSourceUpdate(source=source_update, sync_policy=commit.sync_policy)
        return self._start(workspace_id, account_id, control_space_id, source_id, commit, atomic, idempotency_key)

    def list_pages(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        source_id: str,
        cursor: str | None,
        limit: int,
        parent_id: str | None,
        tree_view: bool,
    ) -> SourcePages:
        """List the provider pages of an online-document source; ``tree_view`` lists one branch of the tree."""
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.LIST_SOURCE_PAGES, source_id)
        return self._gateway.list_pages(
            grant=grant, source_id=source_id, cursor=cursor, limit=limit, parent_id=parent_id, tree_view=tree_view
        )

    def import_pages(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        source_id: str,
        pages: tuple[SourcePageSelection, ...],
    ) -> ImportOutcome:
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.IMPORT_SOURCE_PAGES, source_id)
        return self._gateway.import_pages(grant=grant, source_id=source_id, pages=pages)

    def list_files(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        source_id: str,
        query: tuple[tuple[str, str], ...],
    ) -> SourceFiles:
        """List the files of an online-drive source; ``query`` is forwarded as given."""
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.LIST_SOURCE_FILES, source_id)
        return self._gateway.list_files(grant=grant, source_id=source_id, query=query)

    def import_files(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        source_id: str,
        files: tuple[SourceFileSelection, ...],
    ) -> ImportOutcome:
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.IMPORT_SOURCE_FILES, source_id)
        return self._gateway.import_files(grant=grant, source_id=source_id, files=files)

    def finish_import(
        self, *, workspace_id: str, account_id: str, control_space_id: str, source_id: str, workflow_id: str
    ) -> str:
        """Record how the import run ended on the source, and give the source its sync policy once it completed.

        Precondition: the run was committed for the source by this service. Returns ``workflow_id``.
        When the source carries no marker of the run, or the run failed after its marker was
        already recorded, nothing is written. A run that did not complete replaces the pending
        marker with a failed ``lastImport`` and sets the source to error. A completed run records a
        completed ``lastImport``, sets the source active, and replaces the sync policy with the one
        the marker asks for.

        Raises ``SourceImportNotReadyError`` while the run is active, or while a website import's
        cleanup still refuses the sync policy (KnowledgeFS answers 400 then); the caller retries.
        Raises ``ImportMarkerInvalidError`` when the marker's sync policy is unusable.
        """
        workflow = self._get_workflow(workspace_id, account_id, control_space_id, workflow_id)
        if workflow.state in _ACTIVE_STATES:
            raise SourceImportNotReadyError("KnowledgeFS Source import is still running")
        read_grant = self._grant_for(
            workspace_id, account_id, control_space_id, KnowledgeFSOperation.GET_SOURCE, source_id
        )
        state = self._gateway.read_import_state(grant=read_grant, source_id=source_id)
        pending = matching_import_marker(state.metadata.get(PENDING_IMPORT_KEY), workflow_id)
        last_import = matching_import_marker(state.metadata.get(LAST_IMPORT_KEY), workflow_id)
        completed_import = last_import if is_completed_marker(last_import) else None
        if pending is None and last_import is None:
            return workflow_id
        if workflow.state != KnowledgeFSSourceWorkflowState.COMPLETED:
            if pending is not None:
                failure = failed_import_marker(
                    pending,
                    workflow_id=workflow.id,
                    state=workflow.state,
                    error_code=workflow.last_error_code,
                    error_message=workflow.failure.message if workflow.failure is not None else None,
                )
                # A merge patch: an omitted marker would stay, so the pending marker is written as None.
                self._write_state(
                    workspace_id,
                    account_id,
                    control_space_id,
                    source_id,
                    state.version,
                    {PENDING_IMPORT_KEY: None, LAST_IMPORT_KEY: failure, PREVIEW_KEY: False},
                    KnowledgeFSSourceStatus.ERROR,
                )
            return workflow_id
        marker = completed_import or pending or last_import
        source_version = state.version
        if completed_import is None and marker is not None:
            completion = completed_import_marker(marker, workflow.id)
            written = self._write_state(
                workspace_id,
                account_id,
                control_space_id,
                source_id,
                state.version,
                {PENDING_IMPORT_KEY: None, LAST_IMPORT_KEY: completion, PREVIEW_KEY: False},
                KnowledgeFSSourceStatus.ACTIVE,
            )
            marker = completion
            source_version = written.version
        if marker is not None:
            self._apply_marker_policy(workspace_id, account_id, control_space_id, source_id, marker, source_version)
        return workflow_id

    def _apply_marker_policy(
        self,
        workspace_id: str,
        account_id: str,
        control_space_id: str,
        source_id: str,
        marker: Mapping[str, object],
        source_version: int,
    ) -> None:
        policy = marker_sync_policy(marker)
        read_grant = self._grant_for(
            workspace_id, account_id, control_space_id, KnowledgeFSOperation.GET_SOURCE_SYNC_POLICY, source_id
        )
        revision = self._gateway.find_sync_policy_revision(grant=read_grant, source_id=source_id)
        write_grant = self._grant_for(
            workspace_id, account_id, control_space_id, KnowledgeFSOperation.UPDATE_SOURCE_SYNC_POLICY, source_id
        )
        try:
            self._gateway.replace_sync_policy(
                grant=write_grant,
                source_id=source_id,
                setting=SyncPolicySetting(
                    mode=policy.mode, enabled=policy.enabled, custom_interval_seconds=policy.custom_interval_seconds
                ),
                expected_revision=0 if revision is None else revision,
                expected_source_version=source_version,
            )
        except KnowledgeFSProductRequestRejectedError as error:
            # A website selection replacement can still be deleting its old documents after the run
            # completed; KnowledgeFS refuses the policy write with 400 until it is done.
            if error.status_code != _BAD_REQUEST or marker.get("kind") != ImportMarkerKind.WEBSITE_CRAWL_IMPORT:
                raise
            raise SourceImportNotReadyError("Website source import cleanup is still running") from error

    def _start(
        self,
        workspace_id: str,
        account_id: str,
        control_space_id: str,
        source_id: str,
        commit: ImportCommit,
        atomic: AtomicSourceUpdate | None,
        idempotency_key: str,
    ) -> SourceWorkflow:
        preview_workflow_id: str | None = None
        match commit:
            case PreviewSelectionCommit():
                preview_workflow_id = commit.preview_workflow_id
                preview = self._get_workflow(workspace_id, account_id, control_space_id, preview_workflow_id)
                if preview.source_id != source_id:
                    raise PreviewWorkflowSourceMismatchError()
                grant = self._grant_for(
                    workspace_id,
                    account_id,
                    control_space_id,
                    KnowledgeFSOperation.SELECT_CRAWL_PREVIEW_PAGES,
                    preview_workflow_id,
                )
                workflow = self._gateway.select_preview_pages(
                    grant=grant, run_id=preview_workflow_id, page_ids=commit.page_ids, idempotency_key=idempotency_key
                )
                kind = ImportMarkerKind.CRAWL_PREVIEW_SELECTION
            case WebsiteCommit():
                grant = self._grant_for(
                    workspace_id,
                    account_id,
                    control_space_id,
                    KnowledgeFSOperation.IMPORT_SELECTED_SOURCE_CRAWL,
                    source_id,
                )
                workflow = self._gateway.import_website_crawl(
                    grant=grant,
                    source_id=source_id,
                    crawl=WebsiteCrawlImport(
                        source_urls=commit.source_urls,
                        pages=None,
                        replace_existing_selection=True,
                        atomic_update=atomic,
                    ),
                    idempotency_key=idempotency_key,
                )
                kind = ImportMarkerKind.WEBSITE_CRAWL_IMPORT
            case OnlineDocumentCommit():
                grant = self._grant_for(
                    workspace_id, account_id, control_space_id, KnowledgeFSOperation.IMPORT_SOURCE_WORKFLOW, source_id
                )
                workflow = self._gateway.import_provider_items(
                    grant=grant,
                    source_id=source_id,
                    items=OnlineDocumentImport(items=commit.items, atomic_update=atomic),
                    idempotency_key=idempotency_key,
                )
                kind = ImportMarkerKind.ONLINE_DOCUMENT_IMPORT
            case OnlineDriveCommit():
                grant = self._grant_for(
                    workspace_id, account_id, control_space_id, KnowledgeFSOperation.IMPORT_SOURCE_WORKFLOW, source_id
                )
                workflow = self._gateway.import_provider_items(
                    grant=grant,
                    source_id=source_id,
                    items=OnlineDriveImport(items=commit.items, atomic_update=atomic),
                    idempotency_key=idempotency_key,
                )
                kind = ImportMarkerKind.ONLINE_DRIVE_IMPORT
        if workflow.source_id != source_id:
            raise ImportWorkflowSourceMismatchError()
        if atomic is None:
            self._mark_pending(
                workspace_id,
                account_id,
                control_space_id,
                source_id,
                pending_import_marker(
                    kind=kind.value,
                    preview_workflow_id=preview_workflow_id,
                    workflow_id=workflow.id,
                    sync_policy=sync_policy_marker(
                        mode=commit.sync_policy.mode,
                        enabled=commit.sync_policy.enabled,
                        custom_interval_seconds=commit.sync_policy.custom_interval_seconds,
                    ),
                ),
            )
        self._finisher.finish_later(
            workspace_id=workspace_id,
            account_id=account_id,
            control_space_id=control_space_id,
            source_id=source_id,
            workflow_id=workflow.id,
        )
        return workflow

    def _mark_pending(
        self,
        workspace_id: str,
        account_id: str,
        control_space_id: str,
        source_id: str,
        pending: Mapping[str, object],
    ) -> None:
        grant = self._grant_for(workspace_id, account_id, control_space_id, KnowledgeFSOperation.GET_SOURCE, source_id)
        state = self._gateway.read_import_state(grant=grant, source_id=source_id)
        if state.metadata.get(PENDING_IMPORT_KEY) != pending or state.status != KnowledgeFSSourceStatus.SYNCING:
            self._write_state(
                workspace_id,
                account_id,
                control_space_id,
                state.id,
                state.version,
                {PREVIEW_KEY: False, PENDING_IMPORT_KEY: pending},
                KnowledgeFSSourceStatus.SYNCING,
            )

    def _resume(self, workspace_id: str, account_id: str, control_space_id: str, workflow: SourceWorkflow) -> None:
        source_id = workflow.source_id
        if source_id is None:
            return
        grant = self._grant_for(workspace_id, account_id, control_space_id, KnowledgeFSOperation.GET_SOURCE, source_id)
        state = self._gateway.read_import_state(grant=grant, source_id=source_id)
        last_import = matching_import_marker(state.metadata.get(LAST_IMPORT_KEY), workflow.id)
        current_pending = matching_import_marker(state.metadata.get(PENDING_IMPORT_KEY), workflow.id)
        initial_import = matching_initial_website_import_marker(state.metadata, workflow.id)
        marker = last_import or current_pending or initial_import
        if marker is None:
            return
        pending = pending_import_marker(
            kind=marker.get("kind"),
            preview_workflow_id=marker.get("previewWorkflowId"),
            workflow_id=workflow.id,
            sync_policy=marker.get("syncPolicy"),
        )
        try:
            if last_import is not None or current_pending != pending or state.status != KnowledgeFSSourceStatus.SYNCING:
                # A merge patch: the finished and first-crawl markers are written as None to remove them.
                try:
                    self._write_state(
                        workspace_id,
                        account_id,
                        control_space_id,
                        state.id,
                        state.version,
                        {
                            INITIAL_IMPORT_KEY: None,
                            LAST_IMPORT_KEY: None,
                            PREVIEW_KEY: False,
                            PENDING_IMPORT_KEY: pending,
                        },
                        KnowledgeFSSourceStatus.SYNCING,
                    )
                except KnowledgeFSProductRequestRejectedError as error:
                    # An earlier finishing task may still write its stale marker; the task started
                    # below reads the source again and repairs it.
                    if error.status_code != _CONFLICT:
                        raise
        finally:
            # The marking may commit even when a later step fails; the run is handed over either way.
            self._finisher.finish_later(
                workspace_id=workspace_id,
                account_id=account_id,
                control_space_id=control_space_id,
                source_id=state.id,
                workflow_id=workflow.id,
            )

    def _write_state(
        self,
        workspace_id: str,
        account_id: str,
        control_space_id: str,
        source_id: str,
        expected_version: int,
        metadata: Mapping[str, object | None],
        status: KnowledgeFSSourceStatus,
    ) -> SourceImportState:
        grant = self._grant_for(
            workspace_id, account_id, control_space_id, KnowledgeFSOperation.UPDATE_SOURCE, source_id
        )
        return self._gateway.write_import_state(
            grant=grant, source_id=source_id, expected_version=expected_version, metadata=metadata, status=status
        )

    def _get_workflow(self, workspace_id: str, account_id: str, control_space_id: str, run_id: str) -> SourceWorkflow:
        grant = self._grant_for(
            workspace_id, account_id, control_space_id, KnowledgeFSOperation.GET_SOURCE_WORKFLOW, run_id
        )
        return self._gateway.get_workflow(grant=grant, run_id=run_id)

    def _grant(
        self, context: RequestContext, control_space_id: str, operation: KnowledgeFSOperation, resource_id: str
    ) -> SpaceGrant:
        return self._grant_for(
            context.active_workspace_id, context.account_id, control_space_id, operation, resource_id
        )

    def _grant_for(
        self,
        workspace_id: str,
        account_id: str,
        control_space_id: str,
        operation: KnowledgeFSOperation,
        resource_id: str,
    ) -> SpaceGrant:
        return self._space_access.authorize(
            workspace_id=workspace_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation=operation,
            resource_id=resource_id,
        )
