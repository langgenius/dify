from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from inspect import unwrap
from typing import Never
from unittest.mock import Mock, create_autospec, patch
from uuid import uuid4

import pytest
from flask import Flask
from flask.testing import FlaskClient
from werkzeug.exceptions import Forbidden, NotFound

from controllers.common.controller_schemas import ChildChunkCreatePayload, ChildChunkUpdatePayload
from controllers.common.rbac import DatasetId, RBACPermission, RBACResourceScope, locators
from controllers.console import flask_admission, wraps
from controllers.console.app.error import ProviderNotInitializeError
from controllers.console.datasets import datasets_segments as controller
from controllers.console.datasets.datasets_segments import (
    BatchImportPayload,
    ChildChunkAddApi,
    ChildChunkBatchUpdatePayload,
    ChildChunkUpdateApi,
    DatasetDocumentSegmentAddApi,
    DatasetDocumentSegmentApi,
    DatasetDocumentSegmentBatchImportApi,
    DatasetDocumentSegmentBatchImportStatusApi,
    DatasetDocumentSegmentListApi,
    DatasetDocumentSegmentUpdateApi,
    SegmentCreatePayload,
    SegmentUpdatePayload,
    _raise_child_chunk_create_error,
    _raise_child_chunk_write_error,
    _raise_segment_embedding_error,
    _raise_segment_error,
    _raise_segment_status_error,
)
from controllers.console.datasets.error import ChildChunkDeleteIndexError, ChildChunkIndexingError, InvalidActionError
from enums import CloudPlan, DeploymentEdition
from enums.account import TenantAccountRole
from libs.external_api import ExternalApi
from libs.login import AccountWithTenant
from machinery.context import RequestContext
from models.account import Account
from services.enterprise.rbac_service import RBACService
from services.entities.feature_entities import VectorSpaceLimitationModel
from services.knowledge.entities.segments import ChildChunkRecord, ChildChunkUpdateArgs, SegmentRecord
from services.knowledge.segments.application import (
    ChildChunkDeleteIndexApplicationError,
    ChildChunkIndexingApplicationError,
    ChildChunkNotFoundError,
    DatasetSegmentApplicationService,
    SegmentBatchImportDispatchError,
    SegmentBatchImportNotFoundError,
    SegmentDatasetModelUnavailableError,
    SegmentDatasetNotFoundError,
    SegmentDocumentIndexingError,
    SegmentDocumentNotFoundError,
    SegmentEmbeddingModelUnavailableError,
    SegmentInvalidFileTypeError,
    SegmentNotFoundError,
    SegmentPermissionDeniedError,
    SegmentStatusUpdateError,
    SegmentUploadFileNotFoundError,
)
from services.knowledge.segments.contracts import (
    ChildChunkListFilter,
    ChildChunkPage,
    SegmentBatchImport,
    SegmentDetail,
    SegmentImportIssue,
    SegmentImportResult,
    SegmentListFilter,
    SegmentPage,
)
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_account


def _admission_layer(method: Callable[..., object]) -> Callable[..., object]:
    return unwrap(method, stop=lambda view: "inject_request_context" in view.__code__.co_qualname)


def _context() -> RequestContext:
    return RequestContext(
        request_id="request-1",
        trace_id=None,
        account_id="account-1",
        active_workspace_id="tenant-1",
    )


def _child_chunk_data() -> ChildChunkRecord:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    return ChildChunkRecord.model_validate(
        {
            "id": "child-1",
            "segment_id": "segment-1",
            "content": "child",
            "position": 1,
            "word_count": 5,
            "type": "customized",
            "created_at": now,
            "updated_at": now,
        }
    )


def _segment_data() -> SegmentRecord:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    return SegmentRecord.model_validate(
        {
            "id": "segment-1",
            "position": 1,
            "document_id": "document-1",
            "content": "content",
            "sign_content": "content",
            "answer": None,
            "word_count": 7,
            "tokens": 2,
            "keywords": [],
            "index_node_id": "node-1",
            "index_node_hash": "hash",
            "hit_count": 0,
            "enabled": True,
            "disabled_at": None,
            "disabled_by": None,
            "status": "completed",
            "created_by": "account-1",
            "created_at": now,
            "updated_at": now,
            "updated_by": None,
            "indexing_at": None,
            "completed_at": now,
            "error": None,
            "stopped_at": None,
            "child_chunks": [],
            "attachments": [],
            "summary": None,
        }
    )


@dataclass(frozen=True)
class KnowledgeServiceStub:
    segments: DatasetSegmentApplicationService


@dataclass(frozen=True)
class ApplicationServiceStub:
    knowledge: KnowledgeServiceStub


@dataclass(frozen=True)
class BatchImportRoutes:
    client: FlaskClient
    account: Account
    segments: Mock


@dataclass(frozen=True)
class FeatureQueriesStub:
    vector_space: VectorSpaceLimitationModel

    def get_workspace_vector_space(self, tenant_id: str) -> VectorSpaceLimitationModel:
        del tenant_id
        return self.vector_space


@dataclass(frozen=True)
class WrapsApplicationServicesStub:
    feature_queries: FeatureQueriesStub


@dataclass(frozen=True)
class ChildChunkRoutes:
    client: FlaskClient
    segments: Mock
    get_workspace_plan: Mock
    set_plan: Callable[[CloudPlan], None]


def _patch_services(segments: DatasetSegmentApplicationService) -> AbstractContextManager[object]:
    return patch(
        "controllers.console.datasets.datasets_segments.application_services",
        return_value=ApplicationServiceStub(knowledge=KnowledgeServiceStub(segments=segments)),
    )


@pytest.fixture
def batch_import_routes(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> BatchImportRoutes:
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
        LOGIN_DISABLED=True,
        RBAC_ENABLED=False,
    )
    app = Flask(__name__)
    app.config.update(TESTING=False, PROPAGATE_EXCEPTIONS=False)
    api = ExternalApi(app)
    api.add_resource(
        DatasetDocumentSegmentBatchImportApi,
        "/datasets/<uuid:dataset_id>/documents/<uuid:document_id>/segments/batch_import",
    )

    api.add_resource(DatasetDocumentSegmentBatchImportStatusApi, "/datasets/batch_import_status/<uuid:job_id>")

    account = make_account(account_id="account-1", role=TenantAccountRole.EDITOR)
    identity = AccountWithTenant(account=account, tenant_id="workspace-1")
    monkeypatch.setattr(flask_admission, "current_account_with_tenant", lambda: identity)
    monkeypatch.setattr(wraps, "current_account_with_tenant", lambda: identity)
    monkeypatch.setattr(wraps, "_is_setup_completed", lambda: True)
    segments = create_autospec(DatasetSegmentApplicationService, instance=True, spec_set=True)
    segments.start_batch_import.return_value = SegmentBatchImport(job_id="job-1", job_status="waiting")
    monkeypatch.setattr(
        controller,
        "application_services",
        lambda: ApplicationServiceStub(knowledge=KnowledgeServiceStub(segments=segments)),
    )
    return BatchImportRoutes(client=app.test_client(), account=account, segments=segments)


@pytest.fixture
def child_chunk_routes(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> ChildChunkRoutes:
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
        LOGIN_DISABLED=True,
        RBAC_ENABLED=False,
    )
    app = Flask(__name__)
    app.config.update(TESTING=False, PROPAGATE_EXCEPTIONS=False)
    api = ExternalApi(app)
    api.add_resource(
        ChildChunkAddApi,
        "/datasets/<uuid:dataset_id>/documents/<uuid:document_id>/segments/<uuid:segment_id>/child_chunks",
    )
    api.add_resource(
        ChildChunkUpdateApi,
        "/datasets/<uuid:dataset_id>/documents/<uuid:document_id>/segments/<uuid:segment_id>/child_chunks/<uuid:child_chunk_id>",
    )

    account = make_account(account_id="account-1", role=TenantAccountRole.EDITOR)
    identity = AccountWithTenant(account=account, tenant_id="workspace-1")
    monkeypatch.setattr(flask_admission, "current_account_with_tenant", lambda: identity)
    monkeypatch.setattr(wraps, "current_account_with_tenant", lambda: identity)
    monkeypatch.setattr(wraps, "_is_setup_completed", lambda: True)
    monkeypatch.setattr(wraps, "check_knowledge_rate_limit", lambda: None)
    monkeypatch.setattr(
        wraps,
        "application_services",
        lambda: WrapsApplicationServicesStub(
            feature_queries=FeatureQueriesStub(vector_space=VectorSpaceLimitationModel(size=1, limit=100))
        ),
    )

    current_plan = {"value": CloudPlan.SANDBOX}
    get_workspace_plan = Mock(side_effect=lambda _tenant_id: current_plan["value"])
    monkeypatch.setattr(wraps.FeatureService, "get_workspace_plan", get_workspace_plan)

    segments = create_autospec(DatasetSegmentApplicationService, instance=True, spec_set=True)
    segments.update_child_chunks.return_value = (_child_chunk_data(),)
    segments.update_child_chunk.return_value = _child_chunk_data()
    monkeypatch.setattr(
        controller,
        "application_services",
        lambda: ApplicationServiceStub(knowledge=KnowledgeServiceStub(segments=segments)),
    )

    def set_plan(plan: CloudPlan) -> None:
        current_plan["value"] = plan

    return ChildChunkRoutes(
        client=app.test_client(),
        segments=segments,
        get_workspace_plan=get_workspace_plan,
        set_plan=set_plan,
    )


def test_list_segments_delegates_typed_query_and_serializes_page(app: Flask) -> None:
    segments = create_autospec(DatasetSegmentApplicationService, instance=True, spec_set=True)
    segments.list_segments.return_value = SegmentPage(
        items=(_segment_data(),), total=1, total_pages=1, page=2, limit=10, doc_form="text_model"
    )
    method = unwrap(DatasetDocumentSegmentListApi.get)

    with (
        app.test_request_context("/?status=completed&limit=10&page=2&enabled=true&keyword=needle"),
        _patch_services(segments),
    ):
        response, status = method(DatasetDocumentSegmentListApi(), _context(), "dataset-1", "document-1")

    assert status == 200
    assert response["data"][0]["id"] == "segment-1"
    assert response["data"][0]["created_at"] == 1767225600
    assert response["data"][0]["keywords"] == []
    assert response["data"][0]["disabled_at"] is None
    query = segments.list_segments.call_args.kwargs["query"]
    assert query == SegmentListFilter(
        page=2,
        limit=10,
        statuses=("completed",),
        enabled="true",
        keyword="needle",
    )


def test_delete_segments_delegates_all_selected_ids(app: Flask) -> None:
    segments = create_autospec(DatasetSegmentApplicationService, instance=True, spec_set=True)
    method = unwrap(DatasetDocumentSegmentListApi.delete)

    with app.test_request_context("/?segment_id=one&segment_id=two"), _patch_services(segments):
        response, status = method(DatasetDocumentSegmentListApi(), _context(), "dataset-1", "document-1")

    assert (response, status) == ("", 204)
    assert segments.delete_segments.call_args.kwargs["segment_ids"] == ["one", "two"]


@pytest.mark.parametrize("action", ["enable", "disable"])
def test_change_segment_status_delegates_action(app: Flask, action: str) -> None:
    segments = create_autospec(DatasetSegmentApplicationService, instance=True, spec_set=True)
    method = unwrap(DatasetDocumentSegmentApi.patch)

    with app.test_request_context("/?segment_id=one"), _patch_services(segments):
        response, status = method(DatasetDocumentSegmentApi(), _context(), "dataset-1", "document-1", action)

    assert status == 200
    assert response == {"result": "success"}
    assert segments.change_segment_status.call_args.kwargs["action"] == action


@pytest.mark.parametrize("action", ["typo", "ENABLE", "enable "])
def test_change_segment_status_rejects_unknown_action_before_service_call(app: Flask, action: str) -> None:
    segments = create_autospec(DatasetSegmentApplicationService, instance=True, spec_set=True)
    method = unwrap(DatasetDocumentSegmentApi.patch)

    with (
        app.test_request_context("/?segment_id=one"),
        _patch_services(segments),
        pytest.raises(InvalidActionError) as error,
    ):
        method(DatasetDocumentSegmentApi(), _context(), "dataset-1", "document-1", action)

    assert error.value.code == 400
    segments.change_segment_status.assert_not_called()


def test_create_segment_delegates_payload_and_serializes_detail(app: Flask) -> None:
    segments = create_autospec(DatasetSegmentApplicationService, instance=True, spec_set=True)
    segments.create_segment.return_value = SegmentDetail(data=_segment_data(), doc_form="text_model")
    method = unwrap(DatasetDocumentSegmentAddApi.post)

    with app.test_request_context("/"), _patch_services(segments):
        response, status = method(
            DatasetDocumentSegmentAddApi(),
            SegmentCreatePayload(content="content"),
            _context(),
            "dataset-1",
            "document-1",
        )

    assert status == 200
    assert response["data"]["id"] == "segment-1"
    assert segments.create_segment.call_args.kwargs["values"] == {"content": "content"}


def test_update_and_delete_segment_delegate_owned_ids(app: Flask) -> None:
    segments = create_autospec(DatasetSegmentApplicationService, instance=True, spec_set=True)
    segments.update_segment.return_value = SegmentDetail(data=_segment_data(), doc_form="text_model")

    with app.test_request_context("/"), _patch_services(segments):
        update_response, update_status = unwrap(DatasetDocumentSegmentUpdateApi.patch)(
            DatasetDocumentSegmentUpdateApi(),
            SegmentUpdatePayload(content="updated"),
            _context(),
            "dataset-1",
            "document-1",
            "segment-1",
        )
        delete_response, delete_status = unwrap(DatasetDocumentSegmentUpdateApi.delete)(
            DatasetDocumentSegmentUpdateApi(),
            _context(),
            "dataset-1",
            "document-1",
            "segment-1",
        )

    assert update_status == 200
    assert update_response["data"]["content"] == "content"
    assert (delete_response, delete_status) == ("", 204)
    assert segments.update_segment.call_args.kwargs["segment_id"] == "segment-1"
    assert segments.delete_segment.call_args.kwargs["segment_id"] == "segment-1"


def test_existing_segment_update_does_not_use_add_segment_plan_gate() -> None:
    def decorator_chain(view: Callable[..., object]) -> list[str]:
        names = []
        current = view
        while True:
            names.append(current.__code__.co_qualname)
            wrapped = current.__dict__.get("__wrapped__")
            if wrapped is None:
                return names
            current = wrapped

    create_chain = decorator_chain(DatasetDocumentSegmentAddApi.post)
    update_chain = decorator_chain(DatasetDocumentSegmentUpdateApi.patch)

    assert any("cloud_edition_billing_knowledge_limit_check" in name for name in create_chain)
    assert all("cloud_edition_billing_knowledge_limit_check" not in name for name in update_chain)


def test_batch_import_delegates_and_preserves_dispatch_failure_response(app: Flask) -> None:
    segments = create_autospec(DatasetSegmentApplicationService, instance=True, spec_set=True)
    segments.start_batch_import.return_value = SegmentBatchImport(job_id="job-1", job_status="waiting")
    method = unwrap(DatasetDocumentSegmentBatchImportApi.post)

    with app.test_request_context("/"), _patch_services(segments):
        response, status = method(
            DatasetDocumentSegmentBatchImportApi(),
            BatchImportPayload(upload_file_id="file-1"),
            _context(),
            "dataset-1",
            "document-1",
        )
    assert status == 200
    assert response == {"job_id": "job-1", "job_status": "waiting"}

    segments.start_batch_import.side_effect = SegmentBatchImportDispatchError("redis down")
    with app.test_request_context("/"), _patch_services(segments):
        response, status = method(
            DatasetDocumentSegmentBatchImportApi(),
            BatchImportPayload(upload_file_id="file-1"),
            _context(),
            "dataset-1",
            "document-1",
        )
    assert (response, status) == ({"error": "redis down"}, 500)


def test_batch_import_admission_rejects_community_normal_member(batch_import_routes: BatchImportRoutes) -> None:
    batch_import_routes.account.role = TenantAccountRole.NORMAL

    response = batch_import_routes.client.post(
        "/datasets/00000000-0000-0000-0000-000000000001/"
        "documents/00000000-0000-0000-0000-000000000002/segments/batch_import",
        json={"upload_file_id": "file-1"},
    )

    assert response.status_code == 403
    batch_import_routes.segments.start_batch_import.assert_not_called()


def test_batch_import_admission_allows_community_editor(batch_import_routes: BatchImportRoutes) -> None:
    response = batch_import_routes.client.post(
        "/datasets/00000000-0000-0000-0000-000000000001/"
        "documents/00000000-0000-0000-0000-000000000002/segments/batch_import",
        json={"upload_file_id": "file-1"},
    )

    assert response.status_code == 200
    assert response.get_json() == {"job_id": "job-1", "job_status": "waiting"}
    call = batch_import_routes.segments.start_batch_import.call_args
    assert call.args[0].account_id == "account-1"
    assert call.args[0].active_workspace_id == "workspace-1"
    assert call.kwargs == {
        "dataset_id": "00000000-0000-0000-0000-000000000001",
        "document_id": "00000000-0000-0000-0000-000000000002",
        "upload_file_id": "file-1",
    }


def test_batch_import_maps_private_dataset_denial_after_admission(batch_import_routes: BatchImportRoutes) -> None:
    batch_import_routes.segments.start_batch_import.side_effect = SegmentPermissionDeniedError("access denied")

    response = batch_import_routes.client.post(
        "/datasets/00000000-0000-0000-0000-000000000001/"
        "documents/00000000-0000-0000-0000-000000000002/segments/batch_import",
        json={"upload_file_id": "file-1"},
    )

    assert response.status_code == 403
    batch_import_routes.segments.start_batch_import.assert_called_once()


def test_batch_import_rejects_readonly_role_when_rbac_is_disabled(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    account = make_account(role=TenantAccountRole.NORMAL)
    apply_config_overrides(monkeypatch, RBAC_ENABLED=False)
    monkeypatch.setattr(
        flask_admission,
        "current_account_with_tenant",
        lambda: AccountWithTenant(account=account, tenant_id="tenant-1"),
    )

    with app.test_request_context(), pytest.raises(Forbidden):
        _admission_layer(DatasetDocumentSegmentBatchImportApi.post)(
            DatasetDocumentSegmentBatchImportApi(),
            dataset_id="dataset-1",
            document_id="document-1",
        )


def test_batch_import_status_requires_read_permission_on_the_jobs_dataset(
    batch_import_routes: BatchImportRoutes,
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(RBAC_ENABLED=True)
    segments = batch_import_routes.segments
    job_id = str(uuid4())
    segments.get_batch_import_dataset_id.return_value = "dataset-1"
    monkeypatch.setattr(locators, "application_services", controller.application_services)
    monkeypatch.setattr(DatasetId, "owner_id", lambda _self, _tenant_id, _identity: None)
    check = create_autospec(RBACService.CheckAccess.check, return_value=False)
    monkeypatch.setattr(RBACService.CheckAccess, "check", check)

    response = batch_import_routes.client.get(f"/datasets/batch_import_status/{job_id}")
    assert response.status_code == 403
    segments.get_batch_import_dataset_id.assert_called_once_with("workspace-1", job_id)
    check.assert_called_once_with(
        "workspace-1",
        "account-1",
        scene=RBACPermission.DATASET_READONLY,
        resource_type=RBACResourceScope.DATASET,
        resource_id="dataset-1",
    )
    segments.get_batch_import_status.assert_not_called()


def test_batch_import_status_preserves_missing_job_contract(app: Flask) -> None:
    segments = create_autospec(DatasetSegmentApplicationService, instance=True, spec_set=True)
    method = unwrap(DatasetDocumentSegmentBatchImportStatusApi.get)

    segments.get_batch_import_status.side_effect = SegmentBatchImportNotFoundError("The job does not exist.")
    with (
        app.test_request_context("/"),
        _patch_services(segments),
        pytest.raises(ValueError, match="The job does not exist\\."),
    ):
        method(DatasetDocumentSegmentBatchImportStatusApi(), _context(), "job-1")

    segments.get_batch_import_status.side_effect = SegmentPermissionDeniedError("Dataset access denied")
    with app.test_request_context("/"), _patch_services(segments), pytest.raises(Forbidden):
        method(DatasetDocumentSegmentBatchImportStatusApi(), _context(), "job-1")

    segments.get_batch_import_status.side_effect = None
    segments.get_batch_import_status.return_value = SegmentBatchImport(job_id="job-1", job_status="completed")
    with app.test_request_context("/"), _patch_services(segments):
        response, status = method(DatasetDocumentSegmentBatchImportStatusApi(), _context(), "job-1")
    assert status == 200
    assert response == {"job_id": "job-1", "job_status": "completed"}

    result = SegmentImportResult(success_count=1, failed_count=1, errors=(SegmentImportIssue(row=3, message="Empty"),))
    segments.get_batch_import_status.return_value = SegmentBatchImport("job-1", "completed", result)
    with app.test_request_context("/"), _patch_services(segments):
        response, status = method(DatasetDocumentSegmentBatchImportStatusApi(), _context(), "job-1")
    assert status == 200
    assert response["result"] == {"success_count": 1, "failed_count": 1, "errors": [{"row": 3, "message": "Empty"}]}


def test_child_chunk_create_and_list_delegate(app: Flask) -> None:
    segments = create_autospec(DatasetSegmentApplicationService, instance=True, spec_set=True)
    segments.create_child_chunk.return_value = _child_chunk_data()
    segments.list_child_chunks.return_value = ChildChunkPage(
        items=(_child_chunk_data(),), total=1, total_pages=1, page=1, limit=20
    )

    with app.test_request_context("/"), _patch_services(segments):
        create_response, create_status = unwrap(ChildChunkAddApi.post)(
            ChildChunkAddApi(),
            ChildChunkCreatePayload(content="child"),
            _context(),
            "dataset-1",
            "document-1",
            "segment-1",
        )
        list_response, list_status = unwrap(ChildChunkAddApi.get)(
            ChildChunkAddApi(), _context(), "dataset-1", "document-1", "segment-1"
        )

    assert create_status == list_status == 200
    assert create_response["data"]["id"] == "child-1"
    assert create_response["data"]["created_at"] == 1767225600
    assert list_response["data"][0]["id"] == "child-1"
    segments.list_child_chunks.assert_called_once_with(
        workspace_id="tenant-1",
        dataset_id="dataset-1",
        document_id="document-1",
        segment_id="segment-1",
        query=ChildChunkListFilter(),
    )


def test_child_chunk_mutations_delegate(app: Flask) -> None:
    segments = create_autospec(DatasetSegmentApplicationService, instance=True, spec_set=True)
    segments.update_child_chunks.return_value = (_child_chunk_data(),)
    segments.update_child_chunk.return_value = _child_chunk_data()
    chunks = [ChildChunkUpdateArgs(id="child-1", content="updated")]

    with app.test_request_context("/"), _patch_services(segments):
        batch_response, batch_status = unwrap(ChildChunkAddApi.patch)(
            ChildChunkAddApi(),
            ChildChunkBatchUpdatePayload(chunks=chunks),
            _context(),
            "dataset-1",
            "document-1",
            "segment-1",
        )
        update_response, update_status = unwrap(ChildChunkUpdateApi.patch)(
            ChildChunkUpdateApi(),
            ChildChunkUpdatePayload(content="updated"),
            _context(),
            "dataset-1",
            "document-1",
            "segment-1",
            "child-1",
        )
        delete_response, delete_status = unwrap(ChildChunkUpdateApi.delete)(
            ChildChunkUpdateApi(),
            _context(),
            "dataset-1",
            "document-1",
            "segment-1",
            "child-1",
        )

    assert batch_status == update_status == 200
    assert batch_response["data"][0]["id"] == "child-1"
    assert update_response["data"]["id"] == "child-1"
    assert (delete_response, delete_status) == ("", 204)


def test_child_chunk_delete_maps_delete_index_failure(app: Flask) -> None:
    segments = create_autospec(DatasetSegmentApplicationService, instance=True, spec_set=True)
    segments.delete_child_chunk.side_effect = ChildChunkDeleteIndexApplicationError("Delete child chunk index failed")

    with (
        app.test_request_context("/"),
        _patch_services(segments),
        pytest.raises(ChildChunkDeleteIndexError, match="Delete child chunk index failed"),
    ):
        unwrap(ChildChunkUpdateApi.delete)(
            ChildChunkUpdateApi(),
            _context(),
            "dataset-1",
            "document-1",
            "segment-1",
            "child-1",
        )


_CHILD_CHUNKS_PATH = (
    "/datasets/00000000-0000-0000-0000-000000000001/"
    "documents/00000000-0000-0000-0000-000000000002/"
    "segments/00000000-0000-0000-0000-000000000003/child_chunks"
)


@pytest.mark.parametrize(
    "new_item",
    [
        {"content": "added child"},
        {"id": None, "content": "added child"},
        {"id": "", "content": "added child"},
    ],
    ids=["omitted_id", "none_id", "empty_id"],
)
def test_batch_child_chunks_rejects_sandbox_mixed_batch_before_any_writes(
    child_chunk_routes: ChildChunkRoutes,
    new_item: dict[str, object],
) -> None:
    # Existing segment has two child chunks (child-1, child-2). Submitting an edit for child-1,
    # omitting child-2 (delete), and adding one new chunk keeps total count unchanged (net delta = 0),
    # yet must still be rejected as a whole before any DB or vector index mutation runs.
    response = child_chunk_routes.client.patch(
        _CHILD_CHUNKS_PATH,
        json={"chunks": [{"id": "child-1", "content": "edited child"}, new_item]},
    )

    assert response.status_code == 403
    assert "upgrade to a paid plan" in response.get_json()["message"]
    child_chunk_routes.get_workspace_plan.assert_called_once_with("workspace-1")
    child_chunk_routes.segments.update_child_chunks.assert_not_called()


@pytest.mark.parametrize(
    "chunks_payload",
    [
        [{"id": "child-1", "content": "edited child"}],
        [],
    ],
    ids=["pure_edit_or_edit_and_delete", "delete_all"],
)
def test_batch_child_chunks_allows_sandbox_without_additions(
    child_chunk_routes: ChildChunkRoutes,
    chunks_payload: list[dict[str, str]],
) -> None:
    response = child_chunk_routes.client.patch(
        _CHILD_CHUNKS_PATH,
        json={"chunks": chunks_payload},
    )

    assert response.status_code == 200
    child_chunk_routes.get_workspace_plan.assert_not_called()
    child_chunk_routes.segments.update_child_chunks.assert_called_once()


def test_single_child_chunk_edit_and_delete_allow_authorized_sandbox(
    child_chunk_routes: ChildChunkRoutes,
) -> None:
    item_path = f"{_CHILD_CHUNKS_PATH}/00000000-0000-0000-0000-000000000004"

    edit_response = child_chunk_routes.client.patch(item_path, json={"content": "edited child"})
    delete_response = child_chunk_routes.client.delete(item_path)

    assert edit_response.status_code == 200
    assert delete_response.status_code == 204
    child_chunk_routes.get_workspace_plan.assert_not_called()
    child_chunk_routes.segments.update_child_chunk.assert_called_once()
    child_chunk_routes.segments.delete_child_chunk.assert_called_once()


@pytest.mark.parametrize("plan", [CloudPlan.PROFESSIONAL, CloudPlan.TEAM])
def test_batch_child_chunks_allows_paid_plan_with_additions(
    child_chunk_routes: ChildChunkRoutes,
    plan: CloudPlan,
) -> None:
    child_chunk_routes.set_plan(plan)

    response = child_chunk_routes.client.patch(
        _CHILD_CHUNKS_PATH,
        json={"chunks": [{"id": "child-1", "content": "edited"}, {"content": "added child"}]},
    )

    assert response.status_code == 200
    child_chunk_routes.get_workspace_plan.assert_called_once_with("workspace-1")
    child_chunk_routes.segments.update_child_chunks.assert_called_once()
    submitted = child_chunk_routes.segments.update_child_chunks.call_args.kwargs["chunks"]
    assert submitted == [
        ChildChunkUpdateArgs(id="child-1", content="edited"),
        ChildChunkUpdateArgs(id=None, content="added child"),
    ]


def test_batch_child_chunks_allows_additions_outside_cloud(
    child_chunk_routes: ChildChunkRoutes,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)

    response = child_chunk_routes.client.patch(
        _CHILD_CHUNKS_PATH,
        json={"chunks": [{"content": "added child"}]},
    )

    assert response.status_code == 200
    child_chunk_routes.get_workspace_plan.assert_not_called()
    child_chunk_routes.segments.update_child_chunks.assert_called_once()


@pytest.mark.parametrize(
    ("translate", "error", "expected"),
    [
        (_raise_segment_error, SegmentDatasetNotFoundError(), NotFound),
        (_raise_segment_error, SegmentDocumentNotFoundError(), NotFound),
        (_raise_segment_error, SegmentNotFoundError(), NotFound),
        (_raise_segment_error, ChildChunkNotFoundError(), NotFound),
        (_raise_segment_error, SegmentUploadFileNotFoundError(), NotFound),
        (_raise_segment_error, SegmentPermissionDeniedError(), Forbidden),
        (_raise_segment_error, SegmentDatasetModelUnavailableError(), ValueError),
        (_raise_segment_error, SegmentInvalidFileTypeError(), ValueError),
        (_raise_segment_error, SegmentDocumentIndexingError(), InvalidActionError),
        (_raise_segment_embedding_error, SegmentEmbeddingModelUnavailableError(), ProviderNotInitializeError),
        (_raise_segment_status_error, SegmentDocumentIndexingError(), InvalidActionError),
        (_raise_segment_status_error, SegmentStatusUpdateError(), InvalidActionError),
        (_raise_segment_status_error, SegmentEmbeddingModelUnavailableError(), ProviderNotInitializeError),
        (_raise_child_chunk_write_error, ChildChunkIndexingApplicationError(), ChildChunkIndexingError),
        (_raise_child_chunk_create_error, ChildChunkIndexingApplicationError(), ChildChunkIndexingError),
        (_raise_child_chunk_create_error, SegmentEmbeddingModelUnavailableError(), ProviderNotInitializeError),
    ],
)
def test_segment_application_errors_map_to_existing_http_contract(
    translate: Callable[[Exception], Never], error: Exception, expected: type[Exception]
) -> None:
    with pytest.raises(expected):
        translate(error)


def test_scope_translator_does_not_map_other_operations_errors() -> None:
    error = ChildChunkIndexingApplicationError()
    with pytest.raises(ChildChunkIndexingApplicationError) as raised:
        _raise_segment_error(error)
    assert raised.value is error
