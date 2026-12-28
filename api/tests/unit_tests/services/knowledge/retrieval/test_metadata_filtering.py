from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from graphon.model_runtime.entities.llm_entities import LLMMode, LLMUsage
from graphon.nodes.llm.entities import ModelConfig
from models.dataset import DatasetMetadata
from repositories.knowledge.retrieval_source_repository import SQLAlchemyRetrievalRepository
from services.knowledge.retrieval.metadata_filtering import MetadataFilterPlanner
from services.knowledge.retrieval.retrieval import RetrievalMetadataField
from services.knowledge.retrieval.routing_model import RoutingModelConfig


def test_automatic_filters_normalizes_time_values(sqlite_session_factory: sessionmaker[Session]) -> None:
    """A date the model answers with must be converted to the stored Unix timestamp."""
    tenant_id = str(uuid4())
    dataset_id = str(uuid4())
    user_id = str(uuid4())
    with sqlite_session_factory.begin() as session:
        session.add(
            DatasetMetadata(
                tenant_id=tenant_id,
                dataset_id=dataset_id,
                type="time",
                name="release_date",
                created_by=user_id,
            )
        )

    repository = SQLAlchemyRetrievalRepository(session_factory=sqlite_session_factory)
    planner = MetadataFilterPlanner(repository=repository)
    model_instance = Mock()
    model_instance.invoke_llm.return_value = iter([Mock()])
    routing_config = RoutingModelConfig(mode="chat", parameters={}, stop=[])
    usage = LLMUsage.from_metadata({"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2})

    with (
        patch.object(planner, "_fetch_model_config", return_value=(model_instance, routing_config)),
        patch.object(planner, "_prompt", return_value=(["prompt"], [])) as mock_prompt,
        patch.object(planner, "_invoke_result", return_value=("{}", usage)),
        patch("services.knowledge.retrieval.metadata_filtering.parse_and_check_json_markdown") as mock_parse,
    ):
        mock_parse.return_value = {
            "metadata_map": [
                {
                    "metadata_field_name": "release_date",
                    "metadata_field_value": "2024-01-01T00:00:00+00:00",
                    "comparison_operator": "after",
                },
                {
                    "metadata_field_name": "release_date",
                    "metadata_field_value": "sometime last year",
                    "comparison_operator": "after",
                },
            ]
        }
        filters, returned_usage = planner._automatic_filters(
            dataset_ids=[dataset_id],
            query="what was released after 2024-01-01?",
            tenant_id=tenant_id,
            user_id=user_id,
            model=ModelConfig(provider="openai", name="gpt", mode=LLMMode.CHAT),
        )

    # The parsable date becomes a timestamp; the unparsable one is dropped instead of
    # being compared against the numeric value and failing the query.
    assert filters == [{"metadata_name": "release_date", "value": 1704067200.0, "condition": "after"}]
    assert returned_usage == usage
    # The field type has to reach the prompt, otherwise the model cannot know the expected format.
    assert mock_prompt.call_args.kwargs["metadata_fields"] == [{"name": "release_date", "type": "time"}]


@pytest.mark.parametrize(
    ("metadata_type", "value", "expected"),
    [
        ("string", "2024-01-01", "2024-01-01"),
        ("number", "9", "9"),
        ("time", 1704067200, 1704067200),
        ("time", 1704067200.0, 1704067200.0),
        ("time", "2024-01-01T00:00:00+00:00", 1704067200.0),
        ("time", "not a date", None),
        ("time", True, None),
        ("time", None, None),
    ],
)
def test_normalize_metadata_filter_value(metadata_type: str, value: object, expected: object) -> None:
    assert MetadataFilterPlanner._normalize_metadata_filter_value(metadata_type, value) == expected


def test_list_metadata_fields_scopes_by_tenant_and_dataset(sqlite_session_factory: sessionmaker[Session]) -> None:
    tenant_id = str(uuid4())
    other_tenant_id = str(uuid4())
    dataset_id = str(uuid4())
    other_dataset_id = str(uuid4())
    user_id = str(uuid4())

    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                DatasetMetadata(
                    tenant_id=tenant_id,
                    dataset_id=dataset_id,
                    type="time",
                    name="release_date",
                    created_by=user_id,
                ),
                DatasetMetadata(
                    tenant_id=other_tenant_id,
                    dataset_id=dataset_id,
                    type="string",
                    name="wrong_tenant",
                    created_by=user_id,
                ),
                DatasetMetadata(
                    tenant_id=tenant_id,
                    dataset_id=other_dataset_id,
                    type="number",
                    name="wrong_dataset",
                    created_by=user_id,
                ),
            ]
        )

    repository = SQLAlchemyRetrievalRepository(session_factory=sqlite_session_factory)
    assert repository.list_metadata_fields(tenant_id=tenant_id, dataset_ids=[dataset_id]) == [
        RetrievalMetadataField(name="release_date", type="time")
    ]
    assert repository.list_metadata_fields(tenant_id=tenant_id, dataset_ids=[]) == []
