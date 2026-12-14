"""Creating a knowledge base from a DSL: the import, then who may see what it created."""

from dataclasses import dataclass, field

import pytest

from machinery.context import RequestContext
from services.entities.dsl_import_status import ImportStatus
from services.rag_pipeline.dataset_from_dsl import CreateDatasetFromDslCommand, PipelineDatasetFromDslService
from services.rag_pipeline.dsl.contracts import (
    DatasetIconChoice,
    ImportCompleted,
    ImportFailed,
    ImportPending,
    PipelineImportResult,
)
from tests.helpers.unit.services.pipeline_dsl_fakes import request_context

ICON = DatasetIconChoice(icon="📊", icon_type="emoji")
COMMAND = CreateDatasetFromDslCommand(yaml_content="version: 0.1.0", icon=ICON)
COMPLETED = ImportCompleted(
    import_id="import-1",
    status=ImportStatus.COMPLETED,
    pipeline_id="pipeline-1",
    dataset_id="dataset-1",
    dataset_created=True,
    imported_dsl_version="0.1.0",
    current_dsl_version="0.1.0",
)


@dataclass
class RecordingImporter:
    result: PipelineImportResult
    events: list[str]
    imported: list[tuple[RequestContext, str, DatasetIconChoice]] = field(default_factory=list)

    def import_as_new_dataset(
        self, context: RequestContext, *, yaml_content: str, icon: DatasetIconChoice
    ) -> PipelineImportResult:
        self.events.append("import")
        self.imported.append((context, yaml_content, icon))
        return self.result


def test_the_new_knowledge_base_is_restricted_to_its_creator_after_the_import() -> None:
    events: list[str] = []
    restricted: list[tuple[RequestContext, str]] = []

    def restrict(context: RequestContext, dataset_id: str) -> None:
        events.append("restrict")
        restricted.append((context, dataset_id))

    importer = RecordingImporter(COMPLETED, events)

    result = PipelineDatasetFromDslService(importer=importer, restrict_to_creator=restrict).create(
        request_context(), COMMAND
    )

    assert result == COMPLETED
    assert importer.imported == [(request_context(), "version: 0.1.0", ICON)]
    assert restricted == [(request_context(), "dataset-1")]
    assert events == ["import", "restrict"]


@pytest.mark.parametrize(
    "result",
    [
        ImportFailed(import_id="import-1", error="Invalid YAML format: boom", current_dsl_version="0.1.0"),
        ImportPending(
            import_id="import-1", pipeline_id=None, imported_dsl_version="0.2.0", current_dsl_version="0.1.0"
        ),
    ],
    ids=["failed", "pending"],
)
def test_an_import_that_created_nothing_restricts_nothing(result: PipelineImportResult) -> None:
    restricted: list[tuple[RequestContext, str]] = []

    def restrict(context: RequestContext, dataset_id: str) -> None:
        restricted.append((context, dataset_id))

    service = PipelineDatasetFromDslService(importer=RecordingImporter(result, []), restrict_to_creator=restrict)

    assert service.create(request_context(), COMMAND) == result
    assert restricted == []
