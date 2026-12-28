from collections.abc import Mapping
from typing import cast

import pytest
from sqlalchemy.orm import Session

from core.app.app_config.easy_ui_based_app.dataset.manager import DatasetConfigManager
from core.app.app_config.entities import (
    DatasetEntity,
    DatasetRetrieveConfigEntity,
    MetadataFilteringCondition,
    ModelConfig,
)
from core.entities.agent_entities import PlanningStrategy
from graphon.model_runtime.entities.llm_entities import LLMMode
from models.dataset import Dataset
from models.model import AppMode, AppModelConfigDict
from services.knowledge.entities.metadata import Condition

DATASET_ID = "b2d5f0a4-6a53-4c0e-8f0a-3f1f7d0f2c11"
OTHER_DATASET_ID = "0a7c1f5e-1d0b-4a56-9d3e-8f6b2c4e9a22"


def _app_model_config(config: Mapping[str, object]) -> AppModelConfigDict:
    """App model configs are JSON loaded from the database; these tests build partial ones."""
    return cast(AppModelConfigDict, config)


def _dataset_configs(**settings: object) -> dict[str, object]:
    """Build dataset settings that select one enabled dataset."""
    return {
        **settings,
        "datasets": {"strategy": "router", "datasets": [{"dataset": {"id": DATASET_ID, "enabled": True}}]},
    }


# ==============================
# convert tests
# ==============================


class TestDatasetConfigManagerConvert:
    def test_convert_returns_none_when_no_datasets(self) -> None:
        config = {"dataset_configs": {"datasets": {"datasets": list[object]()}}}
        result = DatasetConfigManager.convert(_app_model_config(config))
        assert result is None

    def test_convert_single_retrieval(self) -> None:
        config = {"dataset_query_variable": "query", "dataset_configs": _dataset_configs(retrieval_model="single")}

        result = DatasetConfigManager.convert(_app_model_config(config))

        assert result == DatasetEntity(
            dataset_ids=[DATASET_ID],
            retrieve_config=DatasetRetrieveConfigEntity(
                query_variable="query", retrieve_strategy=DatasetRetrieveConfigEntity.RetrieveStrategy.SINGLE
            ),
        )

    def test_convert_single_with_metadata_configs(self) -> None:
        config = {
            "dataset_query_variable": "query",
            "dataset_configs": _dataset_configs(
                retrieval_model="single",
                metadata_filtering_mode="manual",
                metadata_model_config={"provider": "openai", "name": "gpt-4o", "mode": "chat"},
                metadata_filtering_conditions={"logical_operator": "or", "conditions": list[object]()},
            ),
        }

        result = DatasetConfigManager.convert(_app_model_config(config))

        assert result == DatasetEntity(
            dataset_ids=[DATASET_ID],
            retrieve_config=DatasetRetrieveConfigEntity(
                query_variable="query",
                retrieve_strategy=DatasetRetrieveConfigEntity.RetrieveStrategy.SINGLE,
                metadata_filtering_mode="manual",
                metadata_model_config=ModelConfig(provider="openai", name="gpt-4o", mode=LLMMode.CHAT),
                metadata_filtering_conditions=MetadataFilteringCondition(logical_operator="or", conditions=[]),
            ),
        )

    def test_convert_multiple_defaults(self) -> None:
        config = {"dataset_configs": _dataset_configs(retrieval_model="multiple")}

        result = DatasetConfigManager.convert(_app_model_config(config))

        assert result == DatasetEntity(
            dataset_ids=[DATASET_ID],
            retrieve_config=DatasetRetrieveConfigEntity(
                query_variable=None,
                retrieve_strategy=DatasetRetrieveConfigEntity.RetrieveStrategy.MULTIPLE,
                top_k=4,
                score_threshold=None,
                rerank_mode="reranking_model",
                reranking_enabled=True,
                metadata_filtering_mode="disabled",
            ),
        )

    @pytest.mark.parametrize(
        ("threshold_settings", "expected_threshold"),
        [
            ({"score_threshold": 0.8, "score_threshold_enabled": True}, 0.8),
            ({"score_threshold": 0, "score_threshold_enabled": True}, 0.0),
            ({"score_threshold": 0.8, "score_threshold_enabled": False}, None),
            ({"score_threshold": 0.8}, None),
        ],
        ids=["enabled", "zero", "disabled", "switch-missing"],
    )
    def test_convert_multiple_with_score_threshold(
        self, threshold_settings: dict[str, float | bool], expected_threshold: float | None
    ) -> None:
        config = {
            "dataset_query_variable": "query",
            "dataset_configs": _dataset_configs(retrieval_model="multiple", top_k=5, **threshold_settings),
        }

        result = DatasetConfigManager.convert(_app_model_config(config))

        assert result == DatasetEntity(
            dataset_ids=[DATASET_ID],
            retrieve_config=DatasetRetrieveConfigEntity(
                query_variable="query",
                retrieve_strategy=DatasetRetrieveConfigEntity.RetrieveStrategy.MULTIPLE,
                top_k=5,
                score_threshold=expected_threshold,
            ),
        )

    def test_convert_multiple_with_reranking_and_metadata(self) -> None:
        config = {
            "dataset_configs": _dataset_configs(
                retrieval_model="multiple",
                reranking_enabled=False,
                reranking_mode="weighted_score",
                reranking_model={"reranking_provider_name": "cohere", "reranking_model_name": "rerank-v3"},
                weights={
                    "vector_setting": {
                        "vector_weight": 0.65,
                        "embedding_provider_name": "openai",
                        "embedding_model_name": "text-embedding-3-small",
                    },
                    "keyword_setting": {"keyword_weight": 0.35},
                },
                metadata_filtering_mode="automatic",
                metadata_model_config={"provider": "openai", "name": "gpt-4o", "mode": "completion"},
                metadata_filtering_conditions={
                    "logical_operator": "and",
                    "conditions": [{"name": "author", "comparison_operator": "is", "value": "Ann"}],
                },
            )
        }

        result = DatasetConfigManager.convert(_app_model_config(config))

        assert result == DatasetEntity(
            dataset_ids=[DATASET_ID],
            retrieve_config=DatasetRetrieveConfigEntity(
                query_variable=None,
                retrieve_strategy=DatasetRetrieveConfigEntity.RetrieveStrategy.MULTIPLE,
                top_k=4,
                score_threshold=None,
                rerank_mode="weighted_score",
                reranking_model={"reranking_provider_name": "cohere", "reranking_model_name": "rerank-v3"},
                weights={
                    "vector_setting": {
                        "vector_weight": 0.65,
                        "embedding_provider_name": "openai",
                        "embedding_model_name": "text-embedding-3-small",
                    },
                    "keyword_setting": {"keyword_weight": 0.35},
                },
                reranking_enabled=False,
                metadata_filtering_mode="automatic",
                metadata_model_config=ModelConfig(provider="openai", name="gpt-4o", mode=LLMMode.COMPLETION),
                metadata_filtering_conditions=MetadataFilteringCondition(
                    logical_operator="and",
                    conditions=[Condition(name="author", comparison_operator="is", value="Ann")],
                ),
            ),
        )

    def test_convert_agent_mode_disabled_tool(self) -> None:
        config = {
            "agent_mode": {
                "enabled": True,
                "tools": [{"dataset": {"id": DATASET_ID, "enabled": False}}],
            }
        }
        result = DatasetConfigManager.convert(_app_model_config(config))
        assert result is None

    def test_convert_dataset_configs_none(self) -> None:
        config: dict[str, object] = {"dataset_configs": None}
        with pytest.raises(TypeError):
            DatasetConfigManager.convert(_app_model_config(config))

    def test_convert_agent_mode_old_style(self) -> None:
        config = {
            "agent_mode": {
                "enabled": True,
                "tools": [{"dataset": {"id": DATASET_ID, "enabled": True}}],
            }
        }

        result = DatasetConfigManager.convert(_app_model_config(config))

        assert result == DatasetEntity(
            dataset_ids=[DATASET_ID],
            retrieve_config=DatasetRetrieveConfigEntity(
                query_variable=None,
                retrieve_strategy=DatasetRetrieveConfigEntity.RetrieveStrategy.MULTIPLE,
                top_k=4,
                score_threshold=None,
            ),
        )

    def test_convert_collects_datasets_from_both_formats_in_order(self) -> None:
        config = {
            "dataset_configs": {
                "retrieval_model": "single",
                "datasets": {
                    "strategy": "router",
                    "datasets": [
                        {"dataset": {"id": DATASET_ID, "enabled": True}},
                        {"dataset": {"id": "disabled-dataset", "enabled": False}},
                        {"dataset": {"id": OTHER_DATASET_ID, "enabled": True}},
                    ],
                },
            },
            "agent_mode": {"enabled": True, "tools": [{"dataset": {"id": "agent-dataset", "enabled": True}}]},
        }

        result = DatasetConfigManager.convert(_app_model_config(config))

        assert result is not None
        assert result.dataset_ids == [DATASET_ID, OTHER_DATASET_ID, "agent-dataset"]

    @pytest.mark.parametrize(
        "dataset_entry",
        [
            {},
            {"invalid": {}},
            {"dataset": {"id": None, "enabled": True}},
            {"dataset": {"id": "", "enabled": False}},
            {"dataset": {"id": DATASET_ID, "enabled": False}},
            {"dataset": {"id": DATASET_ID}},
        ],
    )
    def test_convert_ignores_invalid_dataset_entries(self, dataset_entry: dict[str, object]) -> None:
        config = {
            "dataset_configs": {
                "retrieval_model": "multiple",
                "datasets": {"strategy": "router", "datasets": [dataset_entry]},
            }
        }
        result = DatasetConfigManager.convert(_app_model_config(config))
        assert result is None


# ==============================
# validate_and_set_defaults tests
# ==============================


class TestValidateAndSetDefaults:
    def test_validate_sets_defaults(self, unbound_session: Session) -> None:
        config: dict[str, object] = {}

        updated, fields = DatasetConfigManager.validate_and_set_defaults(
            "tenant1", AppMode.CHAT, config, unbound_session
        )

        assert updated == {
            "agent_mode": {"enabled": False, "tools": [], "strategy": "router"},
            "dataset_configs": {"retrieval_model": "single", "datasets": {"strategy": "router", "datasets": []}},
        }
        assert fields == ["agent_mode", "dataset_configs", "dataset_query_variable"]

    def test_validate_raises_when_dataset_configs_not_dict(self, unbound_session: Session) -> None:
        config = {"dataset_configs": "invalid"}
        with pytest.raises(AttributeError):
            DatasetConfigManager.validate_and_set_defaults("tenant1", AppMode.CHAT, config, unbound_session)

    def test_validate_requires_query_variable_in_completion_mode(self, unbound_session: Session) -> None:
        config: dict[str, object] = {"dataset_configs": _dataset_configs()}
        with pytest.raises(ValueError, match="^Dataset query variable is required when dataset is exist$"):
            DatasetConfigManager.validate_and_set_defaults("tenant1", AppMode.COMPLETION, config, unbound_session)


# ==============================
# extract_dataset_config_for_legacy_compatibility tests
# ==============================


class TestExtractDatasetConfigForLegacyCompatibility:
    def test_extract_sets_defaults(self, unbound_session: Session) -> None:
        config: dict[str, object] = {}
        result = DatasetConfigManager.extract_dataset_config_for_legacy_compatibility(
            "tenant1", AppMode.CHAT, config, unbound_session
        )
        assert result == {"agent_mode": {"enabled": False, "tools": [], "strategy": "router"}}

    @pytest.mark.parametrize(
        ("agent_mode", "error"),
        [
            ("invalid", "agent_mode must be of object type"),
            ({"enabled": "yes"}, "enabled in agent_mode must be of boolean type"),
            ({"enabled": True, "tools": "invalid"}, "tools in agent_mode must be a list of objects"),
            (
                {
                    "enabled": True,
                    "strategy": PlanningStrategy.ROUTER,
                    "tools": [{"dataset": {"id": "not-a-uuid", "enabled": True}}],
                },
                "id in dataset must be of UUID type",
            ),
        ],
        ids=["agent-mode", "enabled", "tools", "dataset-id"],
    )
    def test_extract_invalid_config_raises(
        self, agent_mode: dict[str, object] | str, error: str, unbound_session: Session
    ) -> None:
        config: dict[str, object] = {"agent_mode": agent_mode}
        with pytest.raises(ValueError, match=f"^{error}$"):
            DatasetConfigManager.extract_dataset_config_for_legacy_compatibility(
                "tenant1", AppMode.CHAT, config, unbound_session
            )

    def test_extract_accepts_only_datasets_of_the_tenant(self, sqlite_session: Session) -> None:
        sqlite_session.add_all(
            [
                Dataset(id=DATASET_ID, tenant_id="tenant1", name="Test Dataset", created_by="account-1"),
                Dataset(id=OTHER_DATASET_ID, tenant_id="tenant2", name="Other Dataset", created_by="account-2"),
            ]
        )
        sqlite_session.commit()

        def extract(tenant_id: str, dataset_id: str) -> object:
            config: dict[str, object] = {
                "agent_mode": {
                    "enabled": True,
                    "strategy": PlanningStrategy.ROUTER,
                    "tools": [{"dataset": {"id": dataset_id, "enabled": True}}],
                }
            }
            return DatasetConfigManager.extract_dataset_config_for_legacy_compatibility(
                tenant_id, AppMode.CHAT, config, sqlite_session
            )

        for tenant_id, dataset_id in (("tenant1", DATASET_ID), ("tenant2", OTHER_DATASET_ID)):
            assert extract(tenant_id, dataset_id) == {
                "agent_mode": {
                    "enabled": True,
                    "strategy": "router",
                    "tools": [{"dataset": {"id": dataset_id, "enabled": True}}],
                }
            }
        for tenant_id, dataset_id in (("tenant1", OTHER_DATASET_ID), ("tenant2", DATASET_ID)):
            with pytest.raises(ValueError, match="^Dataset ID does not exist, please check your permission\\.$"):
                extract(tenant_id, dataset_id)

    def test_skips_empty_tool_entry(self, unbound_session: Session) -> None:
        # A malformed empty tool dict in agent_mode.tools must be skipped, not
        # crash with `IndexError` on `list(tool.keys())[0]`. The sibling
        # convert() already guards this with `if len(tool) == 1`.
        config = {
            "agent_mode": {
                "enabled": True,
                "strategy": PlanningStrategy.ROUTER,
                "tools": [dict[str, object]()],
            }
        }

        result = DatasetConfigManager.extract_dataset_config_for_legacy_compatibility(
            "tenant1", AppMode.CHAT, config, unbound_session
        )

        assert result["agent_mode"]["tools"] == [{}]


# ==============================
# is_dataset_exists tests
# ==============================


class TestIsDatasetExists:
    def test_dataset_exists_only_for_its_tenant(self, sqlite_session: Session) -> None:
        assert not DatasetConfigManager.is_dataset_exists("tenant1", DATASET_ID, sqlite_session)

        sqlite_session.add(Dataset(id=DATASET_ID, tenant_id="tenant1", name="Test Dataset", created_by="account-1"))
        sqlite_session.commit()

        assert DatasetConfigManager.is_dataset_exists("tenant1", DATASET_ID, sqlite_session)
        assert not DatasetConfigManager.is_dataset_exists("tenant2", DATASET_ID, sqlite_session)
        assert not DatasetConfigManager.is_dataset_exists("tenant1", OTHER_DATASET_ID, sqlite_session)
