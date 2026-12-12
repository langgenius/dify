"""Response models for knowledge pipeline endpoints."""

from typing import TypedDict

from fields.base import ResponseModel
from services.entities.dsl_import_status import ImportStatus
from services.rag_pipeline.dsl.contracts import ImportCompleted, ImportFailed, ImportPending, PipelineImportResult


class RagPipelineImportResponse(ResponseModel):
    id: str
    status: ImportStatus
    pipeline_id: str | None = None
    dataset_id: str | None = None
    current_dsl_version: str
    imported_dsl_version: str
    error: str = ""


class RagPipelineImportFields(TypedDict):
    id: str
    status: ImportStatus
    pipeline_id: str | None
    dataset_id: str | None
    current_dsl_version: str
    imported_dsl_version: str
    error: str


def rag_pipeline_import_fields(result: PipelineImportResult) -> RagPipelineImportFields:
    """The ``RagPipelineImportResponse`` fields of an import result; a variant leaves the fields it lacks empty."""
    match result:
        case ImportFailed():
            return RagPipelineImportFields(
                id=result.import_id,
                status=ImportStatus.FAILED,
                pipeline_id=None,
                dataset_id=None,
                current_dsl_version=result.current_dsl_version,
                imported_dsl_version="",
                error=result.error,
            )
        case ImportPending():
            return RagPipelineImportFields(
                id=result.import_id,
                status=ImportStatus.PENDING,
                pipeline_id=result.pipeline_id,
                dataset_id=None,
                current_dsl_version=result.current_dsl_version,
                imported_dsl_version=result.imported_dsl_version,
                error="",
            )
        case ImportCompleted():
            return RagPipelineImportFields(
                id=result.import_id,
                status=result.status,
                pipeline_id=result.pipeline_id,
                dataset_id=result.dataset_id,
                current_dsl_version=result.current_dsl_version,
                imported_dsl_version=result.imported_dsl_version,
                error="",
            )
