import csv
import logging
import tempfile
import time
from pathlib import Path

from celery import shared_task
from sqlalchemy import select

from core.credit_usage import CreditUsageCreatedBy
from core.db.session_factory import session_factory
from core.model_context import with_credit_usage_created_by
from extensions.ext_redis import redis_client
from extensions.ext_storage import storage
from models.dataset import Dataset, Document
from models.model import UploadFile
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.segments.adapters import publish_segment_import_result
from services.knowledge.segments.application import SegmentImportExecutionError
from services.knowledge.segments.contracts import SegmentImportIssue, SegmentImportResult

logger = logging.getLogger(__name__)


@shared_task(queue="dataset")
@with_credit_usage_created_by(CreditUsageCreatedBy.KNOWLEDGE_INDEXING)
def batch_create_segment_to_index_task(
    job_id: str,
    upload_file_id: str,
    dataset_id: str,
    document_id: str,
    tenant_id: str,
    user_id: str,
):
    """Import an admitted upload and publish its row counts and diagnostics before its terminal status."""
    logger.info("Start batch create segment jobId: %s", job_id)
    start_at = time.perf_counter()
    dataset_ref = DatasetRef(tenant_id, dataset_id)

    with session_factory.create_session() as session:
        try:
            dataset = session.scalar(select(Dataset).where(Dataset.id == dataset_id, Dataset.tenant_id == tenant_id))
            if not dataset:
                raise ValueError("Dataset not exist.")

            dataset_document = session.scalar(
                select(Document).where(
                    Document.id == document_id, Document.dataset_id == dataset_id, Document.tenant_id == tenant_id
                )
            )
            if not dataset_document:
                raise ValueError("Document not exist.")

            if (
                not dataset_document.enabled
                or dataset_document.archived
                or dataset_document.indexing_status != "completed"
            ):
                raise ValueError("Document is not available.")

            upload_file = session.scalar(
                select(UploadFile).where(UploadFile.id == upload_file_id, UploadFile.tenant_id == tenant_id)
            )
            if not upload_file:
                raise ValueError("UploadFile not found.")

            upload_file_key = upload_file.key

        except Exception:
            logger.exception("Could not load resources for segment CSV job %s", job_id)
            issue = SegmentImportIssue(row=None, message="The dataset, document or uploaded file is unavailable.")
            publish_segment_import_result(
                redis_client, job_id, dataset_ref, SegmentImportResult(success_count=0, failed_count=0, errors=(issue,))
            )
            return

    from extensions.ext_application_services import application_services

    try:
        with tempfile.TemporaryDirectory() as temp_dir:
            file_path = Path(temp_dir) / "segments.csv"
            storage.download(upload_file_key, str(file_path))
            # The upload size already bounds a field. Accept long chunks supported by the original importer.
            csv.field_size_limit(max(csv.field_size_limit(), file_path.stat().st_size))
            with file_path.open(encoding="utf-8-sig", errors="surrogateescape", newline="") as lines:
                result = application_services().knowledge.segments.import_segments(
                    dataset_ref.document(document_id), actor_id=user_id, lines=lines
                )
    except SegmentImportExecutionError as error:
        publish_segment_import_result(redis_client, job_id, dataset_ref, error.result)
        raise
    except Exception:
        issue = SegmentImportIssue(row=None, message="Could not read the uploaded CSV or access the document.")
        publish_segment_import_result(
            redis_client, job_id, dataset_ref, SegmentImportResult(success_count=0, failed_count=0, errors=(issue,))
        )
        raise

    publish_segment_import_result(redis_client, job_id, dataset_ref, result)
    logger.info(
        "Finished segment CSV job %s in %.3fs (%d imported, %d failed)",
        job_id,
        time.perf_counter() - start_at,
        result.success_count,
        result.failed_count,
    )
