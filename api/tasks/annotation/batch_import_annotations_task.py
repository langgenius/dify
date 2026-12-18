import logging
import time

import click
from celery import shared_task
from sqlalchemy import delete, select

from core.db.session_factory import session_factory
from core.rag.datasource.vdb.vector_factory import Vector
from core.rag.index_processor.constant.index_type import IndexTechniqueType
from core.rag.models.document import Document
from extensions.ext_redis import redis_client
from models.dataset import Dataset
from models.model import App, AppAnnotationSetting, MessageAnnotation
from repositories.annotation_import_job_repository import annotation_import_job_owner_key
from repositories.annotation_repository import count_workspace_annotations_in_session, lock_tenant_annotation_quota
from repositories.knowledge.dataset_read_repository import get_dataset_collection_binding
from services.annotation_command_service import AnnotationQuotaExceededError
from services.annotation_import_service import AnnotationImportRecord
from services.billing_service import BillingService
from services.feature_service import FeatureService

logger = logging.getLogger(__name__)

_BATCH_IMPORT_QUOTA_EXCEEDED_MESSAGE = "The number of annotations exceeds the limit of your subscription."


def _resolve_batch_quota_limit(tenant_id: str) -> int | None:
    if not FeatureService.has_annotation_subscription_limits():
        return None
    limit = FeatureService.get_features(tenant_id, exclude_vector_space=True).annotation_quota_limit.limit
    return limit if limit > 0 else None


def _invalidate_billing_cache(tenant_id: str) -> None:
    if not FeatureService.has_annotation_subscription_limits() or not tenant_id:
        return
    try:
        BillingService.clean_billing_info_cache(tenant_id)
    except Exception:
        logger.warning(
            "Failed to invalidate billing info cache after batch annotation import: tenant_id=%s",
            tenant_id,
            exc_info=True,
        )


@shared_task(queue="dataset")
def batch_import_annotations_task(
    job_id: str, content_list: list[AnnotationImportRecord], app_id: str, tenant_id: str, user_id: str
) -> None:
    """
    Add annotation to index.
    :param job_id: job_id
    :param content_list: content list
    :param app_id: app id
    :param tenant_id: tenant id
    :param user_id: user_id

    """
    logger.info(click.style(f"Start batch import annotation: {job_id}", fg="green"))
    start_at = time.perf_counter()
    indexing_cache_key = f"app_annotation_batch_import_{job_id}"
    active_jobs_key = f"annotation_import_active:{tenant_id}"

    inserted_ids: list[str] = []
    documents: list[Document] = []
    dataset: Dataset | None = None
    app_found = False

    try:
        # Resolve subscription limit before acquiring any database transaction or tenant lock.
        quota_limit = _resolve_batch_quota_limit(tenant_id)

        with session_factory.create_session() as session:
            # get app info
            app = session.scalar(
                select(App).where(App.id == app_id, App.tenant_id == tenant_id, App.status == "normal").limit(1)
            )
            if app is not None:
                app_found = True
                if quota_limit is not None:
                    lock_tenant_annotation_quota(session, tenant_id=tenant_id)
                    current_count = count_workspace_annotations_in_session(session, tenant_id=tenant_id)
                    if current_count + len(content_list) > quota_limit:
                        raise AnnotationQuotaExceededError(_BATCH_IMPORT_QUOTA_EXCEEDED_MESSAGE)

                for content in content_list:
                    annotation = MessageAnnotation(
                        app_id=app.id, content=content["answer"], question=content["question"], account_id=user_id
                    )
                    session.add(annotation)
                    session.flush()
                    inserted_ids.append(annotation.id)

                    document = Document(
                        page_content=content["question"],
                        metadata={"annotation_id": annotation.id, "app_id": app_id, "doc_id": annotation.id},
                    )
                    documents.append(document)

                # Resolve indexing metadata while the session is open, then commit before slow vector I/O.
                app_annotation_setting = session.scalar(
                    select(AppAnnotationSetting).where(AppAnnotationSetting.app_id == app_id).limit(1)
                )
                if app_annotation_setting:
                    dataset_collection_binding = get_dataset_collection_binding(
                        session,
                        binding_id=app_annotation_setting.collection_binding_id,
                        collection_type="annotation",
                    )
                    if not dataset_collection_binding:
                        raise ValueError("App annotation setting not found")
                    dataset = Dataset(
                        id=app_id,
                        tenant_id=tenant_id,
                        indexing_technique=IndexTechniqueType.HIGH_QUALITY,
                        embedding_model_provider=dataset_collection_binding.provider_name,
                        embedding_model=dataset_collection_binding.model_name,
                        collection_binding_id=dataset_collection_binding.id,
                    )

                session.commit()

        if app_found:
            _invalidate_billing_cache(tenant_id)
            if dataset is not None and documents:
                try:
                    with session_factory.create_session() as vector_session:
                        vector = Vector(
                            dataset, attributes=["doc_id", "annotation_id", "app_id"], session=vector_session
                        )
                        vector.create(documents, duplicate_check=True)
                except Exception:
                    # Compensate committed annotations so a failed vector build never leaves a partial import.
                    if inserted_ids:
                        with session_factory.create_session() as cleanup_session:
                            for offset in range(0, len(inserted_ids), 500):
                                batch = inserted_ids[offset : offset + 500]
                                cleanup_session.execute(
                                    delete(MessageAnnotation).where(
                                        MessageAnnotation.app_id == app_id,
                                        MessageAnnotation.id.in_(batch),
                                    )
                                )
                            cleanup_session.commit()
                        _invalidate_billing_cache(tenant_id)
                    raise

            redis_client.setex(indexing_cache_key, 600, "completed")
            redis_client.expire(annotation_import_job_owner_key(job_id=job_id), 600)
            end_at = time.perf_counter()
            logger.info(
                click.style(
                    f"Build index successful for batch import annotation: {job_id} latency: {end_at - start_at}",
                    fg="green",
                )
            )
    except Exception as e:
        redis_client.setex(indexing_cache_key, 600, "error")
        redis_client.expire(annotation_import_job_owner_key(job_id=job_id), 600)
        indexing_error_msg_key = f"app_annotation_batch_import_error_msg_{job_id}"
        redis_client.setex(indexing_error_msg_key, 600, str(e))
        logger.exception("Build index for batch import annotations failed")
    finally:
        # Clean up active job tracking to release concurrency slot
        try:
            redis_client.zrem(active_jobs_key, job_id)
            logger.debug("Released concurrency slot for job: %s", job_id)
        except Exception as cleanup_error:
            # Log but don't fail if cleanup fails - the job will be auto-expired
            logger.warning("Failed to clean up active job tracking for %s: %s", job_id, cleanup_error)
