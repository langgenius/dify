"""Background checkpoint and reconciliation adapters for knowledge upgrades."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from hashlib import sha256
from typing import Protocol, cast

from pydantic import TypeAdapter

from enums.knowledge import BuiltInField
from enums.knowledge_fs import (
    KnowledgeFSControlSpacePermissionRole,
    KnowledgeFSControlSpaceVisibility,
    KnowledgeFSUpgradeJobStatus,
    KnowledgeFSUpgradeStage,
)
from machinery.context import RequestContext
from services.knowledge.upgrades.contracts import (
    UpgradeDocumentState,
    UpgradeExecution,
    UpgradeSource,
)
from services.knowledge.upgrades.errors import (
    KnowledgeFSUpgradeError,
    KnowledgeFSUpgradeImportPendingError,
    KnowledgeFSUpgradeNotReadyError,
)
from services.knowledge_fs.documents.application import DocumentsService
from services.knowledge_fs.documents.contracts import (
    KnowledgeFSBackgroundTaskOperation,
    KnowledgeFSDeletionCheckpoint,
    KnowledgeFSDeletionRunState,
    KnowledgeFSDeletionTargetType,
    KnowledgeFSMetadataFieldType,
    LogicalDocument,
)
from services.knowledge_fs.errors import (
    KnowledgeFSAccessDeniedError,
    KnowledgeFSProductRemoteError,
    KnowledgeFSProductRequestRejectedError,
    KnowledgeFSRemoteReplyInvalidError,
    KnowledgeFSSpaceNotFoundError,
)
from services.knowledge_fs.model_intent import KnowledgeFSModelIntent, KnowledgeFSRetrievalProfileIntent
from services.knowledge_fs.product_dto import (
    KnowledgeFSExternalAccessPayload,
    KnowledgeFSInitialSourcePayload,
    KnowledgeFSMemberBindingPayload,
    KnowledgeFSSpaceCreatePayload,
    space_creation,
)
from services.knowledge_fs.product_remote import KnowledgeFSProductResourceNotFoundError
from services.knowledge_fs.spaces.application import SpacesService
from services.knowledge_fs.spaces.contracts import KnowledgeFSInitialSourceSubmission
from services.knowledge_fs.spaces.errors import KnowledgeFSInitialSourceNotReadyError
from services.knowledge_fs.uploads.application import UploadsService
from services.knowledge_fs.uploads.contracts import ClaimedDocument, UploadedDocumentFile
from services.knowledge_fs.uploads.errors import UploadSessionRequestInvalidError

_INITIAL_SOURCE_ADAPTER: TypeAdapter[KnowledgeFSInitialSourcePayload] = TypeAdapter(KnowledgeFSInitialSourcePayload)


class UpgradeSourceImporter(Protocol):
    def __call__(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        operation_id: str,
        payload: KnowledgeFSInitialSourcePayload,
        existing_source_id: str | None,
        existing_connection_id: str | None,
    ) -> KnowledgeFSInitialSourceSubmission: ...


class UpgradeAccessWriter(Protocol):
    """Apply only the snapshotted capabilities of a newly provisioned space."""

    def migrate_members(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
        members: Sequence[KnowledgeFSMemberBindingPayload],
        visibility: KnowledgeFSControlSpaceVisibility,
    ) -> None: ...
    def update_external_access(
        self, *, tenant_id: str, actor_account_id: str, control_space_id: str, payload: KnowledgeFSExternalAccessPayload
    ) -> object: ...


class UpgradeDocuments(Protocol):
    def finish_document(self, job: UpgradeExecution, document_id: str, *, logical_document_id: str) -> None: ...
    def record_document_identity(self, job: UpgradeExecution, document_id: str, logical_document_id: str) -> None: ...
    def record_availability(self, job: UpgradeExecution, document_id: str, logical_document_id: str) -> None: ...
    def pending_documents(
        self, job_id: str, *, before_access: bool = False
    ) -> tuple[UpgradeExecution, list[UpgradeDocumentState], dict[str, str | None]] | None: ...


class UpgradeCheckpointStore(UpgradeDocuments, Protocol):
    def initial_import_run(self, job_id: str, source_key: str) -> str | None: ...
    def record_reconcile_wait(self, document_id: str, message: str) -> None: ...
    def active_members(self, tenant_id: str, ids: list[str]) -> set[str]: ...
    def fail(self, *, job_id: str, celery_task_id: str, error: Exception) -> None: ...
    def release_for_dispatch(self, *, job_id: str, celery_task_id: str | None) -> str | None: ...
    def release_for_retry(self, *, job_id: str, celery_task_id: str) -> None: ...
    def mark_running(self, *, job_id: str, celery_task_id: str) -> UpgradeExecution | None: ...
    def record_space(self, job: UpgradeExecution, space_id: str, resolved: dict[str, object]) -> None: ...
    def advance_when_space_is_active(self, job: UpgradeExecution) -> None: ...
    def claim_source(self, job: UpgradeExecution) -> UpgradeSource | None: ...
    def defer_source(self, source_id: str) -> None: ...
    def complete_source(
        self,
        job: UpgradeExecution,
        source_id: str,
        connection_id: str,
        new_source_id: str,
        workflow_id: str | None,
        workflow_error: str | None,
        *,
        import_required: bool,
    ) -> None: ...
    def resolve_notion_credential(self, *, tenant_id: str, legacy_credential_id: str, workspace_id: str) -> str: ...
    def fail_source(self, job: UpgradeExecution, *, source_id: str, error: Exception) -> None: ...
    def claim_document(self, job: UpgradeExecution) -> tuple[str, str | None, str | None] | None: ...
    def source_file(self, job: UpgradeExecution, upload_file_id: str) -> tuple[str, str, str]: ...
    def record_staged(self, document_id: str, staged_upload_id: str) -> None: ...
    def confirm_delivery(
        self,
        job: UpgradeExecution,
        document_id: str,
        upload_file_id: str,
        claimed: ClaimedDocument,
        logical_document_id: str,
    ) -> None: ...
    def fail_document(self, job: UpgradeExecution, *, document_id: str, error: Exception) -> None: ...
    def access_migrated(self, job: UpgradeExecution) -> None: ...
    def finalize(self, job: UpgradeExecution) -> None: ...


class ReconciliationStore(UpgradeDocuments, Protocol):
    def claim_deliveries(self, *, job_id: str | None = None, limit: int = 100) -> list[tuple[str, str, str]]: ...
    def start_delivery(self, *, job_id: str, task_id: str) -> bool: ...
    def finish_delivery(self, *, job_id: str, task_id: str) -> None: ...
    def record_reconcile_wait(self, document_id: str, message: str) -> None: ...


class KnowledgeFSUpgradeRunner:
    """Execute one durable stage or item per dedicated-worker delivery."""

    def __init__(
        self,
        store: UpgradeCheckpointStore,
        *,
        uploads: UploadsService,
        documents: DocumentsService,
        spaces: SpacesService,
        import_source: UpgradeSourceImporter,
        import_state: Callable[[RequestContext, str, str], str],
        access: Callable[[], UpgradeAccessWriter],
        read_upload: Callable[[str], object],
        resolve_snapshot: Callable[[str, Mapping[str, object]], dict[str, object]],
    ) -> None:
        self._store = store
        self._uploads = uploads
        self._documents = documents
        self._spaces = spaces
        self._import_source = import_source
        self._import_state = import_state
        self._access = access
        self._read_upload = read_upload
        self._resolve_snapshot = resolve_snapshot

    def run_next(self, *, job_id: str, celery_task_id: str) -> bool | None:
        """Return True for another checkpoint, False for reconciliation, or None for an obsolete delivery."""
        job = self._store.mark_running(job_id=job_id, celery_task_id=celery_task_id)
        if job is None:
            # Superseded/terminal delivery: do not dispatch follow-up work.
            return None
        if job.status is KnowledgeFSUpgradeJobStatus.SUCCEEDED:
            return False
        if job.stage in {
            KnowledgeFSUpgradeStage.VALIDATING,
            KnowledgeFSUpgradeStage.CREATING_SOURCES,
            KnowledgeFSUpgradeStage.SUBMITTING_DOCUMENTS,
        }:
            self._require_maintainer(job)
        if job.stage is KnowledgeFSUpgradeStage.VALIDATING:
            self._create_space(job)
            raise KnowledgeFSUpgradeNotReadyError("KnowledgeFS Space provisioning is pending")
        if job.stage is KnowledgeFSUpgradeStage.WAITING_FOR_SPACE:
            self._store.advance_when_space_is_active(job)
            return True
        if job.stage is KnowledgeFSUpgradeStage.CREATING_SOURCES:
            return self._create_next_source(job)
        if job.stage is KnowledgeFSUpgradeStage.SUBMITTING_DOCUMENTS:
            return self._submit_next_document(job)
        if job.stage is KnowledgeFSUpgradeStage.MIGRATING_ACCESS:
            self._migrate_access(job)
            return True
        if job.stage is KnowledgeFSUpgradeStage.FINALIZING:
            self._store.finalize(job)
            return False
        return False

    def fail(self, *, job_id: str, celery_task_id: str, error: Exception) -> None:
        self._store.fail(job_id=job_id, celery_task_id=celery_task_id, error=_recorded_failure(error))

    def release_for_dispatch(self, *, job_id: str, celery_task_id: str | None) -> str | None:
        return self._store.release_for_dispatch(job_id=job_id, celery_task_id=celery_task_id)

    def release_for_retry(self, *, job_id: str, celery_task_id: str) -> None:
        self._store.release_for_retry(job_id=job_id, celery_task_id=celery_task_id)

    def _create_space(self, job: UpgradeExecution) -> None:
        resolved = job.resolved_configuration or self._resolve_snapshot(job.tenant_id, job.config_snapshot)
        response = self._spaces.create_space(
            workspace_id=job.tenant_id,
            account_id=job.owner_account_id,
            creation=space_creation(
                KnowledgeFSSpaceCreatePayload(
                    name=str(job.config_snapshot["name"])[:40],
                    slug=f"legacy-{job.old_dataset_id[:12]}-{job.id[:8]}",
                    description=str(job.config_snapshot.get("description") or "")[:2000] or None,
                    icon=cast(str | None, job.config_snapshot.get("icon")),
                    visibility=KnowledgeFSControlSpaceVisibility.ONLY_ME,
                    embedding=KnowledgeFSModelIntent.model_validate(resolved["embedding"]),
                    retrieval=KnowledgeFSRetrievalProfileIntent.model_validate(resolved["retrieval"]),
                    idempotency_key=f"upgrade:{job.id}:space",
                ),
                upgrade_job_id=job.id,
            ),
        )
        self._store.record_space(job, response.control_space_id, resolved)

    def _create_next_source(self, job: UpgradeExecution) -> bool:
        source = self._store.claim_source(job)
        if source is None:
            return True
        source_id = source.id
        try:
            payload = self._resolve_initial_source_payload(job, source.payload)
            result = self._import_source(
                existing_source_id=source.source_id,
                existing_connection_id=source.connection_id,
                tenant_id=job.tenant_id,
                account_id=job.owner_account_id,
                control_space_id=_required_space_id(job),
                operation_id=f"upgrade:{job.id}:{source_id}",
                payload=payload,
            )
        except KnowledgeFSUpgradeNotReadyError:
            raise
        except Exception as error:
            if isinstance(error, KnowledgeFSInitialSourceNotReadyError):
                self._store.defer_source(source_id)
                raise KnowledgeFSUpgradeNotReadyError(str(error)) from error
            self._store.fail_source(job, source_id=source_id, error=_recorded_failure(error))
            raise
        self._store.complete_source(
            job,
            source_id,
            result.connection_id,
            result.source_id,
            result.workflow_id,
            result.workflow_error,
            import_required=source.requires_import,
        )
        if source.requires_import and result.workflow_id is None:
            raise KnowledgeFSUpgradeError("First import was not submitted. Retry the upgrade to resume this source.")
        return True

    def _resolve_initial_source_payload(
        self, job: UpgradeExecution, payload_snapshot: dict[str, object]
    ) -> KnowledgeFSInitialSourcePayload:
        payload = dict(payload_snapshot)
        legacy_credential_id = payload.pop("legacy_credential_id", None)
        workspace_id = payload.pop("legacy_workspace_id", None)
        if payload.get("kind") == "online_document":
            payload["credential_id"] = self._store.resolve_notion_credential(
                tenant_id=job.tenant_id,
                legacy_credential_id=str(legacy_credential_id or ""),
                workspace_id=str(workspace_id or ""),
            )
        return _INITIAL_SOURCE_ADAPTER.validate_python(payload)

    def _submit_next_document(self, job: UpgradeExecution) -> bool:
        item = self._store.claim_document(job)
        if item is None:
            return True
        document_id, upload_file_id, staged_upload_id = item
        if not upload_file_id:
            error = KnowledgeFSUpgradeError("Legacy upload document has no source file reference")
            self._store.fail_document(job, document_id=document_id, error=_recorded_failure(error))
            raise error
        try:
            if staged_upload_id is None:
                storage_key, file_name, content_type = self._store.source_file(job, upload_file_id)
                body = self._read_upload(storage_key)
                if not isinstance(body, bytes):
                    raise KnowledgeFSUpgradeError("Legacy source file returned an invalid body")
                staged_upload = self._uploads.stage(
                    context=_owner_context(job),
                    file=UploadedDocumentFile(filename=file_name, content_type=content_type, body=body),
                )
                staged_upload_id = staged_upload.id
                self._store.record_staged(document_id, staged_upload_id)
            claimed = self._uploads.claim(
                context=_owner_context(job), control_space_id=_required_space_id(job), upload_id=staged_upload_id
            )
            # Completion creates a candidate revision before compilation starts. Persist its
            # stable logical identity now, including for documents that never become active.
            logical_document_id = _resolve_uploaded_document_id(job, self._documents, claimed.document_asset_id)
        except Exception as error:
            self._store.fail_document(job, document_id=document_id, error=_recorded_failure(error))
            raise
        self._store.confirm_delivery(job, document_id, upload_file_id, claimed, logical_document_id)
        return True

    def _require_maintainer(self, job: UpgradeExecution, members: Sequence[str] = ()) -> set[str]:
        active = self._store.active_members(job.tenant_id, [job.owner_account_id, *members])
        if job.owner_account_id not in active:
            raise KnowledgeFSUpgradeError("Dataset maintainer is not an active account")
        return active

    def _wait_for_disabled_document(self, job: UpgradeExecution, document: UpgradeDocumentState) -> None:
        """Keep sharing closed until the target exists. Never resubmit an already handed-off source."""
        if document.source_key and not document.new_logical_document_id:
            run = self._store.initial_import_run(job.id, document.source_key)
            try:
                state = self._import_state(_owner_context(job), _required_space_id(job), run) if run else "missing"
            except KnowledgeFSProductResourceNotFoundError:
                state = "missing"
            if state in {"failed", "canceled", "cancelled", "missing"} or (
                state == "completed" and document.state_reconcile_attempt_count >= 3
            ):
                raise KnowledgeFSUpgradeError(
                    f"Source import {run or document.source_key} is {state} without disabled document "
                    f"{document.old_document_id}. Repair the import in KnowledgeFS, then retry the upgrade."
                )
            if state == "completed":
                self._store.record_reconcile_wait(document.id, "Waiting for imported document visibility")
            raise KnowledgeFSUpgradeImportPendingError(f"Waiting for source import {run} before sharing")
        raise KnowledgeFSUpgradeNotReadyError("Waiting for the disabled document before sharing")

    def _migrate_access(self, job: UpgradeExecution) -> None:
        """Copy access policy from a snapshotted job into its existing new space.

        The job must have a persisted control space and valid access snapshots.
        On success, members, visibility, channel switches, and tags are copied
        and the job advances to finalizing. App bindings remain unchanged.
        If a write fails, the stage does not advance; earlier writes may remain.
        """
        control_space_id = _required_space_id(job)
        member_ids = cast(list[str], job.permission_snapshot.get("member_account_ids", []))
        active = self._require_maintainer(job, member_ids)
        pending = self._store.pending_documents(job.id, before_access=True)
        if pending is None:
            raise KnowledgeFSUpgradeError("Upgrade is no longer migrating access")
        _, documents, sources = pending
        disabled = [doc for doc in documents if not doc.desired_enabled and doc.availability_reconciled_at is None]
        if disabled:
            try:
                lookup = _target_lookup(job, self._documents, sources)
                for document in disabled:
                    target = lookup(document) or _resolve_document(job, document, self._documents, self._store)
                    if target is None:
                        if not _finish_deleted_document(job, document, self._documents, self._store):
                            self._wait_for_disabled_document(job, document)
                    else:
                        _restore_availability(job, document, target, self._documents, self._store, before_access=True)
            except KnowledgeFSProductRequestRejectedError as error:
                if error.status_code not in {409, 429, 503, 504}:
                    raise
                raise KnowledgeFSUpgradeNotReadyError("Retrying document availability before sharing") from error
            except KnowledgeFSProductRemoteError as error:
                raise KnowledgeFSUpgradeNotReadyError("Waiting for KnowledgeFS before sharing") from error
        access = self._access()
        _migrate_metadata_fields(job, self._documents)
        members = [
            KnowledgeFSMemberBindingPayload(
                account_id=str(account_id),
                role=KnowledgeFSControlSpacePermissionRole.VIEWER,
            )
            for account_id in member_ids
            if account_id in active and account_id != job.owner_account_id
        ]
        visibility = KnowledgeFSControlSpaceVisibility(str(job.permission_snapshot["visibility"]))
        access.migrate_members(
            tenant_id=job.tenant_id,
            actor_account_id=job.owner_account_id,
            control_space_id=control_space_id,
            members=members,
            visibility=visibility,
        )
        has_agent = any(binding["caller_kind"] == "agent" for binding in job.app_binding_snapshot)
        has_workflow = any(binding["caller_kind"] == "workflow" for binding in job.app_binding_snapshot)
        access.update_external_access(
            tenant_id=job.tenant_id,
            actor_account_id=job.owner_account_id,
            control_space_id=control_space_id,
            payload=KnowledgeFSExternalAccessPayload(
                service_api_enabled=bool(job.config_snapshot.get("enable_api")),
                agent_enabled=has_agent,
                workflow_enabled=has_workflow,
                mcp_enabled=False,
            ),
        )
        self._spaces.replace_tags(
            workspace_id=job.tenant_id,
            account_id=job.owner_account_id,
            control_space_id=control_space_id,
            tag_ids=tuple(job.tag_ids_snapshot),
        )
        self._store.access_migrated(job)


class KnowledgeFSUpgradeDocumentReconciler:
    """Apply snapshot metadata and availability after new logical documents appear.

    This is deliberately separate from parent-job success: KnowledgeFS owns parsing and
    indexing task outcomes. Capability issuance blocks retrieval until disabled documents
    have their availability restored; metadata failures cannot delay that checkpoint.
    """

    def __init__(self, store: ReconciliationStore) -> None:
        self._store = store

    def claim_deliveries(self, *, job_id: str | None = None, limit: int = 100) -> list[tuple[str, str, str]]:
        return self._store.claim_deliveries(job_id=job_id, limit=limit)

    def start_delivery(self, *, job_id: str, task_id: str) -> bool:
        return self._store.start_delivery(job_id=job_id, task_id=task_id)

    def finish_delivery(self, *, job_id: str, task_id: str) -> None:
        self._store.finish_delivery(job_id=job_id, task_id=task_id)

    def reconcile(self, *, job_id: str, knowledge_documents: DocumentsService) -> int:
        """Bring each finished document of a succeeded job to its snapshot state through ``knowledge_documents``.

        Returns how many documents are still waiting; each one keeps its error for the next delivery.
        """
        pending = self._store.pending_documents(job_id)
        if pending is None:
            return 0
        job, documents, sources = pending
        if not documents:
            return 0
        lookup = _target_lookup(job, knowledge_documents, sources)
        remaining = 0
        for document in documents:
            try:
                logical_document = lookup(document)
                if logical_document is None:
                    logical_document = _resolve_document(job, document, knowledge_documents, self._store)
                if logical_document is None:
                    if _finish_deleted_document(job, document, knowledge_documents, self._store):
                        continue
                    raise KnowledgeFSUpgradeNotReadyError("The new logical document is not visible yet")
                # Keep the identity even if availability/metadata fails or the document is
                # deleted before the next delivery. A missing active revision is not absence.
                self._store.record_document_identity(job, document.id, logical_document.id)
                current = _restore_availability(
                    job, document, logical_document, knowledge_documents, self._store, before_access=False
                )
                metadata_patch = _upgrade_metadata_patch(job, document, current.user_metadata)
                if metadata_patch:
                    current = knowledge_documents.update_document_metadata(
                        context=_owner_context(job),
                        control_space_id=_required_space_id(job),
                        document_id=current.id,
                        expected_row_version=current.row_version,
                        patch=metadata_patch,
                    )
            except Exception as error:
                self._store.record_reconcile_wait(document.id, str(error))
                remaining += 1
                continue
            self._store.finish_document(job, document.id, logical_document_id=current.id)
        return remaining


def _restore_availability(
    job: UpgradeExecution,
    document: UpgradeDocumentState,
    target: LogicalDocument,
    documents: DocumentsService,
    store: UpgradeDocuments,
    *,
    before_access: bool,
) -> LogicalDocument:
    """Never replay a confirmed disable. After sharing, only claim an untouched initial document."""
    if document.availability_reconciled_at is not None:
        return target
    if not document.desired_enabled and target.enabled:
        if not before_access and target.disabled_at is not None:
            # Legacy jobs had no checkpoint. A recorded disable followed by an enable is a later user decision.
            store.record_availability(job, document.id, target.id)
            return target
        if not before_access and (target.row_version != 1 or target.user_metadata):
            raise KnowledgeFSUpgradeNotReadyError("Document disable was not confirmed")
        updated = documents.update_logical_document_availability(
            context=_owner_context(job),
            control_space_id=_required_space_id(job),
            document_id=target.id,
            enabled=False,
            expected_row_version=target.row_version,
        )
        if updated.id != target.id or updated.knowledge_space_id != target.knowledge_space_id or updated.enabled:
            raise KnowledgeFSUpgradeNotReadyError("Document disable was not confirmed")
        target = updated
    store.record_availability(job, document.id, target.id)
    return target


def _finish_deleted_document(
    job: UpgradeExecution, document: UpgradeDocumentState, documents: DocumentsService, store: UpgradeDocuments
) -> bool:
    logical_id = document.new_logical_document_id
    if not logical_id or not _upgrade_document_deletion_completed(job, documents, logical_id):
        return False
    store.finish_document(job, document.id, logical_document_id=logical_id)
    return True


def _resolve_document(
    job: UpgradeExecution, document: UpgradeDocumentState, documents: DocumentsService, store: UpgradeDocuments
) -> LogicalDocument | None:
    try:
        if document.new_logical_document_id is None and document.new_document_asset_id:
            logical_document_id = _resolve_uploaded_document_id(job, documents, document.new_document_asset_id)
            document.new_logical_document_id = logical_document_id
            store.record_document_identity(job, document.id, logical_document_id)
        if document.new_logical_document_id:
            return documents.get_logical_document(
                context=_owner_context(job),
                control_space_id=_required_space_id(job),
                document_id=document.new_logical_document_id,
            )
    except KnowledgeFSProductResourceNotFoundError:
        # 404 alone is not proof of deletion. Only a completed durable deletion
        # receipt for the known logical identity may release the retrieval gate.
        return None
    return None


_WRAPPING_ERRORS = (
    KnowledgeFSSpaceNotFoundError,
    KnowledgeFSAccessDeniedError,
    KnowledgeFSRemoteReplyInvalidError,
    UploadSessionRequestInvalidError,
)


def _recorded_failure(error: Exception) -> Exception:
    """The error an upgrade job, source or document records when it fails.

    Space access reports a knowledge base it cannot find or may not use with its own errors,
    raised from the capability broker's error, and the capability gateways report a reply or a
    request KnowledgeFS cannot read with their own errors, raised from the validation error.
    Upgrade records keep the wrapped error, so the code and message users see on a failed upgrade
    stay what they were before. Any other error is recorded as raised.
    """
    cause = error.__cause__
    if isinstance(error, _WRAPPING_ERRORS) and isinstance(cause, Exception):
        return cause
    return error


def _owner_context(job: UpgradeExecution) -> RequestContext:
    """The job owner acting in the job's workspace: every KnowledgeFS call of an upgrade runs as them."""
    return RequestContext(
        request_id="", trace_id=None, account_id=job.owner_account_id, active_workspace_id=job.tenant_id
    )


def _resolve_uploaded_document_id(job: UpgradeExecution, documents: DocumentsService, asset_id: str) -> str:
    asset = documents.get_document(
        context=_owner_context(job), control_space_id=_required_space_id(job), document_id=asset_id
    )
    reference = documents.resolve_document_reference(
        context=_owner_context(job),
        control_space_id=_required_space_id(job),
        document_asset_id=asset_id,
        document_asset_version=asset.version,
    )
    return reference.document_id


def _upgrade_document_deletion_completed(
    job: UpgradeExecution, documents: DocumentsService, logical_document_id: str
) -> bool:
    """Require durable deletion evidence, never infer deletion from a filtered list or 404."""
    cursor = None
    while True:
        page = documents.list_background_tasks(
            context=_owner_context(job),
            control_space_id=_required_space_id(job),
            cursor=cursor,
            limit=100,
            task_ids=None,
        )
        for task in page.data:
            if (
                task.operation != KnowledgeFSBackgroundTaskOperation.DOCUMENT_DELETE
                or task.document_id != logical_document_id
            ):
                continue
            receipt = documents.get_deletion_job(
                context=_owner_context(job), control_space_id=_required_space_id(job), job_id=task.id
            )
            if (
                receipt.knowledge_space_id == task.knowledge_space_id
                and receipt.target_type == KnowledgeFSDeletionTargetType.LOGICAL_DOCUMENT
                and receipt.target_id == logical_document_id
                and receipt.run_state == KnowledgeFSDeletionRunState.COMPLETED
                and receipt.checkpoint == KnowledgeFSDeletionCheckpoint.COMPLETED
            ):
                return True
        cursor = page.next_cursor
        if cursor is None:
            return False


def _upgrade_metadata_patch(
    job: UpgradeExecution, document: UpgradeDocumentState, user_metadata: Mapping[str, object]
) -> dict[str, object]:
    """Only migrate declared custom fields; KnowledgeFS owns its own system metadata.

    Classic time fields store UTC epoch seconds, whereas KnowledgeFS custom time
    fields require ISO timestamps. Convert on delivery so old snapshots recover too.
    """
    fields = cast(list[dict[str, str]], job.config_snapshot.get("metadata_fields") or [])
    patch: dict[str, object] = {}
    for field in fields:
        name = field["name"]
        if name in user_metadata or name in BuiltInField or name not in document.metadata_snapshot:
            continue
        value = document.metadata_snapshot[name]
        if field["type"] == "time" and value is not None:
            try:
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    raise ValueError("Classic time metadata must contain UTC epoch seconds")
                value = datetime.fromtimestamp(value, UTC).isoformat().replace("+00:00", "Z")
            except (ValueError, OverflowError, OSError) as error:
                raise KnowledgeFSUpgradeError(f"Metadata field {name!r} has an invalid time value") from error
        patch[name] = value
    return patch


def _migrate_metadata_fields(job: UpgradeExecution, documents: DocumentsService) -> None:
    expected_fields = cast(list[dict[str, str]], job.config_snapshot.get("metadata_fields") or [])
    if not expected_fields:
        return
    existing_by_name: dict[str, str] = {}
    cursor = None
    while True:
        page = documents.list_metadata_fields(
            context=_owner_context(job),
            control_space_id=_required_space_id(job),
            cursor=cursor,
            limit=100,
        )
        existing_by_name.update({field.name: field.type for field in page.data})
        cursor = page.next_cursor
        if cursor is None:
            break
    for field in expected_fields:
        name = str(field["name"])
        field_type = str(field["type"])
        existing_type = existing_by_name.get(name)
        if existing_type is not None:
            if existing_type != field_type:
                raise KnowledgeFSUpgradeError(f"Metadata field {name!r} has an incompatible type")
            continue
        documents.create_metadata_field(
            context=_owner_context(job),
            control_space_id=_required_space_id(job),
            name=name,
            field_type=KnowledgeFSMetadataFieldType(field_type),
        )
        existing_by_name[name] = field_type


def _target_lookup(
    job: UpgradeExecution, knowledge_documents: DocumentsService, sources: dict[str, str | None]
) -> Callable[[UpgradeDocumentState], LogicalDocument | None]:
    logical_documents = _list_all_logical_documents(job, knowledge_documents)
    by_document_id = {document.id: document for document in logical_documents}
    by_asset_id = {
        logical_document.active.document_asset_id: logical_document
        for logical_document in logical_documents
        if logical_document.active is not None
    }
    # Keyed as looked up below: a document whose source is unknown looks up a ``None`` source.
    by_source_item: dict[tuple[str | None, str], LogicalDocument] = {
        (logical_document.source_id, logical_document.provider_item_id): logical_document
        for logical_document in logical_documents
        if logical_document.source_id and logical_document.provider_item_id
    }

    def lookup(document: UpgradeDocumentState) -> LogicalDocument | None:
        if document.new_logical_document_id:
            return by_document_id.get(document.new_logical_document_id)
        if document.new_document_asset_id:
            return by_asset_id.get(document.new_document_asset_id)
        if document.source_key:
            return by_source_item.get((sources.get(document.source_key), _expected_provider_item_id(document)))
        return None

    return lookup


def _list_all_logical_documents(job: UpgradeExecution, documents: DocumentsService) -> list[LogicalDocument]:
    listed: list[LogicalDocument] = []
    cursor = None
    while True:
        page = documents.list_logical_documents(
            context=_owner_context(job),
            control_space_id=_required_space_id(job),
            cursor=cursor,
            limit=50,
            query=None,
            status=None,
        )
        listed.extend(page.data)
        cursor = page.next_cursor
        if cursor is None:
            return listed


def _expected_provider_item_id(document: UpgradeDocumentState) -> str:
    info = document.data_source_info
    if document.data_source_type == "notion_import":
        workspace_id = str(info.get("notion_workspace_id") or info.get("workspace_id") or "")
        page_id = str(info.get("notion_page_id") or "")
        return json.dumps([workspace_id, page_id], separators=(",", ":"))
    if document.data_source_type == "website_crawl":
        return sha256(str(info.get("url") or "").encode()).hexdigest()
    raise KnowledgeFSUpgradeError(f"Document {document.old_document_id} has no provider item identity")


def _required_space_id(job: UpgradeExecution) -> str:
    if job.new_control_space_id is None:
        raise KnowledgeFSUpgradeError("Upgrade Space reference is missing")
    return job.new_control_space_id
