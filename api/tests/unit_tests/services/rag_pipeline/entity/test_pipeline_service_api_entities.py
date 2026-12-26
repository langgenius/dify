import pytest
from pydantic import ValidationError

from services.rag_pipeline.entity.pipeline_service_api_entities import (
    PipelineRunApiEntity,
)


def test_pipeline_run_api_entity_requires_start_node_id() -> None:
    with pytest.raises(ValidationError):
        PipelineRunApiEntity.model_validate(
            {
                "inputs": {"q": "hello"},
                "datasource_type": "local_file",
                "datasource_info_list": [{"id": "ds-1"}],
                "is_published": True,
                "response_mode": "streaming",
            }
        )
