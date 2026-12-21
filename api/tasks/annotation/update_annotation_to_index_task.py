import logging
import time

import click
from celery import shared_task

from core.db.session_factory import session_factory
from enums.knowledge import IndexTechniqueType
from models.dataset import Dataset
from repositories.knowledge.datasets.dataset_read_repository import get_dataset_collection_binding
from services.knowledge.entities.document import Document

logger = logging.getLogger(__name__)


@shared_task(queue="dataset")
def update_annotation_to_index_task(
    annotation_id: str, question: str, tenant_id: str, app_id: str, collection_binding_id: str
):
    """
    Update annotation to index.
    :param annotation_id: annotation id
    :param question: question
    :param tenant_id: tenant id
    :param app_id: app id
    :param collection_binding_id: embedding binding id

    Usage: clean_dataset_task.delay(dataset_id, tenant_id, indexing_technique, index_struct)
    """
    logger.info(click.style(f"Start update index for annotation: {annotation_id}", fg="green"))
    start_at = time.perf_counter()

    try:
        with session_factory.create_session() as session:
            dataset_collection_binding = get_dataset_collection_binding(
                session,
                binding_id=collection_binding_id,
                collection_type="annotation",
            )
            if dataset_collection_binding is None:
                raise ValueError("Dataset collection binding not found")

        dataset = Dataset(
            id=app_id,
            tenant_id=tenant_id,
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            embedding_model_provider=dataset_collection_binding.provider_name,
            embedding_model=dataset_collection_binding.model_name,
            collection_binding_id=dataset_collection_binding.id,
        )

        document = Document(
            page_content=question, metadata={"annotation_id": annotation_id, "app_id": app_id, "doc_id": annotation_id}
        )
        with session_factory.create_session() as session:
            from extensions.application_services.knowledge import build_index_vector

            vector = build_index_vector(dataset, attributes=["doc_id", "annotation_id", "app_id"], session=session)
        vector.delete_by_metadata_field("annotation_id", annotation_id)
        vector.add_texts([document])
        end_at = time.perf_counter()
        logger.info(
            click.style(
                f"Build index successful for annotation: {annotation_id} latency: {end_at - start_at}",
                fg="green",
            )
        )
    except Exception:
        logger.exception("Build index for annotation failed")
