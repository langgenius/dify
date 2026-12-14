import json

import pytest
from kombu import serialization

from core.entities.knowledge_entities import PipelineDataset
from services.rag_pipeline.publication_contracts import PipelineIndexAction
from services.workflow.execution.ports import PipelineDatasetSnapshot


def test_pipeline_response_projects_only_public_fields_from_the_execution_snapshot() -> None:
    dataset = PipelineDatasetSnapshot(
        id="dataset-1",
        tenant_id="tenant-1",
        name="Knowledge base",
        description=None,
        chunk_structure="parent-child",
        built_in_field_enabled=True,
    )

    response = PipelineDataset.model_validate(dataset, from_attributes=True)

    assert json.loads(response.model_dump_json()) == {
        "id": "dataset-1",
        "name": "Knowledge base",
        "description": "",
        "chunk_structure": "parent-child",
    }


@pytest.mark.parametrize(
    ("action", "wire_value"), [(PipelineIndexAction.ADD, "add"), (PipelineIndexAction.UPDATE, "update")]
)
def test_pipeline_index_actions_survive_the_celery_json_transport(action: PipelineIndexAction, wire_value: str) -> None:
    content_type, encoding, body = serialization.dumps(("dataset-1", action), serializer="json")

    assert serialization.loads(body, content_type, encoding) == ["dataset-1", wire_value]
