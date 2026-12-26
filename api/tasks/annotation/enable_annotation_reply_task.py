import logging
import time
from contextlib import ExitStack

import click
from celery import shared_task
from sqlalchemy import select

from core.db.session_factory import session_factory
from enums.knowledge import IndexTechniqueType
from extensions.ext_redis import redis_client
from libs.datetime_utils import naive_utc_now
from models.dataset import Dataset
from models.enums import CollectionBindingType
from models.model import App, AppAnnotationSetting, MessageAnnotation
from repositories.annotation_reply_job_repository import (
    RedisAnnotationReplyJobRepository,
    annotation_reply_job_owner_key,
)
from repositories.knowledge.datasets.dataset_read_repository import (
    get_dataset_collection_binding,
    get_or_create_dataset_collection_binding,
)
from services.knowledge.entities.document import Document

logger = logging.getLogger(__name__)


@shared_task(queue="dataset")
def enable_annotation_reply_task(
    job_id: str,
    app_id: str,
    user_id: str,
    tenant_id: str,
    score_threshold: float,
    embedding_provider_name: str,
    embedding_model_name: str,
):
    """
    Async enable annotation reply task
    """
    logger.info(click.style(f"Start add app annotation to index: {app_id}", fg="green"))
    start_at = time.perf_counter()
    jobs = RedisAnnotationReplyJobRepository(redis=redis_client)
    # get app info
    with ExitStack() as cleanup:
        cleanup.callback(jobs.release_processing, app_id=app_id, action="enable", job_id=job_id)
        session = cleanup.enter_context(session_factory.create_session())
        app = session.scalar(
            select(App).where(App.id == app_id, App.tenant_id == tenant_id, App.status == "normal").limit(1)
        )

        if not app:
            logger.info(click.style(f"App not found: {app_id}", fg="red"))
            return

        annotations = session.scalars(select(MessageAnnotation).where(MessageAnnotation.app_id == app_id)).all()
        enable_app_annotation_job_key = f"enable_app_annotation_job_{job_id}"

        try:
            documents = []
            dataset_collection_binding = get_or_create_dataset_collection_binding(
                session,
                provider_name=embedding_provider_name,
                model_name=embedding_model_name,
                collection_type=CollectionBindingType.ANNOTATION,
            )
            annotation_setting = session.scalar(
                select(AppAnnotationSetting).where(AppAnnotationSetting.app_id == app_id).limit(1)
            )
            open_old_vector = None
            if annotation_setting:
                if dataset_collection_binding.id != annotation_setting.collection_binding_id:
                    old_dataset_collection_binding = get_dataset_collection_binding(
                        session,
                        binding_id=annotation_setting.collection_binding_id,
                        collection_type=CollectionBindingType.ANNOTATION,
                    )
                    if old_dataset_collection_binding and annotations:
                        old_dataset = Dataset(
                            id=app_id,
                            tenant_id=tenant_id,
                            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
                            embedding_model_provider=old_dataset_collection_binding.provider_name,
                            embedding_model=old_dataset_collection_binding.model_name,
                            collection_binding_id=old_dataset_collection_binding.id,
                        )

                        from extensions.application_services.knowledge import prepare_index_vector

                        open_old_vector = prepare_index_vector(
                            old_dataset,
                            attributes=["doc_id", "annotation_id", "app_id"],
                            session=session,
                        )

            binding_id = dataset_collection_binding.id
            dataset = Dataset(
                id=app_id,
                tenant_id=tenant_id,
                indexing_technique=IndexTechniqueType.HIGH_QUALITY,
                embedding_model_provider=embedding_provider_name,
                embedding_model=embedding_model_name,
                collection_binding_id=dataset_collection_binding.id,
            )
            if annotations:
                for annotation in annotations:
                    document = Document(
                        page_content=annotation.question_text,
                        metadata={"annotation_id": annotation.id, "app_id": app_id, "doc_id": annotation.id},
                    )
                    documents.append(document)

                from extensions.application_services.knowledge import prepare_index_vector

                open_vector = prepare_index_vector(
                    dataset, attributes=["doc_id", "annotation_id", "app_id"], session=session
                )
                # Only the collection binding is needed for I/O. Keep the setting unpublished on failure.
                if annotation_setting is not None:
                    session.expunge(annotation_setting)
                session.commit()
                session.close()
                if open_old_vector is not None:
                    try:
                        open_old_vector().delete()
                    except Exception:
                        logger.info("Delete annotation index error", exc_info=True)
                vector = open_vector()
                try:
                    vector.delete_by_metadata_field("app_id", app_id)
                except Exception:
                    logger.info("Delete annotation index error", exc_info=True)
                vector.create(documents)
            if annotation_setting is not None:
                annotation_setting.score_threshold = score_threshold
                annotation_setting.collection_binding_id = binding_id
                annotation_setting.updated_user_id = user_id
                annotation_setting.updated_at = naive_utc_now()
                session.add(annotation_setting)
            else:
                new_app_annotation_setting = AppAnnotationSetting(
                    app_id=app_id,
                    score_threshold=score_threshold,
                    collection_binding_id=binding_id,
                    created_user_id=user_id,
                    updated_user_id=user_id,
                )
                session.add(new_app_annotation_setting)
            session.commit()
            redis_client.setex(enable_app_annotation_job_key, 600, "completed")
            redis_client.expire(annotation_reply_job_owner_key(action="enable", job_id=job_id), 600)
            end_at = time.perf_counter()
            logger.info(
                click.style(
                    f"App annotations added to index: {app_id} latency: {end_at - start_at}",
                    fg="green",
                )
            )
        except Exception as e:
            logger.exception("Annotation batch created index failed")
            redis_client.setex(enable_app_annotation_job_key, 600, "error")
            redis_client.expire(annotation_reply_job_owner_key(action="enable", job_id=job_id), 600)
            enable_app_annotation_error_key = f"enable_app_annotation_error_{job_id}"
            redis_client.setex(enable_app_annotation_error_key, 600, str(e))
            session.rollback()
