"""Transactional operations of the upgrade repository, grouped by worker checkpoint."""

from __future__ import annotations

import uuid
from datetime import timedelta

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from enums.knowledge_fs import KnowledgeFSUpgradeJobStatus, KnowledgeFSUpgradeStage
from libs.datetime_utils import naive_utc_now
from models import Account, AccountStatus, TenantAccountJoin
from models.knowledge_fs import (
    KnowledgeFSControlSpace,
    KnowledgeFSControlSpaceState,
    KnowledgeFSUpgradeDocument,
    KnowledgeFSUpgradeFileLease,
    KnowledgeFSUpgradeFileLeaseStatus,
    KnowledgeFSUpgradeItemStatus,
    KnowledgeFSUpgradeJob,
    KnowledgeFSUpgradeSource,
)
from models.model import UploadFile
from models.oauth import DatasourceProvider
from repositories.knowledge.upgrades.file_leases import release_upgrade_file_lease
from services.knowledge.upgrades.contracts import (
    ACTIVE_JOB_STATUSES,
    FILE_LEASE_TTL,
    UPGRADE_DELIVERY_TIMEOUT,
    ResolvedConfiguration,
    UpgradeDocumentState,
    UpgradeExecution,
    UpgradeSource,
    source_snapshot_adapter,
)
from services.knowledge.upgrades.errors import (
    KnowledgeFSUpgradeBusyError,
    KnowledgeFSUpgradeError,
    KnowledgeFSUpgradeNotFoundError,
    KnowledgeFSUpgradeNotReadyError,
)
from services.knowledge_fs.uploads.contracts import ClaimedDocument


def active_workspace_accounts(tenant_id: str) -> sa.Select[tuple[str]]:
    return (
        sa.select(Account.id)
        .join(TenantAccountJoin, TenantAccountJoin.account_id == Account.id)
        .where(TenantAccountJoin.tenant_id == tenant_id, Account.status == AccountStatus.ACTIVE)
    )


class UpgradeCheckpoints:
    """Persist worker checkpoints with the same session factory as create, retry and dispatch."""

    def __init__(self, session_maker: sessionmaker[Session]) -> None:
        self._session_maker = session_maker

    def fail(self, *, job_id: str, celery_task_id: str, error: Exception) -> None:
        with self._session_maker.begin() as session:
            job = session.get(KnowledgeFSUpgradeJob, job_id, with_for_update=True)
            if (
                job is None
                or job.status is not KnowledgeFSUpgradeJobStatus.RUNNING
                or job.celery_task_id != celery_task_id
            ):
                return
            self._mark_failed(job, error)

    @staticmethod
    def _mark_failed(job: KnowledgeFSUpgradeJob, error: Exception) -> None:
        job.status = KnowledgeFSUpgradeJobStatus.FAILED
        job.last_error_code = type(error).__name__[:128]
        job.last_error_message = str(error)[:4000]
        job.completed_at = naive_utc_now()

    @staticmethod
    def _lock_execution(session: Session, execution: UpgradeExecution) -> KnowledgeFSUpgradeJob:
        job = session.get_one(KnowledgeFSUpgradeJob, execution.id, with_for_update=True)
        if job.celery_task_id != execution.celery_task_id or job.status != KnowledgeFSUpgradeJobStatus.RUNNING:
            raise KnowledgeFSUpgradeBusyError("Upgrade delivery no longer owns this checkpoint")
        return job

    def release_for_dispatch(self, *, job_id: str, celery_task_id: str | None) -> str | None:
        """Return a committed checkpoint to an unclaimed QUEUED state before the next delivery.

        Dispatch then goes through the same claim/release path as console enqueues, so a broker
        failure leaves a job that ``retry`` and ``claim_enqueue`` can recover instead of a RUNNING
        job with no delivery. Returns the tenant id, or None when the job moved on meanwhile.
        """
        with self._session_maker.begin() as session:
            job = session.get(KnowledgeFSUpgradeJob, job_id, with_for_update=True)
            if (
                job is None
                or job.status is not KnowledgeFSUpgradeJobStatus.RUNNING
                or job.celery_task_id != celery_task_id
            ):
                return None
            job.status = KnowledgeFSUpgradeJobStatus.QUEUED
            job.celery_task_id = None
            return job.tenant_id

    def release_for_retry(self, *, job_id: str, celery_task_id: str) -> None:
        with self._session_maker.begin() as session:
            job = session.get(KnowledgeFSUpgradeJob, job_id, with_for_update=True)
            if (
                job is not None
                and job.status is KnowledgeFSUpgradeJobStatus.RUNNING
                and job.celery_task_id == celery_task_id
            ):
                job.status = KnowledgeFSUpgradeJobStatus.QUEUED
                job.updated_at = naive_utc_now()

    def mark_running(self, *, job_id: str, celery_task_id: str) -> UpgradeExecution | None:
        with self._session_maker(expire_on_commit=False) as session, session.begin():
            job = session.get(KnowledgeFSUpgradeJob, job_id, with_for_update=True)
            now = naive_utc_now()
            lease_expires_at = now + FILE_LEASE_TTL
            if job is None:
                raise KnowledgeFSUpgradeNotFoundError("Upgrade job was not found")
            if job.celery_task_id != celery_task_id:
                return None
            if job.status is KnowledgeFSUpgradeJobStatus.SUCCEEDED:
                return UpgradeExecution.model_validate(job)
            if job.status not in ACTIVE_JOB_STATUSES:
                return None
            if job.status is KnowledgeFSUpgradeJobStatus.RUNNING and job.updated_at > now - UPGRADE_DELIVERY_TIMEOUT:
                raise KnowledgeFSUpgradeBusyError("Upgrade checkpoint is still owned by another delivery")
            job.status = KnowledgeFSUpgradeJobStatus.RUNNING
            job.updated_at = now
            job.attempt_count += 1
            job.celery_task_id = celery_task_id
            session.execute(
                sa.update(KnowledgeFSUpgradeFileLease)
                .where(
                    KnowledgeFSUpgradeFileLease.job_id == job_id,
                    KnowledgeFSUpgradeFileLease.status == KnowledgeFSUpgradeFileLeaseStatus.ACTIVE,
                )
                .values(expires_at=lease_expires_at)
            )
            return UpgradeExecution.model_validate(job)

    def record_space(self, job: UpgradeExecution, space_id: str, resolved: ResolvedConfiguration) -> None:
        with self._session_maker.begin() as session:
            persisted = session.get(KnowledgeFSUpgradeJob, job.id)
            if persisted is None:
                raise KnowledgeFSUpgradeNotFoundError("Upgrade job disappeared")
            persisted.new_control_space_id = space_id
            if persisted.resolved_configuration is None:
                persisted.resolved_configuration = resolved.model_dump(mode="json", by_alias=True)
            persisted.stage = KnowledgeFSUpgradeStage.WAITING_FOR_SPACE

    def advance_when_space_is_active(self, job: UpgradeExecution) -> None:
        if job.new_control_space_id is None:
            raise KnowledgeFSUpgradeError("Upgrade Space reference is missing")
        with self._session_maker.begin() as session:
            control_space = session.scalar(
                sa.select(KnowledgeFSControlSpace).where(
                    KnowledgeFSControlSpace.id == job.new_control_space_id,
                    KnowledgeFSControlSpace.tenant_id == job.tenant_id,
                )
            )
            if control_space is None:
                raise KnowledgeFSUpgradeError("Upgrade Space was not found")
            if control_space.state is KnowledgeFSControlSpaceState.PROVISIONING:
                raise KnowledgeFSUpgradeNotReadyError("KnowledgeFS Space provisioning is pending")
            if control_space.state is not KnowledgeFSControlSpaceState.ACTIVE:
                raise KnowledgeFSUpgradeError(f"KnowledgeFS Space provisioning failed in {control_space.state.value}")
            persisted = session.get(KnowledgeFSUpgradeJob, job.id)
            assert persisted is not None
            persisted.stage = (
                KnowledgeFSUpgradeStage.CREATING_SOURCES
                if persisted.total_sources
                else KnowledgeFSUpgradeStage.SUBMITTING_DOCUMENTS
            )

    @staticmethod
    def _requires_import(job_id: str, source_key: str) -> sa.sql.expression.Exists:
        return sa.exists().where(
            KnowledgeFSUpgradeDocument.job_id == job_id,
            KnowledgeFSUpgradeDocument.source_key == source_key,
            KnowledgeFSUpgradeDocument.desired_enabled.is_(False),
            KnowledgeFSUpgradeDocument.availability_reconciled_at.is_(None),
        )

    def claim_source(self, job: UpgradeExecution) -> UpgradeSource | None:
        with self._session_maker.begin() as session:
            persisted = self._lock_execution(session, job)
            source = session.scalar(
                sa.select(KnowledgeFSUpgradeSource)
                .where(
                    KnowledgeFSUpgradeSource.job_id == job.id,
                    KnowledgeFSUpgradeSource.status != KnowledgeFSUpgradeItemStatus.SUCCEEDED,
                )
                .order_by(KnowledgeFSUpgradeSource.id)
                .with_for_update()
                .limit(1)
            )
            if source is not None and source.status == KnowledgeFSUpgradeItemStatus.FAILED:
                raise KnowledgeFSUpgradeError(source.last_error_message or "Retry the failed source handoff")
            if source is None:
                persisted.stage = KnowledgeFSUpgradeStage.SUBMITTING_DOCUMENTS
                return None
            source.status = KnowledgeFSUpgradeItemStatus.PROCESSING
            requires_import = session.scalar(sa.select(self._requires_import(job.id, source.source_key)))
            return UpgradeSource(
                source.id,
                source_snapshot_adapter.validate_python(source.payload_snapshot),
                source.new_source_id,
                source.new_connection_id,
                bool(requires_import),
            )

    def initial_import_run(self, job_id: str, source_key: str) -> str | None:
        """Look up the handed-off import for this job without reclaiming the source."""
        with self._session_maker() as session:
            return session.scalar(
                sa.select(KnowledgeFSUpgradeSource.initial_sync_task_id).where(
                    KnowledgeFSUpgradeSource.job_id == job_id,
                    KnowledgeFSUpgradeSource.source_key == source_key,
                )
            )

    def defer_source(self, source_id: str) -> None:
        with self._session_maker.begin() as session:
            persisted_source = session.get(KnowledgeFSUpgradeSource, source_id)
            if persisted_source is not None:
                persisted_source.status = KnowledgeFSUpgradeItemStatus.PENDING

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
    ) -> None:
        with self._session_maker.begin() as session:
            persisted_job = self._lock_execution(session, job)
            persisted_source = session.get_one(KnowledgeFSUpgradeSource, source_id, with_for_update=True)
            if persisted_source.status is KnowledgeFSUpgradeItemStatus.SUCCEEDED:
                return
            persisted_source.new_connection_id = connection_id
            persisted_source.new_source_id = new_source_id
            persisted_source.initial_sync_task_id = workflow_id
            persisted_source.last_error_code = workflow_error
            persisted_source.last_error_message = None
            if import_required and workflow_id is None:
                persisted_source.status = KnowledgeFSUpgradeItemStatus.FAILED
                persisted_source.last_error_message = "Retry the upgrade to submit the first import"
                self._mark_failed(persisted_job, KnowledgeFSUpgradeError(persisted_source.last_error_message))
                return
            persisted_source.status = KnowledgeFSUpgradeItemStatus.SUCCEEDED
            if workflow_error:
                persisted_source.last_error_message = "The Source exists; retry its first import in KnowledgeFS"
            source_documents = list(
                session.scalars(
                    sa.select(KnowledgeFSUpgradeDocument).where(
                        KnowledgeFSUpgradeDocument.job_id == job.id,
                        KnowledgeFSUpgradeDocument.source_key == persisted_source.source_key,
                    )
                )
            )
            for document in source_documents:
                if document.status is not KnowledgeFSUpgradeItemStatus.SUCCEEDED:
                    document.status = KnowledgeFSUpgradeItemStatus.SUCCEEDED
                    persisted_job.completed_documents += 1
            persisted_job.completed_sources += 1

    def resolve_notion_credential(self, *, tenant_id: str, legacy_credential_id: str, workspace_id: str) -> str:
        with self._session_maker() as session:
            direct = session.scalar(
                sa.select(DatasourceProvider).where(
                    DatasourceProvider.id == legacy_credential_id,
                    DatasourceProvider.tenant_id == tenant_id,
                    DatasourceProvider.plugin_id == "langgenius/notion_datasource",
                    DatasourceProvider.provider == "notion_datasource",
                )
            )
            if direct is not None:
                return direct.id
            candidates = list(
                session.scalars(
                    sa.select(DatasourceProvider)
                    .where(
                        DatasourceProvider.tenant_id == tenant_id,
                        DatasourceProvider.plugin_id == "langgenius/notion_datasource",
                        DatasourceProvider.provider == "notion_datasource",
                    )
                    .order_by(DatasourceProvider.is_default.desc(), DatasourceProvider.created_at)
                )
            )
            for candidate in candidates:
                if str(candidate.encrypted_credentials.get("workspace_id") or "") == workspace_id:
                    return candidate.id
            if len(candidates) == 1:
                return candidates[0].id
        raise KnowledgeFSUpgradeError("A matching Notion datasource credential is unavailable")

    def fail_source(self, job: UpgradeExecution, *, source_id: str, error: Exception) -> None:
        self._fail_item(job, KnowledgeFSUpgradeSource, source_id, error)

    def fail_document(self, job: UpgradeExecution, *, document_id: str, error: Exception) -> None:
        self._fail_item(job, KnowledgeFSUpgradeDocument, document_id, error)

    def _fail_item(
        self,
        job: UpgradeExecution,
        model: type[KnowledgeFSUpgradeDocument] | type[KnowledgeFSUpgradeSource],
        item_id: str,
        error: Exception,
    ) -> None:
        with self._session_maker.begin() as session:
            parent = self._lock_execution(session, job)
            item = session.get_one(model, item_id, with_for_update=True)
            if item.job_id != parent.id or item.status != KnowledgeFSUpgradeItemStatus.PROCESSING:
                return
            self._mark_failed(parent, error)
            item.status = KnowledgeFSUpgradeItemStatus.FAILED
            item.last_error_code = parent.last_error_code
            item.last_error_message = parent.last_error_message

    def claim_document(self, job: UpgradeExecution) -> tuple[str, str | None, str | None] | None:
        with self._session_maker.begin() as session:
            persisted = self._lock_execution(session, job)
            document = session.scalar(
                sa.select(KnowledgeFSUpgradeDocument)
                .where(
                    KnowledgeFSUpgradeDocument.job_id == job.id,
                    KnowledgeFSUpgradeDocument.data_source_type == "upload_file",
                    KnowledgeFSUpgradeDocument.status != KnowledgeFSUpgradeItemStatus.SUCCEEDED,
                )
                .order_by(KnowledgeFSUpgradeDocument.id)
                .with_for_update()
                .limit(1)
            )
            if document is not None and document.status == KnowledgeFSUpgradeItemStatus.FAILED:
                raise KnowledgeFSUpgradeError(document.last_error_message or "Retry the failed document handoff")
            if document is None:
                persisted.stage = KnowledgeFSUpgradeStage.MIGRATING_ACCESS
                return None
            document.status = KnowledgeFSUpgradeItemStatus.PROCESSING
            document_id = document.id
            upload_file_id = document.old_upload_file_id
            return document_id, upload_file_id, document.staged_upload_id

    def source_file(self, job: UpgradeExecution, upload_file_id: str) -> tuple[str, str, str]:
        with self._session_maker() as session:
            upload_file = session.scalar(
                sa.select(UploadFile).where(
                    UploadFile.id == upload_file_id,
                    UploadFile.tenant_id == job.tenant_id,
                )
            )
            account = session.get(Account, job.owner_account_id)
            if upload_file is None or account is None:
                raise KnowledgeFSUpgradeError("Legacy source file is unavailable")
            storage_key = upload_file.key
            file_name = upload_file.name
            content_type = upload_file.mime_type or "application/octet-stream"
            return storage_key, file_name, content_type

    def record_staged(self, document_id: str, staged_upload_id: str) -> None:
        with self._session_maker.begin() as session:
            persisted_document = session.get(KnowledgeFSUpgradeDocument, document_id)
            assert persisted_document is not None
            persisted_document.staged_upload_id = staged_upload_id

    def confirm_delivery(
        self,
        job: UpgradeExecution,
        document_id: str,
        upload_file_id: str,
        claimed: ClaimedDocument,
        logical_document_id: str,
    ) -> None:
        with self._session_maker.begin() as session:
            persisted_job = self._lock_execution(session, job)
            persisted_document = session.get_one(KnowledgeFSUpgradeDocument, document_id, with_for_update=True)
            if persisted_document.status is KnowledgeFSUpgradeItemStatus.SUCCEEDED:
                return
            persisted_document.status = KnowledgeFSUpgradeItemStatus.SUCCEEDED
            persisted_document.new_document_asset_id = claimed.document_asset_id
            persisted_document.new_logical_document_id = logical_document_id
            persisted_document.compilation_job_id = claimed.compilation_job_id
            persisted_job.completed_documents += 1
            remaining_references = session.scalar(
                sa.select(sa.func.count(KnowledgeFSUpgradeDocument.id)).where(
                    KnowledgeFSUpgradeDocument.job_id == job.id,
                    KnowledgeFSUpgradeDocument.old_upload_file_id == upload_file_id,
                    KnowledgeFSUpgradeDocument.status != KnowledgeFSUpgradeItemStatus.SUCCEEDED,
                )
            )
            if remaining_references == 0:
                release_upgrade_file_lease(
                    session,
                    job_id=job.id,
                    upload_file_id=upload_file_id,
                )

    def active_members(self, tenant_id: str, ids: list[str]) -> set[str]:
        with self._session_maker() as session:
            return set(session.scalars(active_workspace_accounts(tenant_id).where(Account.id.in_(ids))))

    def access_migrated(self, job: UpgradeExecution) -> None:
        with self._session_maker.begin() as session:
            persisted = session.get(KnowledgeFSUpgradeJob, job.id)
            assert persisted is not None
            persisted.stage = KnowledgeFSUpgradeStage.FINALIZING

    def finalize(self, job: UpgradeExecution) -> None:
        with self._session_maker.begin() as session:
            persisted = session.scalar(
                sa.select(KnowledgeFSUpgradeJob).where(KnowledgeFSUpgradeJob.id == job.id).with_for_update()
            )
            if persisted is None:
                raise KnowledgeFSUpgradeNotFoundError("Upgrade job disappeared")
            if persisted.completed_documents != persisted.total_documents:
                raise KnowledgeFSUpgradeError("Not all Dataset documents were handed off")
            if persisted.completed_sources != persisted.total_sources:
                raise KnowledgeFSUpgradeError("Not all Dataset Sources were created")
            persisted.status = KnowledgeFSUpgradeJobStatus.SUCCEEDED
            persisted.stage = KnowledgeFSUpgradeStage.COMPLETED
            persisted.completed_at = naive_utc_now()
            persisted.last_error_code = None
            persisted.last_error_message = None

    def claim_deliveries(self, *, job_id: str | None = None, limit: int = 100) -> list[tuple[str, str, str]]:
        """Reserve bounded deliveries from durable unfinished document checkpoints.

        A missing/expired lease also covers a publisher crash, lost broker message,
        exhausted retry, or killed worker. Running workers have a hard time limit
        shorter than the lease. NULL job_id is the periodic cross-workspace sweep;
        a concrete id schedules the just-completed parent immediately.
        """
        now = naive_utc_now()
        pending_document = sa.exists().where(
            KnowledgeFSUpgradeDocument.job_id == KnowledgeFSUpgradeJob.id,
            KnowledgeFSUpgradeDocument.tenant_id == KnowledgeFSUpgradeJob.tenant_id,
            KnowledgeFSUpgradeDocument.status == KnowledgeFSUpgradeItemStatus.SUCCEEDED,
            KnowledgeFSUpgradeDocument.state_reconciled_at.is_(None),
        )
        statement = sa.select(KnowledgeFSUpgradeJob).where(
            KnowledgeFSUpgradeJob.status == KnowledgeFSUpgradeJobStatus.SUCCEEDED,
            pending_document,
            sa.or_(
                KnowledgeFSUpgradeJob.reconciliation_lease_expires_at.is_(None),
                KnowledgeFSUpgradeJob.reconciliation_lease_expires_at <= now,
            ),
        )
        if job_id is not None:
            statement = statement.where(KnowledgeFSUpgradeJob.id == job_id)
        with self._session_maker.begin() as session:
            jobs = session.scalars(
                statement.order_by(KnowledgeFSUpgradeJob.updated_at, KnowledgeFSUpgradeJob.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            ).all()
            deliveries = []
            for job in jobs:
                task_id = str(uuid.uuid4())
                job.reconciliation_task_id = task_id
                job.reconciliation_started_at = None
                job.reconciliation_lease_expires_at = now + UPGRADE_DELIVERY_TIMEOUT
                deliveries.append((job.tenant_id, job.id, task_id))
            return deliveries

    def start_delivery(self, *, job_id: str, task_id: str) -> bool:
        """Fence obsolete/duplicate deliveries and extend the lease from actual execution."""
        now = naive_utc_now()
        with self._session_maker.begin() as session:
            job = session.get(KnowledgeFSUpgradeJob, job_id, with_for_update=True)
            if (
                job is None
                or job.status is not KnowledgeFSUpgradeJobStatus.SUCCEEDED
                or job.reconciliation_task_id != task_id
                or job.reconciliation_started_at is not None
                or job.reconciliation_lease_expires_at is None
                or job.reconciliation_lease_expires_at <= now
            ):
                return False
            job.reconciliation_started_at = now
            job.reconciliation_lease_expires_at = now + UPGRADE_DELIVERY_TIMEOUT
            return True

    def finish_delivery(self, *, job_id: str, task_id: str) -> None:
        """Release this attempt; unfinished checkpoints remain eligible after a short backoff."""
        with self._session_maker.begin() as session:
            job = session.get(KnowledgeFSUpgradeJob, job_id, with_for_update=True)
            if job is None or job.reconciliation_task_id != task_id:
                return
            job.reconciliation_task_id = None
            job.reconciliation_started_at = None
            job.reconciliation_lease_expires_at = naive_utc_now() + timedelta(seconds=60)

    def pending_documents(
        self, job_id: str, *, before_access: bool = False
    ) -> tuple[UpgradeExecution, list[UpgradeDocumentState], dict[str, str | None]] | None:
        with self._session_maker() as session:
            job = session.get(KnowledgeFSUpgradeJob, job_id)
            if job is None:
                return None
            if before_access:
                if job.stage is not KnowledgeFSUpgradeStage.MIGRATING_ACCESS:
                    return None
            elif job.status is not KnowledgeFSUpgradeJobStatus.SUCCEEDED:
                return None
            documents = list(
                session.scalars(
                    sa.select(KnowledgeFSUpgradeDocument)
                    .where(
                        KnowledgeFSUpgradeDocument.job_id == job_id,
                        KnowledgeFSUpgradeDocument.tenant_id == job.tenant_id,
                        KnowledgeFSUpgradeDocument.status == KnowledgeFSUpgradeItemStatus.SUCCEEDED,
                        KnowledgeFSUpgradeDocument.state_reconciled_at.is_(None),
                    )
                    .order_by(KnowledgeFSUpgradeDocument.id)
                )
            )
            sources = {
                source.source_key: source.new_source_id
                for source in session.scalars(
                    sa.select(KnowledgeFSUpgradeSource).where(KnowledgeFSUpgradeSource.job_id == job_id)
                )
            }
            return (
                UpgradeExecution.model_validate(job),
                [UpgradeDocumentState.model_validate(document) for document in documents],
                sources,
            )

    def record_availability(self, job: UpgradeExecution, document_id: str, logical_document_id: str) -> None:
        self._confirm_document(job, document_id, logical_document_id, finished=False)

    def _confirm_document(
        self, job: UpgradeExecution, document_id: str, logical_document_id: str, *, finished: bool
    ) -> None:
        with self._session_maker.begin() as session:
            parent = session.get_one(KnowledgeFSUpgradeJob, job.id, with_for_update=True)
            row = session.get_one(KnowledgeFSUpgradeDocument, document_id, with_for_update=True)
            if (
                row.job_id != parent.id
                or row.tenant_id != job.tenant_id
                or row.new_logical_document_id not in (None, logical_document_id)
            ):
                raise KnowledgeFSUpgradeError("Upgrade document target changed")
            row.new_logical_document_id = logical_document_id
            row.availability_reconciled_at = row.availability_reconciled_at or naive_utc_now()
            if finished and row.state_reconciled_at is None:
                row.state_reconciled_at = naive_utc_now()
                row.state_reconcile_error = None
                row.state_reconcile_attempt_count += 1

    def record_document_identity(self, job: UpgradeExecution, document_id: str, logical_document_id: str) -> None:
        with self._session_maker.begin() as session:
            document = session.scalar(
                sa.select(KnowledgeFSUpgradeDocument).where(
                    KnowledgeFSUpgradeDocument.id == document_id,
                    KnowledgeFSUpgradeDocument.job_id == job.id,
                    KnowledgeFSUpgradeDocument.tenant_id == job.tenant_id,
                )
            )
            if document is not None:
                document.new_logical_document_id = logical_document_id

    def finish_document(self, job: UpgradeExecution, document_id: str, *, logical_document_id: str) -> None:
        self._confirm_document(job, document_id, logical_document_id, finished=True)

    def record_reconcile_wait(self, document_id: str, message: str) -> None:
        with self._session_maker.begin() as session:
            document = session.get(KnowledgeFSUpgradeDocument, document_id)
            if document is not None and document.state_reconciled_at is None:
                document.state_reconcile_attempt_count += 1
                document.state_reconcile_error = message[:4000]
