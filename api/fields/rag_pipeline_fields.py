"""Response models for knowledge pipeline endpoints."""

from typing import Self

from fields.base import ResponseModel
from services.rag_pipeline.dsl.contracts import (
    CURRENT_PIPELINE_DSL_VERSION,
    ImportCompleted,
    ImportFailed,
    ImportPending,
    ImportStatus,
    PipelineImportResult,
)


class RagPipelineImportResponse(ResponseModel):
    id: str
    status: ImportStatus
    pipeline_id: str | None = None
    dataset_id: str | None = None
    current_dsl_version: str
    imported_dsl_version: str
    error: str = ""

    @classmethod
    def from_result(cls, result: PipelineImportResult) -> Self:
        """Present an import result. Each variant fills only the fields it has; the rest keep their defaults."""
        match result:
            case ImportFailed():
                return cls(
                    id=result.import_id,
                    status=ImportStatus.FAILED,
                    current_dsl_version=CURRENT_PIPELINE_DSL_VERSION,
                    imported_dsl_version="",
                    error=result.error,
                )
            case ImportPending():
                return cls(
                    id=result.import_id,
                    status=ImportStatus.PENDING,
                    pipeline_id=result.pipeline_id,
                    current_dsl_version=CURRENT_PIPELINE_DSL_VERSION,
                    imported_dsl_version=result.imported_dsl_version,
                )
            case ImportCompleted():
                return cls(
                    id=result.import_id,
                    status=result.status,
                    pipeline_id=result.pipeline_id,
                    dataset_id=result.dataset_id,
                    current_dsl_version=CURRENT_PIPELINE_DSL_VERSION,
                    imported_dsl_version=result.imported_dsl_version,
                )
