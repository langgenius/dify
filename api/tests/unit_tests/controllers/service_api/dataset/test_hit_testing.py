"""
Unit tests for Service API HitTesting controller.

Tests coverage for:
- HitTestingPayload Pydantic model validation
- HitTestingApi endpoint (success and error paths via direct method calls)

Strategy:
- ``HitTestingApi.post`` is decorated with ``@cloud_edition_billing_rate_limit_check``
  which preserves ``__wrapped__``.  We call ``post.__wrapped__(self, ...)`` to skip
  the billing decorator and test the business logic directly.
- ``validate_dataset_token`` installs the tenant owner account into Flask-Login's
  request context before calling the handler, so direct method-call tests install
  the same concrete account on ``g._login_user``.
"""

import json
import uuid
from typing import TypedDict
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask, g
from pydantic import TypeAdapter
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import QueuePool
from werkzeug.exceptions import Forbidden, NotFound

import services.errors.base
from controllers.common.session import session_factory
from controllers.service_api.dataset.hit_testing import HitTestingApi, HitTestingPayload
from core.rag.datasource.retrieval_service import RetrievalService
from core.rag.index_processor.constant.index_type import IndexTechniqueType
from core.rag.models.document import Document
from models.account import Account, Tenant, TenantAccountRole
from models.dataset import Dataset, DatasetQuery, DocumentSegment
from models.dataset import Document as DatasetDocument
from models.enums import DatasetQuerySource, DataSourceType, DocumentCreatedFrom, IndexingStatus, SegmentStatus
from services.knowledge.entities.knowledge_entities import RetrievalModel
from tests.helpers.unit.controllers.knowledge_fs_controller_fakes import narrowed

# ---------------------------------------------------------------------------
# HitTestingPayload Model Tests
# ---------------------------------------------------------------------------


def hit_testing_record() -> dict[str, object]:
    return {
        "segment": {
            "id": "segment-1",
            "position": 1,
            "document_id": "document-1",
            "content": "Chunk text",
            "sign_content": "Chunk text",
            "answer": None,
            "word_count": 2,
            "tokens": 3,
            "keywords": None,
            "index_node_id": None,
            "index_node_hash": None,
            "hit_count": 0,
            "enabled": True,
            "disabled_at": None,
            "disabled_by": None,
            "status": "completed",
            "created_by": "account-1",
            "created_at": 1_700_000_000,
            "indexing_at": None,
            "completed_at": None,
            "error": None,
            "stopped_at": None,
            "document": {
                "id": "document-1",
                "data_source_type": "upload_file",
                "name": "guide.md",
                "doc_type": None,
                "doc_metadata": None,
            },
        },
        "child_chunks": None,
        "files": None,
        "score": 0.9,
    }


class _HitRecord(TypedDict):
    segment: dict[str, object]
    child_chunks: list[object]
    files: list[object]
    score: float
    tsne_position: list[float] | None
    summary: str | None


class TestHitTestingPayload:
    """Test suite for HitTestingPayload Pydantic model."""

    def test_payload_with_required_query(self) -> None:
        """Test payload with required query field."""
        payload = HitTestingPayload(query="test query")
        assert payload.query == "test query"

    def test_payload_with_all_fields(self) -> None:
        """Test payload with all optional fields."""
        retrieval_model_data = {
            "search_method": "semantic_search",
            "reranking_enable": False,
            "score_threshold_enabled": False,
            "top_k": 5,
        }
        payload = HitTestingPayload(
            query="test query",
            retrieval_model=RetrievalModel.model_validate(retrieval_model_data),
            external_retrieval_model={"provider": "openai"},
            attachment_ids=["f030575b-8ac7-4824-949d-8a1cd575c082", "9c603550-52be-46d6-8078-f5047c6b631c"],
        )
        assert payload.query == "test query"
        assert payload.retrieval_model is not None
        assert payload.retrieval_model.top_k == 5
        assert payload.external_retrieval_model == {"provider": "openai"}
        assert payload.attachment_ids == [
            "f030575b-8ac7-4824-949d-8a1cd575c082",
            "9c603550-52be-46d6-8078-f5047c6b631c",
        ]

    def test_payload_query_too_long(self) -> None:
        """Test payload rejects query over 250 characters."""
        with pytest.raises(ValueError, match="1 validation error for HitTestingPayload\\\nquery"):
            HitTestingPayload(query="x" * 251)

    def test_payload_query_at_max_length(self) -> None:
        """Test payload accepts query at exactly 250 characters."""
        payload = HitTestingPayload(query="x" * 250)
        assert len(payload.query) == 250

    def test_payload_ignores_unknown_fields_for_compatibility(self) -> None:
        """Top-level fields outside the documented schema remain ignored as before."""
        payload = HitTestingPayload.model_validate({"query": "test query", "top_k": 3})

        assert payload.model_dump(exclude_none=True) == {"query": "test query"}


# ---------------------------------------------------------------------------
# HitTestingApi Tests
#
# We use ``post.__wrapped__`` to bypass ``@cloud_edition_billing_rate_limit_check``
# and call the underlying method directly.
# ---------------------------------------------------------------------------


class TestHitTestingApiPost:
    """Tests for HitTestingApi.post() via __wrapped__ to skip billing decorator."""

    @staticmethod
    def _dataset(dataset_id: str, tenant_id: str) -> Dataset:
        return Dataset(id=dataset_id, tenant_id=tenant_id, name="Dataset", created_by="account-1")

    @staticmethod
    def _account(tenant_id: str) -> Account:
        account = Account(name="Service API", email="service-api@example.com")
        account.id = "account-1"
        tenant = Tenant(name="Tenant")
        tenant.id = tenant_id
        account._current_tenant = tenant
        account.role = TenantAccountRole.OWNER
        return account

    @pytest.mark.parametrize("filter_metadata", [False, True], ids=["unfiltered", "metadata-filtered"])
    def test_post_releases_read_connection_and_commits_query_history(
        self,
        app: Flask,
        sqlite_engine: Engine,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
        filter_metadata: bool,
    ) -> None:
        dataset_id = uuid.uuid4()
        tenant_id = str(uuid.uuid4())
        account = self._account(tenant_id)
        account_id = account.id
        dataset = self._dataset(str(dataset_id), tenant_id)
        dataset.provider = "vendor"
        dataset.indexing_technique = IndexTechniqueType.HIGH_QUALITY
        dataset.retrieval_model = {"top_k": 7, "reranking_enable": False, "score_threshold_enabled": False}
        if filter_metadata:
            dataset.retrieval_model["metadata_filtering_conditions"] = {
                "logical_operator": "and",
                "conditions": [{"name": "category", "comparison_operator": "is", "value": "guide"}],
            }
        document = DatasetDocument(
            tenant_id=tenant_id,
            dataset_id=str(dataset_id),
            position=1,
            data_source_type=DataSourceType.UPLOAD_FILE,
            batch="batch",
            name="guide.md",
            created_from=DocumentCreatedFrom.API,
            created_by=account_id,
            indexing_status=IndexingStatus.COMPLETED,
            doc_metadata={"category": "guide"},
        )
        document_id = document.id
        index_node_id = "guide-index-node"
        segment = DocumentSegment(
            tenant_id=tenant_id,
            dataset_id=str(dataset_id),
            document_id=document_id,
            position=1,
            content="Guide",
            word_count=1,
            tokens=1,
            created_by=account_id,
            index_node_id=index_node_id,
            status=SegmentStatus.COMPLETED,
        )
        segment_id = segment.id
        sqlite_session.add_all([account, dataset, document, segment])
        sqlite_session.commit()
        pool = sqlite_engine.pool
        assert isinstance(pool, QueuePool)

        with Session(sqlite_engine) as request_session, app.test_request_context(json={"query": "guide"}):
            admitted_account = request_session.get(Account, account_id)
            assert admitted_account is not None
            admitted_account._current_tenant = account._current_tenant
            admitted_account.role = TenantAccountRole.OWNER
            g._login_user = admitted_account
            assert request_session.in_transaction()
            assert pool.checkedout() == 1
            monkeypatch.setattr(session_factory, "create_session", lambda: request_session)

            def retrieve(**kwargs: object) -> list[Document]:
                assert not request_session.in_transaction()
                assert pool.checkedout() == 0
                assert kwargs["top_k"] == 7
                assert kwargs["document_ids_filter"] == ([document_id] if filter_metadata else None)
                return [
                    Document(
                        page_content="Guide",
                        metadata={"document_id": document_id, "doc_id": index_node_id, "score": 0.9},
                    )
                ]

            with patch.object(RetrievalService, "retrieve", side_effect=retrieve) as mock_retrieve:
                response = vars(HitTestingApi.post)["__wrapped__"](HitTestingApi(), tenant_id, dataset_id)

        mock_retrieve.assert_called_once()
        assert response["query"] == {"content": "guide"}
        (record,) = response["records"]
        assert record["score"] == 0.9
        assert record["segment"]["id"] == segment_id
        assert record["segment"]["content"] == "Guide"
        assert record["segment"]["document"]["id"] == document_id
        assert record["segment"]["document"]["doc_metadata"] == {"category": "guide"}
        assert pool.checkedout() == 0
        query_log = sqlite_session.scalars(select(DatasetQuery)).one()
        assert query_log.dataset_id == str(dataset_id)
        assert query_log.created_by == account_id
        assert query_log.source == DatasetQuerySource.HIT_TESTING
        assert json.loads(query_log.content) == [{"content_type": "text_query", "content": "guide"}]

    @patch("controllers.service_api.dataset.hit_testing.service_api_ns")
    @patch("controllers.console.datasets.hit_testing_base.HitTestingService")
    @patch("controllers.console.datasets.hit_testing_base.DatasetService")
    def test_post_success(
        self,
        mock_dataset_svc: MagicMock,
        mock_hit_svc: MagicMock,
        mock_ns: MagicMock,
        app: Flask,
    ) -> None:
        """Preconditions: The dataset exists and the account is admitted.

        Postconditions: The handler returns the query and invokes retrieval.
        """
        dataset_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())

        mock_dataset = self._dataset(dataset_id, tenant_id)
        account = self._account(tenant_id)

        mock_dataset_svc.get_dataset.return_value = mock_dataset
        mock_dataset_svc.check_dataset_permission.return_value = None

        mock_hit_svc.retrieve.return_value = {"query": {"content": "test query"}, "records": list[object]()}
        mock_hit_svc.hit_testing_args_check.return_value = None

        mock_ns.payload = {"query": "test query"}

        with app.test_request_context():
            # TODO: the service APIs are NOT migrated yet, so we have to do the very dirty hack
            g._login_user = account
            api = HitTestingApi()
            # Skip billing decorator via __wrapped__
            response = vars(HitTestingApi.post)["__wrapped__"](api, tenant_id, dataset_id)

        assert response["query"] == {"content": "test query"}
        mock_hit_svc.retrieve.assert_called_once()

    @patch("controllers.service_api.dataset.hit_testing.service_api_ns")
    @patch("controllers.console.datasets.hit_testing_base.HitTestingService")
    @patch("controllers.console.datasets.hit_testing_base.DatasetService")
    def test_post_with_retrieval_model(
        self,
        mock_dataset_svc: MagicMock,
        mock_hit_svc: MagicMock,
        mock_ns: MagicMock,
        app: Flask,
    ) -> None:
        """Preconditions: The request supplies a valid retrieval model for an accessible dataset.

        Postconditions: The handler passes that model to retrieval and returns its response.
        """
        dataset_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())

        mock_dataset = self._dataset(dataset_id, tenant_id)
        account = self._account(tenant_id)

        mock_dataset_svc.get_dataset.return_value = mock_dataset
        mock_dataset_svc.check_dataset_permission.return_value = None

        retrieval_model = {
            "search_method": "semantic_search",
            "reranking_enable": False,
            "score_threshold_enabled": True,
            "top_k": 10,
            "score_threshold": 0.8,
        }

        mock_hit_svc.retrieve.return_value = {"query": {"content": "complex query"}, "records": list[object]()}
        mock_hit_svc.hit_testing_args_check.return_value = None

        mock_ns.payload = {
            "query": "complex query",
            "retrieval_model": retrieval_model,
            "external_retrieval_model": {"provider": "custom"},
        }

        with app.test_request_context():
            # TODO: the service APIs are NOT migrated yet, so we have to do the very dirty hack
            g._login_user = account
            api = HitTestingApi()
            response = vars(HitTestingApi.post)["__wrapped__"](api, tenant_id, dataset_id)

        assert response["query"] == {"content": "complex query"}
        call_kwargs = mock_hit_svc.retrieve.call_args
        # retrieval_model is serialized via model_dump, verify key fields
        passed_retrieval_model = call_kwargs.kwargs.get("retrieval_model")
        assert passed_retrieval_model is not None
        assert passed_retrieval_model["search_method"] == "semantic_search"
        assert passed_retrieval_model["top_k"] == 10

    @patch("controllers.service_api.dataset.hit_testing.service_api_ns")
    @patch("controllers.console.datasets.hit_testing_base.HitTestingService")
    @patch("controllers.console.datasets.hit_testing_base.DatasetService")
    def test_post_preserves_retrieval_model_metadata_filtering_conditions(
        self,
        mock_dataset_svc: MagicMock,
        mock_hit_svc: MagicMock,
        mock_ns: MagicMock,
        app: Flask,
    ) -> None:
        """Preconditions: The retrieval model includes metadata filters.

        Postconditions: The handler preserves those filters in the retrieval request.
        """
        dataset_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())

        mock_dataset = self._dataset(dataset_id, tenant_id)
        account = self._account(tenant_id)

        mock_dataset_svc.get_dataset.return_value = mock_dataset
        mock_dataset_svc.check_dataset_permission.return_value = None
        mock_hit_svc.retrieve.return_value = {"query": {"content": "filtered query"}, "records": list[object]()}
        mock_hit_svc.hit_testing_args_check.return_value = None

        metadata_filtering_conditions = {
            "logical_operator": "and",
            "conditions": [
                {
                    "name": "category",
                    "comparison_operator": "is",
                    "value": "finance",
                }
            ],
        }
        mock_ns.payload = {
            "query": "filtered query",
            "retrieval_model": {
                "search_method": "semantic_search",
                "reranking_enable": False,
                "score_threshold_enabled": False,
                "top_k": 4,
                "metadata_filtering_conditions": metadata_filtering_conditions,
            },
        }

        with app.test_request_context():
            # TODO: the service APIs are NOT migrated yet, so we have to do the very dirty hack
            g._login_user = account
            api = HitTestingApi()
            vars(HitTestingApi.post)["__wrapped__"](api, tenant_id, dataset_id)

        passed_retrieval_model = mock_hit_svc.retrieve.call_args.kwargs.get("retrieval_model")
        assert passed_retrieval_model is not None
        assert passed_retrieval_model["metadata_filtering_conditions"] == metadata_filtering_conditions

    @patch("controllers.service_api.dataset.hit_testing.service_api_ns")
    @patch("controllers.console.datasets.hit_testing_base.HitTestingService")
    @patch("controllers.console.datasets.hit_testing_base.DatasetService")
    def test_post_prepares_nullable_list_fields(
        self,
        mock_dataset_svc: MagicMock,
        mock_hit_svc: MagicMock,
        mock_ns: MagicMock,
        app: Flask,
    ) -> None:
        """Preconditions: The retrieval result contains nullable list fields.

        Postconditions: The serialized record contains empty lists and preserves its remaining fields.
        """
        dataset_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())

        mock_dataset = self._dataset(dataset_id, tenant_id)
        account = self._account(tenant_id)

        mock_dataset_svc.get_dataset.return_value = mock_dataset
        mock_dataset_svc.check_dataset_permission.return_value = None

        mock_hit_svc.retrieve.return_value = {
            "query": {"content": "legacy query"},
            "records": [hit_testing_record()],
        }
        mock_hit_svc.hit_testing_args_check.return_value = None

        mock_ns.payload = {"query": "legacy query"}

        with app.test_request_context():
            # TODO: the service APIs are NOT migrated yet, so we have to do the very dirty hack
            g._login_user = account
            api = HitTestingApi()
            response = vars(HitTestingApi.post)["__wrapped__"](api, tenant_id, dataset_id)

        assert response["query"] == {"content": "legacy query"}
        record = TypeAdapter(_HitRecord).validate_python(narrowed(response["records"], list)[0], strict=True)
        assert record["segment"]["id"] == "segment-1"
        assert record["segment"]["keywords"] == []
        assert record["child_chunks"] == []
        assert record["files"] == []
        assert record["score"] == 0.9
        assert record["tsne_position"] is None
        assert record["summary"] is None

    @patch("controllers.service_api.dataset.hit_testing.service_api_ns")
    @patch("controllers.console.datasets.hit_testing_base.DatasetService")
    def test_post_dataset_not_found(
        self,
        mock_dataset_svc: MagicMock,
        mock_ns: MagicMock,
        app: Flask,
    ) -> None:
        """Preconditions: The dataset lookup reports a missing dataset.

        Postconditions: The handler raises NotFound.
        """
        dataset_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        account = self._account(tenant_id)

        mock_dataset_svc.get_dataset.return_value = None
        mock_ns.payload = {"query": "test query"}

        with app.test_request_context():
            # TODO: the service APIs are NOT migrated yet, so we have to do the very dirty hack
            g._login_user = account
            api = HitTestingApi()
            with pytest.raises(NotFound):
                vars(HitTestingApi.post)["__wrapped__"](api, tenant_id, dataset_id)

    @patch("controllers.service_api.dataset.hit_testing.service_api_ns")
    @patch("controllers.console.datasets.hit_testing_base.DatasetService")
    def test_post_no_dataset_permission(
        self,
        mock_dataset_svc: MagicMock,
        mock_ns: MagicMock,
        app: Flask,
    ) -> None:
        """Preconditions: The account has no permission for the dataset.

        Postconditions: The handler raises Forbidden.
        """
        dataset_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())

        mock_dataset = self._dataset(dataset_id, tenant_id)
        account = self._account(tenant_id)

        mock_dataset_svc.get_dataset.return_value = mock_dataset
        mock_dataset_svc.check_dataset_permission.side_effect = services.errors.base.NoPermissionError("Access denied")
        mock_ns.payload = {"query": "test query"}

        with app.test_request_context():
            # TODO: the service APIs are NOT migrated yet, so we have to do the very dirty hack
            g._login_user = account
            api = HitTestingApi()
            with pytest.raises(Forbidden):
                vars(HitTestingApi.post)["__wrapped__"](api, tenant_id, dataset_id)
