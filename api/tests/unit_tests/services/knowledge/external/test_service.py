"""Tests for external knowledge API, binding, and dataset persistence.

Database-facing cases persist the minimum required ``TypeBase`` tables through
the shared SQLite fixture, including cross-tenant rows. Provider probes and
retrieval calls are covered in ``test_adapters.py``.
"""

import json
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from constants import HIDDEN_VALUE
from models.dataset import Dataset, ExternalKnowledgeApis, ExternalKnowledgeBindings
from repositories.knowledge.external_repository import SQLAlchemyExternalKnowledgeRepository
from services.errors.dataset import DatasetNameDuplicateError
from services.errors.knowledge_retrieval import (
    ExternalTemplateConcurrentUpdateError,
    ExternalTemplateNotFoundError,
)
from services.knowledge.entities.external import ExternalDatasetCreatePayload
from services.knowledge.entities.resource_scope import DatasetRef


def _make_external_knowledge_api(
    *,
    api_id: str = "api-123",
    tenant_id: str = "tenant-123",
    name: str = "Test API",
    api_key: str = "test-key-123",
) -> ExternalKnowledgeApis:
    api = ExternalKnowledgeApis(
        tenant_id=tenant_id,
        created_by="user-123",
        updated_by="user-123",
        name=name,
        description="Test description",
        settings=json.dumps({"endpoint": "https://api.example.com", "api_key": api_key}),
    )
    api.id = api_id
    return api


def _make_dataset(
    *,
    dataset_id: str = "dataset-123",
    tenant_id: str = "tenant-123",
    name: str = "Test Dataset",
) -> Dataset:
    return Dataset(
        id=dataset_id,
        tenant_id=tenant_id,
        name=name,
        description="",
        provider="external",
        retrieval_model={},
        created_by="user-123",
        maintainer="user-123",
    )


def _make_external_knowledge_binding(
    *,
    binding_id: str = "binding-123",
    tenant_id: str = "tenant-123",
    dataset_id: str = "dataset-123",
    external_knowledge_api_id: str = "api-123",
    external_knowledge_id: str = "knowledge-123",
) -> ExternalKnowledgeBindings:
    binding = ExternalKnowledgeBindings(
        tenant_id=tenant_id,
        dataset_id=dataset_id,
        external_knowledge_api_id=external_knowledge_api_id,
        external_knowledge_id=external_knowledge_id,
        created_by="user-123",
    )
    binding.id = binding_id
    return binding


def _add_and_commit(session: Session, *objects: object) -> None:
    """Persist rows so service methods exercise real SQLAlchemy queries."""
    session.add_all(objects)
    session.commit()


def _repository(session: Session) -> SQLAlchemyExternalKnowledgeRepository:
    return SQLAlchemyExternalKnowledgeRepository(
        session_factory=sessionmaker(bind=session.get_bind(), expire_on_commit=False)
    )


class TestExternalDatasetServiceGetAPIs:
    """Exercise API filtering, ordering, pagination, and tenant scope through SQLite."""

    def test_list_templates_materializes_only_tenant_scoped_dataset_bindings(self, sqlite_session: Session) -> None:
        template = _make_external_knowledge_api(api_id="api-current")
        dataset = _make_dataset()
        foreign_dataset = _make_dataset(
            dataset_id="dataset-foreign",
            tenant_id="tenant-foreign",
            name="Foreign Dataset",
        )
        binding = _make_external_knowledge_binding(
            external_knowledge_api_id=template.id,
            dataset_id=dataset.id,
        )
        foreign_binding = _make_external_knowledge_binding(
            binding_id="binding-foreign",
            tenant_id="tenant-foreign",
            external_knowledge_api_id=template.id,
            dataset_id=foreign_dataset.id,
            external_knowledge_id="knowledge-foreign",
        )
        _add_and_commit(sqlite_session, template, dataset, foreign_dataset, binding, foreign_binding)

        result = _repository(sqlite_session).list_templates("tenant-123", page=1, limit=10, keyword=None)

        assert result["data"][0]["dataset_bindings"] == [{"id": dataset.id, "name": dataset.name}]

    def test_get_external_knowledge_apis_paginates_in_descending_order_and_scopes_tenant(
        self, sqlite_session: Session
    ) -> None:
        apis = []
        for index in range(15):
            api = _make_external_knowledge_api(
                api_id=f"api-{index:02d}",
                name=f"API {index:02d}",
            )
            api.created_at = datetime(2024, 1, index + 1, 12, 0)
            apis.append(api)
        foreign_api = _make_external_knowledge_api(
            api_id="api-foreign",
            tenant_id="tenant-foreign",
            name="Foreign API",
        )
        foreign_api.created_at = datetime(2025, 1, 1, 12, 0)
        _add_and_commit(sqlite_session, *apis, foreign_api)

        result = _repository(sqlite_session).list_templates("tenant-123", page=2, limit=5, keyword=None)

        assert result["total"] == 15
        assert [api["id"] for api in result["data"]] == ["api-09", "api-08", "api-07", "api-06", "api-05"]
        assert all(api["tenant_id"] == "tenant-123" for api in result["data"])

    @pytest.mark.parametrize(
        ("search", "expected_names"),
        [
            ("PRODUCTION", {"Production API", "production backup"}),
            ("v2.0", {"API-v2.0 (beta)"}),
        ],
    )
    def test_get_external_knowledge_apis_filters_names_case_insensitively(
        self, sqlite_session: Session, search: str, expected_names: set[str]
    ) -> None:
        _add_and_commit(
            sqlite_session,
            _make_external_knowledge_api(api_id="api-production", name="Production API"),
            _make_external_knowledge_api(api_id="api-backup", name="production backup"),
            _make_external_knowledge_api(api_id="api-versioned", name="API-v2.0 (beta)"),
            _make_external_knowledge_api(api_id="api-unrelated", name="Staging API"),
            _make_external_knowledge_api(
                api_id="api-foreign",
                tenant_id="tenant-foreign",
                name="Production foreign",
            ),
        )

        result = _repository(sqlite_session).list_templates("tenant-123", page=1, limit=10, keyword=search)

        assert result["total"] == len(expected_names)
        assert {api["name"] for api in result["data"]} == expected_names

    def test_get_external_knowledge_apis_returns_empty_page(self, sqlite_session: Session) -> None:
        _add_and_commit(
            sqlite_session,
            _make_external_knowledge_api(api_id="api-foreign", tenant_id="tenant-foreign"),
        )

        result = _repository(sqlite_session).list_templates("tenant-123", page=1, limit=10, keyword=None)

        assert result["data"] == []
        assert result["total"] == 0

    def test_get_external_knowledge_apis_caps_page_size_at_one_hundred(self, sqlite_session: Session) -> None:
        _add_and_commit(
            sqlite_session,
            *[_make_external_knowledge_api(api_id=f"api-{index:03d}", name=f"API {index:03d}") for index in range(101)],
        )

        result = _repository(sqlite_session).list_templates("tenant-123", page=1, limit=1000, keyword=None)

        assert len(result["data"]) == 100
        assert result["total"] == 101


def test_get_template_returns_only_the_requested_row_of_the_tenant(sqlite_session: Session) -> None:
    api = _make_external_knowledge_api()
    api.created_at = datetime(2024, 1, 1, 12, 0)
    _add_and_commit(sqlite_session, _make_external_knowledge_api(api_id="api-foreign", tenant_id="tenant-foreign"), api)
    repository = _repository(sqlite_session)

    assert repository.get_template("tenant-123", "api-123") == {
        "id": "api-123",
        "tenant_id": "tenant-123",
        "name": "Test API",
        "description": "Test description",
        "settings": {"endpoint": "https://api.example.com", "api_key": "test-key-123"},
        "dataset_bindings": [],
        "created_by": "user-123",
        "created_at": "2024-01-01T12:00:00",
    }
    assert repository.get_template("tenant-123", "nonexistent-id") is None
    assert repository.get_template("tenant-123", "api-foreign") is None


class TestExternalDatasetServiceUpdateAPI:
    """Test update_template operations."""

    @patch("repositories.knowledge.external_repository.naive_utc_now")
    def test_update_external_knowledge_api_success(self, mock_now: MagicMock, sqlite_session: Session) -> None:
        current_time = datetime(2024, 1, 2, 12, 0)
        mock_now.return_value = current_time
        _add_and_commit(sqlite_session, _make_external_knowledge_api())

        result = _repository(sqlite_session).update_template(
            tenant_id="tenant-123",
            user_id="user-456",
            template_id="api-123",
            name="Updated API",
            settings={"endpoint": "https://new.example.com", "api_key": "new-key"},
            expected_api_key=None,
        )

        assert result["name"] == "Updated API"
        sqlite_session.expire_all()
        persisted = sqlite_session.get_one(ExternalKnowledgeApis, "api-123")
        assert persisted.name == "Updated API"
        assert persisted.settings_dict == {"endpoint": "https://new.example.com", "api_key": "new-key"}
        assert persisted.created_by == "user-123"
        assert persisted.updated_by == "user-456"
        assert persisted.updated_at == current_time

    def test_update_external_knowledge_api_preserve_hidden_api_key(self, sqlite_session: Session) -> None:
        _add_and_commit(sqlite_session, _make_external_knowledge_api(api_key="original-secret-key"))

        result = _repository(sqlite_session).update_template(
            tenant_id="tenant-123",
            user_id="user-123",
            template_id="api-123",
            name="Updated API",
            settings={"endpoint": "https://api.example.com", "api_key": HIDDEN_VALUE},
            expected_api_key="original-secret-key",
        )

        assert result["settings"] == {"endpoint": "https://api.example.com", "api_key": "original-secret-key"}

    def test_masked_update_rejects_a_stale_secret_snapshot(self, sqlite_session: Session) -> None:
        _add_and_commit(sqlite_session, _make_external_knowledge_api(api_key="new-secret"))

        with pytest.raises(ExternalTemplateConcurrentUpdateError):
            _repository(sqlite_session).update_template(
                tenant_id="tenant-123",
                user_id="user-123",
                template_id="api-123",
                name="Updated API",
                settings={"endpoint": "https://api.example.com", "api_key": HIDDEN_VALUE},
                expected_api_key="old-secret",
            )

        sqlite_session.expire_all()
        persisted = sqlite_session.get_one(ExternalKnowledgeApis, "api-123")
        assert persisted.name == "Test API"
        assert persisted.settings_dict == {"endpoint": "https://api.example.com", "api_key": "new-secret"}

    @pytest.mark.parametrize(
        ("tenant_id", "template_id"), [("tenant-123", "nonexistent-id"), ("wrong-tenant", "api-123")]
    )
    def test_update_rejects_missing_or_foreign_template(
        self, sqlite_session: Session, tenant_id: str, template_id: str
    ) -> None:
        _add_and_commit(sqlite_session, _make_external_knowledge_api())

        with pytest.raises(ExternalTemplateNotFoundError):
            _repository(sqlite_session).update_template(
                tenant_id=tenant_id,
                user_id="user-123",
                template_id=template_id,
                name="Updated API",
                settings={"endpoint": "https://api.example.com", "api_key": "key"},
                expected_api_key=None,
            )

        sqlite_session.expire_all()
        persisted = sqlite_session.get_one(ExternalKnowledgeApis, "api-123")
        assert persisted.name == "Test API"
        assert persisted.settings_dict == {"endpoint": "https://api.example.com", "api_key": "test-key-123"}


@pytest.mark.parametrize(("binding_count", "expected_in_use"), [(0, False), (1, True), (10, True)])
def test_template_usage_counts_only_own_bindings(
    sqlite_session: Session, binding_count: int, expected_in_use: bool
) -> None:
    _add_and_commit(
        sqlite_session,
        *[
            _make_external_knowledge_binding(binding_id=f"binding-{index}", dataset_id=f"dataset-{index}")
            for index in range(binding_count)
        ],
        _make_external_knowledge_binding(binding_id="binding-foreign", tenant_id="other-tenant"),
        _make_external_knowledge_binding(binding_id="binding-other-api", external_knowledge_api_id="api-other"),
    )

    in_use, count = _repository(sqlite_session).template_usage("tenant-123", "api-123")

    assert in_use is expected_in_use
    assert count == binding_count


class TestExternalDatasetServiceCreateDataset:
    """Test create_dataset operations."""

    @staticmethod
    def _create(session: Session, payload: ExternalDatasetCreatePayload) -> DatasetRef:
        return _repository(session).create_dataset(
            tenant_id="tenant-123",
            user_id="user-123",
            name=payload.name,
            description=payload.description or "",
            retrieval_model=payload.external_retrieval_model,
            template_id=payload.external_knowledge_api_id,
            external_knowledge_id=payload.external_knowledge_id,
        )

    def test_create_external_dataset_success_full(self, sqlite_session: Session) -> None:
        _add_and_commit(sqlite_session, _make_external_knowledge_api())

        result = self._create(
            sqlite_session,
            ExternalDatasetCreatePayload(
                name="Test External Dataset",
                description="Comprehensive test description",
                external_knowledge_api_id="api-123",
                external_knowledge_id="knowledge-123",
                external_retrieval_model={"top_k": 5, "score_threshold": 0.7},
            ),
        )

        assert isinstance(result, DatasetRef)
        assert result.tenant_id == "tenant-123"
        sqlite_session.expire_all()
        dataset = sqlite_session.get_one(Dataset, result.dataset_id)
        assert dataset.tenant_id == "tenant-123"
        assert dataset.name == "Test External Dataset"
        assert dataset.description == "Comprehensive test description"
        assert dataset.provider == "external"
        assert dataset.retrieval_model == {"top_k": 5, "score_threshold": 0.7}
        assert dataset.created_by == "user-123"
        binding = sqlite_session.scalar(
            select(ExternalKnowledgeBindings).where(
                ExternalKnowledgeBindings.dataset_id == result.dataset_id,
                ExternalKnowledgeBindings.tenant_id == "tenant-123",
            )
        )
        assert binding is not None
        assert binding.external_knowledge_api_id == "api-123"
        assert binding.external_knowledge_id == "knowledge-123"

    def test_create_external_dataset_duplicate_name_error(self, sqlite_session: Session) -> None:
        _add_and_commit(sqlite_session, _make_dataset(name="Duplicate Dataset"))

        with pytest.raises(DatasetNameDuplicateError):
            self._create(
                sqlite_session,
                ExternalDatasetCreatePayload(
                    name="Duplicate Dataset",
                    external_knowledge_api_id="api-123",
                    external_knowledge_id="knowledge-123",
                ),
            )

    def test_create_external_dataset_api_not_found_error(self, sqlite_session: Session) -> None:
        with pytest.raises(ExternalTemplateNotFoundError):
            self._create(
                sqlite_session,
                ExternalDatasetCreatePayload(
                    name="Test Dataset",
                    external_knowledge_api_id="nonexistent-api",
                    external_knowledge_id="knowledge-123",
                ),
            )

    @pytest.mark.parametrize("missing", ["external_knowledge_id", "external_knowledge_api_id"])
    def test_create_external_dataset_payload_requires_binding_ids(self, missing: str) -> None:
        payload = {
            "name": "Test Dataset",
            "external_knowledge_api_id": "api-123",
            "external_knowledge_id": "knowledge-123",
        }
        del payload[missing]

        with pytest.raises(ValueError, match=f"1 validation error for ExternalDatasetCreatePayload\n{missing}\n"):
            ExternalDatasetCreatePayload.model_validate(payload)
