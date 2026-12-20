"""Source import use cases: authorize each operation on the knowledge base, forward it, and commit imports.

Every console method takes the caller's ``RequestContext`` and the control space the knowledge
base is reached through. A refused authorization raises the shared space access errors before
anything is forwarded; KnowledgeFS refusals and unreadable replies raise the shared KnowledgeFS
errors.

An import committed here keeps the markers of ``domain.knowledge_fs.source_import_markers``:
the source is marked as syncing with a pending marker of the run, and the background task that
``ImportFinisher`` schedules records the last import and the sync policy once the run ends.
"""

from contextlib import suppress

from domain.knowledge_fs.source_import_markers import (
    CompletedImportMarker,
    ImportMarker,
    ImportMarkerKind,
    RecordedSyncPolicy,
)
from enums.knowledge_fs import KnowledgeFSSourceStatus
from machinery.context import RequestContext
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.source_imports.contracts import (
    AtomicSourceUpdate,
    ImportCommit,
    ImportEnded,
    ImportFinisher,
    ImportOutcome,
    ImportPending,
    ImportResumed,
    ImportStateChange,
    KnowledgeFSSourceWorkflowState,
    OnlineDocumentCommit,
    OnlineDocumentImport,
    OnlineDriveCommit,
    OnlineDriveImport,
    PreviewPagePage,
    PreviewSelectionCommit,
    ProviderItemsImport,
    ReselectionCommit,
    SourceFileFilter,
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
    SourceRunConflictError,
    SourceStateConflictError,
    SyncPolicyConflictError,
    SyncPolicyRefusedError,
)
from services.knowledge_fs.sources.contracts import (
    ImportedSourceUpdate,
    SourceWorkflow,
    SyncPolicyRevisions,
    SyncPolicySetting,
)
from services.knowledge_fs.space_access.contracts import SpaceAccess, SpaceGrant, authorize_request

_ACTIVE_STATES = frozenset(
    {
        KnowledgeFSSourceWorkflowState.QUEUED,
        KnowledgeFSSourceWorkflowState.RUNNING,
        KnowledgeFSSourceWorkflowState.CRAWLING,
        KnowledgeFSSourceWorkflowState.IMPORTING,
        KnowledgeFSSourceWorkflowState.SYNCING,
    }
)


class SourceImportsService:
    def __init__(
        self,
        *,
        space_access: SpaceAccess,
        gateway: SourceImportsGateway,
        policy_revisions: SyncPolicyRevisions,
        finisher: ImportFinisher,
    ) -> None:
        self._space_access = space_access
        self._gateway = gateway
        self._policy_revisions = policy_revisions
        self._finisher = finisher

    def preview_crawl(
        self, *, context: RequestContext, control_space_id: str, source_id: str, idempotency_key: str
    ) -> SourceWorkflow:
        """Start a crawl of the website source whose pages are only previewed, not imported."""
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.PREVIEW_SOURCE_CRAWL,
            resource_id=source_id,
        )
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
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.IMPORT_SELECTED_SOURCE_CRAWL,
            resource_id=source_id,
        )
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
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.IMPORT_SOURCE_WORKFLOW,
            resource_id=source_id,
        )
        return self._gateway.import_provider_items(
            grant=grant, source_id=source_id, items=items, idempotency_key=idempotency_key
        )

    def get_workflow(self, *, context: RequestContext, control_space_id: str, run_id: str) -> SourceWorkflow:
        return self._get_workflow(context.active_workspace_id, context.account_id, control_space_id, run_id)

    def cancel_workflow(
        self, *, context: RequestContext, control_space_id: str, run_id: str, reason: str | None
    ) -> SourceWorkflow:
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.CANCEL_SOURCE_WORKFLOW,
            resource_id=run_id,
        )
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
            except SourceRunConflictError:
                # A concurrent retry may have completed the run between the read and the retry.
                workflow = self._get_workflow(workspace_id, account_id, control_space_id, run_id)
                if workflow.state != KnowledgeFSSourceWorkflowState.COMPLETED:
                    raise
        self._resume(workspace_id, account_id, control_space_id, workflow)
        return workflow

    def list_preview_pages(
        self, *, context: RequestContext, control_space_id: str, run_id: str, cursor: str | None, limit: int
    ) -> PreviewPagePage:
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.LIST_CRAWL_PREVIEW_PAGES,
            resource_id=run_id,
        )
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
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.SELECT_CRAWL_PREVIEW_PAGES,
            resource_id=run_id,
        )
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
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.LIST_SOURCE_PAGES, resource_id=source_id
        )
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
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.IMPORT_SOURCE_PAGES,
            resource_id=source_id,
        )
        return self._gateway.import_pages(grant=grant, source_id=source_id, pages=pages)

    def list_files(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        source_id: str,
        file_filter: SourceFileFilter,
    ) -> SourceFiles:
        """List the files of an online-drive source that ``file_filter`` selects."""
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.LIST_SOURCE_FILES, resource_id=source_id
        )
        return self._gateway.list_files(grant=grant, source_id=source_id, file_filter=file_filter)

    def import_files(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        source_id: str,
        files: tuple[SourceFileSelection, ...],
    ) -> ImportOutcome:
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.IMPORT_SOURCE_FILES,
            resource_id=source_id,
        )
        return self._gateway.import_files(grant=grant, source_id=source_id, files=files)

    def finish_import(
        self, *, workspace_id: str, account_id: str, control_space_id: str, source_id: str, workflow_id: str
    ) -> str:
        """Record how the import run ended on the source, and give the source its sync policy once it completed.

        Precondition: the run was committed for the source by this service. Returns ``workflow_id``.
        When the source carries no marker of the run, or the run failed after its marker was
        already recorded, nothing is written. A run that did not complete replaces the pending
        marker with a failed ``lastImport`` and sets the source to error. A completed run records a
        completed ``lastImport`` with the sync policy revision it may replace, sets the source
        active, and replaces that revision of the sync policy with the one the marker asks for.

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
        pending = None if state.pending_import is None else state.pending_import.of_run(workflow_id)
        last_import = None if state.last_import is None else state.last_import.of_run(workflow_id)
        if pending is None and last_import is None:
            return workflow_id
        if workflow.state != KnowledgeFSSourceWorkflowState.COMPLETED:
            if pending is not None:
                self._write_state(
                    workspace_id,
                    account_id,
                    control_space_id,
                    source_id,
                    state.version,
                    ImportEnded(
                        pending.failed(
                            workflow.id,
                            state=workflow.state,
                            error_code=workflow.last_error_code,
                            error_message=workflow.failure.message if workflow.failure is not None else None,
                        )
                    ),
                    KnowledgeFSSourceStatus.ERROR,
                )
            return workflow_id
        if isinstance(last_import, CompletedImportMarker):
            completed, source_version = last_import, state.version
        else:
            marker = pending if pending is not None else last_import.marker
            completed = marker.completed(
                workflow.id,
                policy_revision=self._policy_revision(workspace_id, account_id, control_space_id, source_id),
            )
            written = self._write_state(
                workspace_id,
                account_id,
                control_space_id,
                source_id,
                state.version,
                ImportEnded(completed),
                KnowledgeFSSourceStatus.ACTIVE,
            )
            source_version = written.version
        self._apply_marker_policy(workspace_id, account_id, control_space_id, source_id, completed, source_version)
        return workflow_id

    def _apply_marker_policy(
        self,
        workspace_id: str,
        account_id: str,
        control_space_id: str,
        source_id: str,
        completed: CompletedImportMarker,
        source_version: int,
    ) -> None:
        """Give the source the sync policy ``completed`` asks for, unless the policy moved past the import.

        A marker that records its policy revision replaces only that revision: when KnowledgeFS
        refuses the write with 409 and the policy revision has moved, the policy was already applied
        or changed by someone since, and nothing is written. A 409 at the recorded revision is a
        source version conflict and is raised for the caller to retry. A marker without a recorded
        revision replaces the latest one, as before revisions were recorded.

        Raises ``ImportMarkerInvalidError`` when the marker's sync policy is unusable.
        """
        policy = completed.marker.sync_policy.decode()
        recorded_revision = completed.policy_revision
        revision = (
            self._policy_revision(workspace_id, account_id, control_space_id, source_id)
            if recorded_revision is None
            else recorded_revision
        )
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
                expected_revision=revision,
                expected_source_version=source_version,
            )
        except SyncPolicyConflictError:
            if (
                recorded_revision is not None
                and self._policy_revision(workspace_id, account_id, control_space_id, source_id) != recorded_revision
            ):
                return
            raise
        except SyncPolicyRefusedError as error:
            # A website selection replacement can still be deleting its old documents after the run
            # completed; KnowledgeFS refuses the policy write with 400 until it is done.
            if completed.marker.kind != ImportMarkerKind.WEBSITE_CRAWL_IMPORT:
                raise
            raise SourceImportNotReadyError("Website source import cleanup is still running") from error

    def _policy_revision(self, workspace_id: str, account_id: str, control_space_id: str, source_id: str) -> int:
        """The source's current sync policy revision; ``0`` while it has no policy."""
        read_grant = self._grant_for(
            workspace_id, account_id, control_space_id, KnowledgeFSOperation.GET_SOURCE_SYNC_POLICY, source_id
        )
        return self._policy_revisions.current(grant=read_grant, source_id=source_id)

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
                ImportMarker(
                    kind=kind,
                    workflow_id=workflow.id,
                    sync_policy=RecordedSyncPolicy.of(commit.sync_policy),
                    preview_workflow_id=preview_workflow_id,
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
        pending: ImportMarker,
    ) -> None:
        """Mark the source as syncing with ``pending``, unless it already is."""
        grant = self._grant_for(workspace_id, account_id, control_space_id, KnowledgeFSOperation.GET_SOURCE, source_id)
        state = self._gateway.read_import_state(grant=grant, source_id=source_id)
        if state.pending_import != pending or state.status != KnowledgeFSSourceStatus.SYNCING:
            self._write_state(
                workspace_id,
                account_id,
                control_space_id,
                state.id,
                state.version,
                ImportPending(pending),
                KnowledgeFSSourceStatus.SYNCING,
            )

    def _resume(self, workspace_id: str, account_id: str, control_space_id: str, workflow: SourceWorkflow) -> None:
        source_id = workflow.source_id
        if source_id is None:
            return
        grant = self._grant_for(workspace_id, account_id, control_space_id, KnowledgeFSOperation.GET_SOURCE, source_id)
        state = self._gateway.read_import_state(grant=grant, source_id=source_id)
        last_import = None if state.last_import is None else state.last_import.of_run(workflow.id)
        current_pending = None if state.pending_import is None else state.pending_import.of_run(workflow.id)
        initial_import = None if state.initial_import is None else state.initial_import.of_run(workflow.id)
        marker = _first_marker(None if last_import is None else last_import.marker, current_pending, initial_import)
        if marker is None:
            return
        pending = marker.for_run(workflow.id)
        try:
            if last_import is not None or current_pending != pending or state.status != KnowledgeFSSourceStatus.SYNCING:
                # A merge patch: the finished and first-crawl markers are written as None to remove them.
                # An earlier finishing task may still write its stale marker; the task started
                # below reads the source again and repairs it.
                with suppress(SourceStateConflictError):
                    self._write_state(
                        workspace_id,
                        account_id,
                        control_space_id,
                        state.id,
                        state.version,
                        ImportResumed(pending),
                        KnowledgeFSSourceStatus.SYNCING,
                    )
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
        change: ImportStateChange,
        status: KnowledgeFSSourceStatus,
    ) -> SourceImportState:
        grant = self._grant_for(
            workspace_id, account_id, control_space_id, KnowledgeFSOperation.UPDATE_SOURCE, source_id
        )
        return self._gateway.write_import_state(
            grant=grant, source_id=source_id, expected_version=expected_version, change=change, status=status
        )

    def _get_workflow(self, workspace_id: str, account_id: str, control_space_id: str, run_id: str) -> SourceWorkflow:
        grant = self._grant_for(
            workspace_id, account_id, control_space_id, KnowledgeFSOperation.GET_SOURCE_WORKFLOW, run_id
        )
        return self._gateway.get_workflow(grant=grant, run_id=run_id)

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


def _first_marker(*markers: ImportMarker | None) -> ImportMarker | None:
    """The first of ``markers`` that is set; ``None`` when none is."""
    return next((marker for marker in markers if marker is not None), None)
