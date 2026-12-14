"""The answer to a claim that finished, shared by the claim use case and the staged-upload store."""

from services.knowledge_fs.uploads.contracts import ClaimedDocument
from services.knowledge_fs.uploads.errors import KnowledgeFSStagedUploadConflictError


def claimed_document(upload_id: str, document_asset_id: str | None, compilation_job_id: str | None) -> ClaimedDocument:
    """The claimed document of a finished claim.

    Raises ``KnowledgeFSStagedUploadConflictError`` when the claim names no document or no compilation job.
    """
    if not document_asset_id or not compilation_job_id:
        raise KnowledgeFSStagedUploadConflictError("KnowledgeFS staged upload completion is incomplete")
    return ClaimedDocument(
        upload_id=upload_id, document_asset_id=document_asset_id, compilation_job_id=compilation_job_id
    )
