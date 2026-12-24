"""The response fields each pipeline import result is presented with."""

import pytest

from fields.rag_pipeline_fields import RagPipelineImportResponse, rag_pipeline_import_fields
from libs.helper import dump_response
from services.entities.dsl_import_status import ImportStatus
from services.rag_pipeline.dsl.contracts import ImportCompleted, ImportFailed, ImportPending, PipelineImportResult


@pytest.mark.parametrize(
    ("result", "body"),
    [
        pytest.param(
            ImportFailed(import_id="import-1", error="Pipeline not found", current_dsl_version="0.1.0"),
            {
                "id": "import-1",
                "status": "failed",
                "pipeline_id": None,
                "dataset_id": None,
                "current_dsl_version": "0.1.0",
                "imported_dsl_version": "",
                "error": "Pipeline not found",
            },
            id="failed",
        ),
        pytest.param(
            ImportPending(
                import_id="import-1",
                pipeline_id="pipeline-1",
                imported_dsl_version="0.2.0",
                current_dsl_version="0.1.0",
            ),
            {
                "id": "import-1",
                "status": "pending",
                "pipeline_id": "pipeline-1",
                "dataset_id": None,
                "current_dsl_version": "0.1.0",
                "imported_dsl_version": "0.2.0",
                "error": "",
            },
            id="pending",
        ),
        pytest.param(
            ImportCompleted(
                import_id="import-1",
                status=ImportStatus.COMPLETED_WITH_WARNINGS,
                pipeline_id="pipeline-1",
                dataset_id="dataset-1",
                dataset_created=True,
                imported_dsl_version="0.0.9",
                current_dsl_version="0.1.0",
            ),
            {
                "id": "import-1",
                "status": "completed-with-warnings",
                "pipeline_id": "pipeline-1",
                "dataset_id": "dataset-1",
                "current_dsl_version": "0.1.0",
                "imported_dsl_version": "0.0.9",
                "error": "",
            },
            id="completed",
        ),
    ],
)
def test_an_import_result_serializes_to_the_established_body(
    result: PipelineImportResult, body: dict[str, object]
) -> None:
    assert dump_response(RagPipelineImportResponse, rag_pipeline_import_fields(result)) == body
