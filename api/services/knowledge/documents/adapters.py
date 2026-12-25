"""Adapt document projections, file operations and asynchronous work."""

import logging
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, replace
from typing import Any, Protocol, TypedDict
from uuid import uuid4

from constants import DOCUMENT_EXTENSIONS
from core.entities.document_task import DocumentTask
from core.errors.error import ModelCurrentlyNotSupportError, ProviderTokenNotInitError, QuotaExceededError
from domain.website_crawl.errors import InvalidCrawlProviderError
from domain.website_crawl.job_ref import WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider, parse_provider
from enums.creator import CreatorUserRole
from enums.knowledge import KnowledgeProviderFailure
from extensions.ext_redis import RedisClientWrapper
from graphon.file import helpers as file_helpers
from graphon.model_runtime.errors.invoke import InvokeAuthorizationError
from machinery.context import RequestContext
from services.data_source.credential_gateway import (
    ActorDatasourceCredentialResolver,
    DatasourceCredentialError,
    DatasourceCredentialNotFoundError,
)
from services.data_source.website_crawl.errors import WebsiteCrawlRejectedError
from services.entities.upload_file import FileUploadActor, UploadFileRecord
from services.errors.base import NoPermissionError
from services.errors.file import FileTooLargeError, UnsupportedFileTypeError
from services.feature_service import FeatureService
from services.file_service import FileService
from services.knowledge.dataset_access import DatasetAccessDeniedError, DatasetNotFoundError
from services.knowledge.datasets.task_gateway import dispatch_dataset_cleanup
from services.knowledge.documents.application import (
    DocumentModelConfigurationGateway,
    DocumentNotFoundError,
    DocumentProviderError,
    DocumentQueries,
    DocumentSourceAuthorization,
    DocumentTaskDispatcher,
    DocumentUploadError,
    DocumentUploadFailure,
)
from services.knowledge.documents.contracts import (
    DocumentBatchCleanupJob,
    DocumentCleanupJob,
    DocumentIndexingJobs,
    DocumentListFilter,
    DocumentPersistenceDatasetNotFoundError,
    DocumentPersistenceNotFoundError,
    DocumentStatusAction,
    DocumentWriteConfig,
    DocumentWriteWebsiteSource,
    DocumentZip,
)
from services.knowledge.documents.creation import build_document_write_config
from services.knowledge.documents.creation_adapters import default_document_process_rules
from services.knowledge.documents.presentation import (
    format_document_detail,
    format_document_page,
)
from services.knowledge.entities.datasets import DatasetCleanupRecord
from services.knowledge.entities.knowledge_entities import KnowledgeConfig
from services.knowledge.entities.model_configuration import (
    DatasetModelConfiguration,
    EmbeddingModelConfiguration,
)
from services.knowledge.entities.read_results import (
    DocumentSummaryStatusDetailDict,
    IndexingStatuses,
    IndexingStatusRecord,
    ProcessRuleResult,
)
from services.knowledge.entities.resource_scope import DatasetRef, DocumentRef
from services.knowledge.indexing.adapters.redis_lock import RedisKnowledgeIndexingLock
from services.knowledge.indexing.locks import KnowledgeIndexingLockBusyError
from services.rag_pipeline.adapters.queue import TenantIsolatedTaskQueue
from services.system_feature_service import SystemFeatureService
from services.vector_space_admission_service import get_vector_space_admission_error_fields

logger = logging.getLogger(__name__)


class WebsiteJobClaimer(Protocol):
    """Claims a crawl job a caller selected. Raises ``WebsiteCrawlError`` subtypes."""

    def resolve_job_ref(self, *, workspace_id: str, provider: WebsiteCrawlProvider, job_id: str) -> WebsiteJobRef: ...


class StoredWebsiteSourceValidator(Protocol):
    """Checks a stored website source is complete and still reachable. Raises ``WebsiteCrawlError`` subtypes."""

    def validate_stored_source(self, *, workspace_id: str, source_info: Mapping[str, object]) -> WebsiteJobRef: ...


class CeleryBatchTask(Protocol):
    def delay(self, *, tenant_id: str, dataset_id: str, document_ids: Sequence[str]) -> object: ...


class DocumentIndexingPayload(TypedDict):
    tenant_id: str
    dataset_id: str
    document_ids: Sequence[str]


def _dispatch_indexing_batch(
    *,
    tenant_id: str,
    dataset_id: str,
    document_ids: Sequence[str],
    priority: bool,
    duplicate: bool,
) -> None:
    if duplicate:
        from tasks.duplicate_document_indexing_task import (
            normal_duplicate_document_indexing_task,
            priority_duplicate_document_indexing_task,
        )

        normal_task = normal_duplicate_document_indexing_task
        priority_task = priority_duplicate_document_indexing_task
        queue_name = "duplicate_document_indexing"
    else:
        from tasks.document_indexing_task import normal_document_indexing_task, priority_document_indexing_task

        normal_task = normal_document_indexing_task
        priority_task = priority_document_indexing_task
        queue_name = "document_indexing"

    use_tenant_queue = SystemFeatureService.uses_subscription_task_queues()
    task: CeleryBatchTask = priority_task if priority or not use_tenant_queue else normal_task
    task_kwargs: DocumentIndexingPayload = {
        "tenant_id": tenant_id,
        "dataset_id": dataset_id,
        "document_ids": document_ids,
    }
    if not use_tenant_queue:
        task.delay(**task_kwargs)
        return

    queue = TenantIsolatedTaskQueue(tenant_id, queue_name)
    if queue.get_task_key():
        queue.push_tasks([asdict(DocumentTask(tenant_id=tenant_id, dataset_id=dataset_id, document_ids=document_ids))])
        return
    queue.set_task_waiting_time()
    task.delay(**task_kwargs)


class DocumentSourceAuthorizationAdapter(DocumentSourceAuthorization):
    """Authorize actor-selected sources and return a frozen persistence command.

    Callers run this adapter before taking dataset-wide persistence locks because
    credential refresh may call an external provider.
    """

    def __init__(
        self,
        *,
        actor_credentials: ActorDatasourceCredentialResolver,
        website_claims: WebsiteJobClaimer,
        website_stored_sources: StoredWebsiteSourceValidator,
    ) -> None:
        self._actor_credentials = actor_credentials
        self._website_claims = website_claims
        self._website_stored_sources = website_stored_sources

    def authorize(self, context: RequestContext, config: KnowledgeConfig) -> DocumentWriteConfig:
        data_source = config.data_source
        if data_source is not None and data_source.info_list.data_source_type == "notion_import":
            notion_sources = data_source.info_list.notion_info_list
            if not notion_sources:
                raise ValueError("No notion info list found.")
            credential_ids = {source.credential_id for source in notion_sources}
            if "" in credential_ids:
                raise DatasourceCredentialNotFoundError()
            try:
                for credential_id in sorted(credential_ids):
                    self._actor_credentials.resolve(
                        workspace_id=context.active_workspace_id,
                        actor_id=context.account_id,
                        credential_id=credential_id,
                        provider="notion_datasource",
                        plugin_id="langgenius/notion_datasource",
                    )
            except DatasourceCredentialError as error:
                raise DocumentProviderError(str(error), kind=KnowledgeProviderFailure.UNINITIALIZED) from error

        command = build_document_write_config(config)
        if data_source is None or data_source.info_list.data_source_type != "website_crawl":
            return command
        website = data_source.info_list.website_info_list
        source = command.data_source
        if website is None or source is None or source.website_source is None:
            raise ValueError("No website info list found.")
        website_source = source.website_source
        # Only a rejection is the caller's to fix. A provider, network or storage failure propagates.
        try:
            job_ref = self._website_claims.resolve_job_ref(
                workspace_id=context.active_workspace_id,
                provider=parse_provider(website.provider),
                job_id=website.job_id,
            )
        except (InvalidCrawlProviderError, WebsiteCrawlRejectedError) as error:
            raise ValueError(str(error)) from error
        if job_ref.workspace_id != context.active_workspace_id:
            raise ValueError("Website source tenant does not match the current workspace")
        return replace(
            command,
            data_source=replace(
                source,
                website_source=DocumentWriteWebsiteSource(
                    provider=job_ref.provider,
                    provider_instance_id=job_ref.provider_instance_id,
                    job_id=job_ref.job_id,
                    urls=website_source.urls,
                    only_main_content=website_source.only_main_content,
                ),
            ),
        )

    def validate_stored_website(self, context: RequestContext, source_info: Mapping[str, object]) -> None:
        try:
            job_ref = self._website_stored_sources.validate_stored_source(
                workspace_id=context.active_workspace_id,
                source_info=source_info,
            )
        except WebsiteCrawlRejectedError as error:
            raise ValueError(str(error)) from error
        if job_ref.workspace_id != context.active_workspace_id:
            raise ValueError("Website source tenant does not match the current workspace")


class RedisDocumentLifecycleCache:
    """Compatibility Redis flags used by existing indexing workers."""

    def __init__(self, *, redis: RedisClientWrapper) -> None:
        self._redis = redis
        self._sync_locks = RedisKnowledgeIndexingLock(redis=redis)

    @staticmethod
    def _sync_marker_name(document_id: str) -> str:
        return f"document_{document_id}_is_sync"

    def is_indexing(self, document_id: str) -> bool:
        return self._redis.get(f"document_{document_id}_indexing") is not None

    def mark_indexing(self, document_ids: Sequence[str]) -> None:
        for document_id in document_ids:
            self._redis.setex(f"document_{document_id}_indexing", 600, 1)

    def clear_indexing(self, document_ids: Sequence[str]) -> None:
        if document_ids:
            self._redis.delete(*(f"document_{document_id}_indexing" for document_id in document_ids))

    def mark_paused(self, document_id: str) -> None:
        self._redis.setnx(f"document_{document_id}_is_paused", "True")

    def clear_paused(self, document_id: str) -> None:
        self._redis.delete(f"document_{document_id}_is_paused")

    def try_mark_syncing(self, document_id: str, *, token: str) -> bool:
        return bool(self._redis.set(self._sync_marker_name(document_id), token, nx=True, ex=600))

    def clear_syncing(self, document_id: str, *, token: str) -> None:
        try:
            with self._sync_locks.hold(
                self._sync_marker_name(document_id),
                timeout=1,
                expected_token=token,
            ):
                pass
        except KnowledgeIndexingLockBusyError:
            # A newer sync request owns the marker. Its worker must release it.
            return


class CeleryDocumentTaskDispatcher(DocumentTaskDispatcher):
    """Publish the established document task messages after state commits."""

    def dispatch_indexing(self, jobs: DocumentIndexingJobs, *, priority: bool) -> None:
        from tasks.document_indexing_update_task import document_indexing_update_task

        if jobs.removed_notion_cleanup is not None:
            self.cleanup(jobs.dataset, jobs.removed_notion_cleanup)
        if jobs.created:
            _dispatch_indexing_batch(
                tenant_id=jobs.dataset.tenant_id,
                dataset_id=jobs.dataset.dataset_id,
                document_ids=jobs.created,
                priority=priority,
                duplicate=False,
            )
        if jobs.duplicated:
            _dispatch_indexing_batch(
                tenant_id=jobs.dataset.tenant_id,
                dataset_id=jobs.dataset.dataset_id,
                document_ids=jobs.duplicated,
                priority=priority,
                duplicate=True,
            )
        if jobs.updated:
            document_indexing_update_task.delay(jobs.dataset.dataset_id, jobs.updated)

    def cleanup(
        self,
        ref: DatasetRef,
        cleanup: DocumentCleanupJob | DocumentBatchCleanupJob,
    ) -> None:
        if isinstance(cleanup, DocumentBatchCleanupJob):
            from tasks.batch_clean_document_task import batch_clean_document_task

            batch_clean_document_task.delay(
                list(cleanup.document_ids),
                cleanup.dataset_id,
                cleanup.doc_form,
                list(cleanup.file_ids),
            )
            return

        from tasks.clean_document_task import clean_document_task

        clean_document_task.delay(
            cleanup.document_id,
            cleanup.dataset_id,
            cleanup.doc_form,
            cleanup.file_id,
        )

    def cleanup_dataset(self, cleanup: DatasetCleanupRecord) -> None:
        dispatch_dataset_cleanup(cleanup)

    def recover(self, ref: DocumentRef) -> None:
        from tasks.recover_document_indexing_task import recover_document_indexing_task

        recover_document_indexing_task.delay(ref.dataset.dataset_id, ref.document_id)

    def retry(
        self,
        ref: DatasetRef,
        document_ids: Sequence[str],
        *,
        actor_id: str,
    ) -> None:
        from tasks.retry_document_indexing_task import retry_document_indexing_task

        retry_document_indexing_task.delay(ref.dataset_id, list(document_ids), actor_id)

    def change_status(self, document_ids: Sequence[str], *, action: DocumentStatusAction) -> tuple[str, ...]:
        if action in {"enable", "un_archive"}:
            from tasks.add_document_to_index_task import add_document_to_index_task

            failed: list[str] = []
            for document_id in document_ids:
                try:
                    add_document_to_index_task.delay(document_id)
                except Exception:
                    logger.exception("Failed to queue add-document task for document %s", document_id)
                    failed.append(document_id)
            return tuple(failed)

        from tasks.remove_document_from_index_task import remove_document_from_index_task

        failed = []
        for document_id in document_ids:
            try:
                remove_document_from_index_task.delay(document_id)
            except Exception:
                logger.exception("Failed to queue remove-document task for document %s", document_id)
                failed.append(document_id)
        return tuple(failed)

    def sync_website(self, ref: DocumentRef) -> None:
        from tasks.sync_website_document_indexing_task import sync_website_document_indexing_task

        sync_website_document_indexing_task.delay(ref.dataset.dataset_id, ref.document_id)

    def sync_notion(self, ref: DocumentRef) -> None:
        from tasks.document_indexing_sync_task import document_indexing_sync_task

        document_indexing_sync_task.delay(ref.dataset.dataset_id, ref.document_id)

    def generate_summary(self, ref: DatasetRef, document_ids: Sequence[str]) -> None:
        from tasks.generate_summary_index_task import generate_summary_index_task

        for document_id in document_ids:
            generate_summary_index_task.delay(ref.dataset_id, document_id, None)


class DocumentModelConfigurationAdapter:
    """Translate provider implementation failures at the document boundary."""

    def __init__(self, *, models: DocumentModelConfigurationGateway) -> None:
        self._models = models

    def resolve_default_embedding_model(self, *, tenant_id: str) -> EmbeddingModelConfiguration:
        with _translate_model_errors():
            return self._models.resolve_default_embedding_model(tenant_id=tenant_id)

    def resolve_embedding_model(self, *, tenant_id: str, provider: str, model: str) -> EmbeddingModelConfiguration:
        with _translate_model_errors():
            return self._models.resolve_embedding_model(tenant_id=tenant_id, provider=provider, model=model)

    def validate_embedding_model(self, *, tenant_id: str, provider: str, model: str) -> None:
        with _translate_model_errors():
            self._models.validate_embedding_model(tenant_id=tenant_id, provider=provider, model=model)

    def validate_reranking_model(self, *, tenant_id: str, provider: str, model: str) -> None:
        with _translate_model_errors():
            self._models.validate_reranking_model(tenant_id=tenant_id, provider=provider, model=model)

    def validate_dataset_model(
        self,
        *,
        configuration: DatasetModelConfiguration,
        dataset_unavailable: bool = True,
    ) -> None:
        with _translate_model_errors():
            self._models.validate_dataset_model(
                configuration=configuration,
                dataset_unavailable=dataset_unavailable,
            )


@contextmanager
def _translate_model_errors() -> Generator[None]:
    try:
        yield
    except (ProviderTokenNotInitError, InvokeAuthorizationError) as error:
        raise DocumentProviderError(str(error), kind=KnowledgeProviderFailure.UNINITIALIZED) from error
    except QuotaExceededError as error:
        raise DocumentProviderError(str(error), kind=KnowledgeProviderFailure.QUOTA) from error
    except ModelCurrentlyNotSupportError as error:
        raise DocumentProviderError(str(error), kind=KnowledgeProviderFailure.UNSUPPORTED) from error


@contextmanager
def _translate_upload_errors() -> Generator[None]:
    try:
        yield
    except NoPermissionError as error:
        raise DatasetAccessDeniedError() from error
    except FileTooLargeError as error:
        raise DocumentUploadError(error.description, kind=DocumentUploadFailure.TOO_LARGE) from error
    except UnsupportedFileTypeError as error:
        raise DocumentUploadError(error.description, kind=DocumentUploadFailure.UNSUPPORTED) from error


class DocumentOperationsAdapter:
    def __init__(
        self,
        *,
        documents: DocumentQueries,
        files: FileService,
    ) -> None:
        self._documents = documents
        self._files = files

    def get_process_rule(self, ref: DatasetRef | None) -> ProcessRuleResult:
        result = default_document_process_rules()
        if ref is not None:
            try:
                rule = self._documents.get_process_rule(ref)
            except DocumentPersistenceDatasetNotFoundError as error:
                raise DatasetNotFoundError() from error
            if rule is not None:
                result.update(rule)
        return result

    def list_documents(self, ref: DatasetRef, query: DocumentListFilter) -> dict[str, Any]:
        try:
            return format_document_page(self._documents.list_documents(ref, query))
        except DocumentPersistenceDatasetNotFoundError as error:
            raise DatasetNotFoundError() from error

    def get_detail(self, ref: DocumentRef, *, metadata_only: bool) -> dict[str, Any]:
        try:
            detail = self._documents.get_detail(ref, metadata_only=metadata_only)
        except DocumentPersistenceDatasetNotFoundError as error:
            raise DatasetNotFoundError() from error
        except DocumentPersistenceNotFoundError as error:
            raise DocumentNotFoundError(str(error)) from error
        return dict(format_document_detail(detail))

    def get_indexing_status(self, ref: DocumentRef) -> IndexingStatusRecord:
        try:
            value = self._documents.get_indexing_status(ref)
        except DocumentPersistenceNotFoundError as error:
            raise DocumentNotFoundError(str(error)) from error
        processing_error = value.pop("_processing_error", value.get("error"))
        value.update(**get_vector_space_admission_error_fields(processing_error))
        return value

    def get_batch_indexing_status(self, ref: DatasetRef, batch: str) -> IndexingStatuses:
        try:
            result = self._documents.get_batch_indexing_status(ref, batch)
        except DocumentPersistenceNotFoundError as error:
            raise DocumentNotFoundError(str(error)) from error
        for value in result["data"]:
            processing_error = value.pop("_processing_error", value.get("error"))
            value.update(**get_vector_space_admission_error_fields(processing_error))
        return result

    def get_execution_log(self, ref: DocumentRef) -> dict[str, Any]:
        try:
            return self._documents.get_execution_log(ref)
        except DocumentPersistenceNotFoundError as error:
            raise DocumentNotFoundError(str(error)) from error

    def get_summary_status(self, ref: DocumentRef) -> DocumentSummaryStatusDetailDict:
        try:
            return self._documents.get_summary_status(ref)
        except DocumentPersistenceNotFoundError as error:
            raise DocumentNotFoundError(str(error)) from error

    def get_download_url(self, ref: DocumentRef) -> str:
        uploads = self._download_uploads(ref.dataset, [ref.document_id])
        return file_helpers.get_signed_file_url(upload_file_id=uploads[ref.document_id].id, as_attachment=True)

    def _download_uploads(self, ref: DatasetRef, document_ids: Sequence[str]) -> dict[str, UploadFileRecord]:
        upload_ids = self._documents.get_upload_file_ids(ref, document_ids)
        if upload_ids is None:
            raise DocumentNotFoundError("Document not found or is not backed by an uploaded file.")
        uploads = self._files.get_files(tenant_id=ref.tenant_id, file_ids=tuple(upload_ids.values()))
        if set(upload_ids.values()) - set(uploads):
            raise DocumentNotFoundError("Uploaded file not found.")
        return {document_id: uploads[upload_id] for document_id, upload_id in upload_ids.items()}

    @contextmanager
    def build_download_zip(self, ref: DatasetRef, document_ids: Sequence[str]) -> Generator[DocumentZip]:
        files_by_document = self._download_uploads(ref, document_ids)
        files = [files_by_document[document_id] for document_id in document_ids]
        filename = f"{uuid4().hex}.zip"
        with self._files.build_upload_files_zip_tempfile(upload_files=files) as path:
            yield DocumentZip(path=path, filename=filename)


class DocumentUploadAdapter:
    """Store Service API document sources and expose only their stable identifiers."""

    def __init__(self, *, files: FileService) -> None:
        self._files = files

    def release_unattached(self, context: RequestContext, *, file_id: str) -> None:
        self._files.delete_file(tenant_id=context.active_workspace_id, file_id=file_id)

    def upload_text(self, context: RequestContext, *, name: str, text: str) -> str:
        upload = self._files.upload_text(
            actor=FileUploadActor(id=context.account_id, creator_role=CreatorUserRole.ACCOUNT),
            tenant_id=context.active_workspace_id,
            text=text,
            text_name=name,
        )
        return upload.id

    def upload_file(self, context: RequestContext, *, filename: str, content: bytes, mimetype: str) -> str:
        with _translate_upload_errors():
            upload = self.upload_knowledge_file(
                context,
                filename=filename,
                content=content,
                mimetype=mimetype,
                allowed_extensions=frozenset(DOCUMENT_EXTENSIONS),
            )
        return upload.id

    def upload_knowledge_file(
        self,
        context: RequestContext,
        *,
        filename: str,
        content: bytes,
        mimetype: str,
        allowed_extensions: frozenset[str] | None = None,
    ) -> UploadFileRecord:
        """Store an account-owned upload under the workspace knowledge file size limit and caller's extension policy."""
        return self._files.upload_file(
            actor=FileUploadActor(id=context.account_id, creator_role=CreatorUserRole.ACCOUNT),
            tenant_id=context.active_workspace_id,
            filename=filename,
            content=content,
            mimetype=mimetype,
            allowed_extensions=allowed_extensions,
            default_file_size_limit=FeatureService.get_knowledge_file_size_limit(context.active_workspace_id),
        )
