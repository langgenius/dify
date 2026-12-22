from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import datetime
from inspect import unwrap
from types import SimpleNamespace
from typing import Never
from unittest.mock import Mock, create_autospec, patch
from uuid import UUID

import pytest
from flask import Flask
from flask.testing import FlaskClient
from flask_login import LoginManager
from pydantic import ValidationError
from werkzeug.exceptions import Unauthorized

from controllers.common.controller_schemas import ChildChunkCreatePayload, ChildChunkUpdatePayload
from controllers.common.errors import ForbiddenError, NotFoundError
from controllers.service_api import flask_admission
from controllers.service_api.dataset import segment as service_segment_controller
from controllers.service_api.dataset.error import InvalidActionError
from controllers.service_api.dataset.segment import (
    ChildChunkApi,
    DatasetChildChunkApi,
    DatasetSegmentApi,
    SegmentApi,
    _raise_child_chunk_create_error,
    _raise_child_chunk_write_error,
    _raise_segment_error,
)
from enums import CloudPlan
from enums.account import TenantAccountRole
from fields.service_api.segment import (
    ChildChunkListQuery,
    SegmentCreateItemPayload,
    SegmentCreatePayload,
    SegmentListQuery,
    SegmentUpdatePayload,
)
from libs.external_api import ExternalApi
from machinery.context import RequestContext
from models.account import Account
from services.entities.feature_entities import FeatureModel, KnowledgeRateLimitModel, VectorSpaceLimitationModel
from services.errors.chunk import ChildChunkIndexingError
from services.knowledge.admission.application import DatasetAdmissionService, DatasetApiKeyScope
from services.knowledge.admission.limits import KnowledgeApiLimitsGateway
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.entities.segments import ChildChunkRecord, SegmentRecord, SegmentUpdateArgs
from services.knowledge.segments.application import (
    ChildChunkDeleteIndexApplicationError,
    ChildChunkIndexingApplicationError,
    DatasetSegmentApplicationService,
    SegmentDatasetNotFoundError,
    SegmentDocumentDisabledError,
    SegmentDocumentIndexingError,
    SegmentDocumentNotCompletedError,
    SegmentDocumentNotFoundError,
    SegmentInvalidFileTypeError,
    SegmentNotFoundError,
    SegmentPermissionDeniedError,
    SegmentUploadFileNotFoundError,
)
from services.knowledge.segments.contracts import (
    ChildChunkPage,
    SegmentDetail,
    SegmentListFilter,
    SegmentPage,
)
from tests.helpers.unit.model_factories import make_account

_DATASET_ID = UUID("10000000-0000-0000-0000-000000000001")
_DOCUMENT_ID = UUID("20000000-0000-0000-0000-000000000002")
_SEGMENT_ID = UUID("30000000-0000-0000-0000-000000000003")
_CHILD_ID = UUID("40000000-0000-0000-0000-000000000004")


@dataclass(frozen=True)
class KnowledgeServicesStub:
    segments: DatasetSegmentApplicationService


@dataclass(frozen=True)
class ApplicationServicesStub:
    knowledge: KnowledgeServicesStub


def _context() -> RequestContext:
    return RequestContext("request-1", None, "account-1", "workspace-1")


def _segment_record() -> SegmentRecord:
    return SegmentRecord(
        id=str(_SEGMENT_ID),
        position=1,
        document_id=str(_DOCUMENT_ID),
        content="content",
        sign_content="signed",
        answer=None,
        word_count=7,
        tokens=2,
        keywords=("keyword",),
        index_node_id="node-1",
        index_node_hash="hash-1",
        hit_count=0,
        enabled=True,
        disabled_at=None,
        disabled_by=None,
        status="completed",
        created_by="account-1",
        created_at=datetime(2026, 1, 1),
        updated_at=datetime(2026, 1, 1),
        updated_by=None,
        indexing_at=None,
        completed_at=None,
        error=None,
        stopped_at=None,
        child_chunks=(),
        attachments=(),
        summary=None,
    )


def _child_record() -> ChildChunkRecord:
    return ChildChunkRecord(
        id=str(_CHILD_ID),
        segment_id=str(_SEGMENT_ID),
        content="child",
        position=1,
        word_count=5,
        type="customized",
        created_at=datetime(2026, 1, 1),
        updated_at=datetime(2026, 1, 1),
    )


def _services(segments: DatasetSegmentApplicationService) -> AbstractContextManager[object]:
    return patch(
        "controllers.service_api.dataset.segment.application_services",
        return_value=ApplicationServicesStub(KnowledgeServicesStub(segments)),
    )


def test_payloads_validate_content_and_defaults() -> None:
    assert SegmentCreatePayload(segments=[SegmentCreateItemPayload(content="text")]).segments[0].content == "text"
    assert SegmentListQuery().status == []
    assert ChildChunkListQuery().limit == 20
    with pytest.raises(ValueError, match="Content is empty"):
        SegmentCreateItemPayload(content="  ")


def test_list_segments_delegates_typed_query(app: Flask) -> None:
    segments = create_autospec(DatasetSegmentApplicationService, instance=True, spec_set=True)
    segments.list_segments_requiring_embedding_model.return_value = SegmentPage(
        items=(_segment_record(),),
        total=1,
        total_pages=1,
        page=2,
        limit=10,
        doc_form="text_model",
    )
    with (
        app.test_request_context("/?status=completed&limit=10&page=2&keyword=needle"),
        _services(segments),
    ):
        response, status = SegmentApi().get(_context(), _DATASET_ID, _DOCUMENT_ID)

    assert status == 200
    assert response["data"][0]["id"] == str(_SEGMENT_ID)
    assert response["has_more"] is False
    query = segments.list_segments_requiring_embedding_model.call_args.kwargs["query"]
    assert query == SegmentListFilter(page=2, limit=10, statuses=("completed",), keyword="needle")


def test_create_segments_delegates_batch_and_serializes(app: Flask) -> None:
    segments = create_autospec(DatasetSegmentApplicationService, instance=True, spec_set=True)
    segments.create_segments.return_value = (SegmentDetail(_segment_record(), "text_model"),)
    with (
        app.test_request_context("/", method="POST", json={"segments": [{"content": "content"}]}),
        _services(segments),
    ):
        response, status = SegmentApi().post(_context(), _DATASET_ID, _DOCUMENT_ID)

    assert status == 200
    assert response["doc_form"] == "text_model"
    created = response["data"]
    assert isinstance(created, list)
    assert created[0]["content"] == "content"
    assert segments.create_segments.call_args.kwargs["values"] == [{"content": "content"}]


def test_segment_detail_handlers_delegate_without_persistence(app: Flask) -> None:
    segments = create_autospec(DatasetSegmentApplicationService, instance=True, spec_set=True)
    detail = SegmentDetail(_segment_record(), "text_model")
    segments.get_segment.return_value = detail
    segments.update_segment.return_value = detail

    with app.test_request_context("/"), _services(segments):
        response, status = DatasetSegmentApi().get(_context(), _DATASET_ID, _DOCUMENT_ID, _SEGMENT_ID)
    assert status == 200
    assert response["data"]["id"] == str(_SEGMENT_ID)

    method = unwrap(DatasetSegmentApi.post)
    payload = SegmentUpdatePayload(segment=SegmentUpdateArgs(content="updated", enabled=True))
    with app.test_request_context("/", method="POST"), _services(segments):
        response, status = method(DatasetSegmentApi(), payload, _context(), _DATASET_ID, _DOCUMENT_ID, _SEGMENT_ID)
    assert status == 200
    assert segments.update_segment.call_args.kwargs["values"] == {"content": "updated", "enabled": True}


def test_update_payload_rejects_disable_and_content_mutation() -> None:
    with pytest.raises(ValidationError, match="Enabled cannot be updated together"):
        SegmentUpdatePayload(segment=SegmentUpdateArgs(enabled=False, content="ignored"))


@pytest.mark.parametrize("enabled", [True, False])
def test_update_payload_allows_status_only_mutation(enabled: bool) -> None:
    payload = SegmentUpdatePayload(segment=SegmentUpdateArgs(enabled=enabled))

    assert payload.segment.model_dump(exclude_unset=True) == {"enabled": enabled}


def test_existing_segment_update_does_not_require_paid_segment_plan() -> None:
    create_policy = vars(SegmentApi)["post"].__dataset_admission_policy__
    update_policy = vars(DatasetSegmentApi)["post"].__dataset_admission_policy__

    assert create_policy.require_paid_segments is True
    assert update_policy.require_paid_segments is False
    assert update_policy.billing_resources == ("vector_space",)


def test_child_chunk_admission_policies_gate_only_creation() -> None:
    create_policy = vars(ChildChunkApi)["post"].__dataset_admission_policy__
    update_policy = vars(DatasetChildChunkApi)["patch"].__dataset_admission_policy__
    delete_policy = vars(DatasetChildChunkApi)["delete"].__dataset_admission_policy__

    assert create_policy.rate_limit is True
    assert create_policy.billing_resources == ("vector_space",)
    assert create_policy.require_paid_segments is True

    assert update_policy.rate_limit is True
    assert update_policy.billing_resources == ("vector_space",)
    assert update_policy.require_paid_segments is False

    assert delete_policy.rate_limit is True
    assert delete_policy.billing_resources == ()
    assert delete_policy.require_paid_segments is False


def test_delete_segment_returns_no_content(app: Flask) -> None:
    segments = create_autospec(DatasetSegmentApplicationService, instance=True, spec_set=True)
    with app.test_request_context("/", method="DELETE"), _services(segments):
        response = DatasetSegmentApi().delete(_context(), _DATASET_ID, _DOCUMENT_ID, _SEGMENT_ID)

    assert response == ("", 204)
    assert segments.delete_segment.call_args.kwargs["segment_id"] == str(_SEGMENT_ID)


def test_child_chunk_handlers_delegate_and_serialize(app: Flask) -> None:
    segments = create_autospec(DatasetSegmentApplicationService, instance=True, spec_set=True)
    child = _child_record()
    segments.create_child_chunk.return_value = child
    segments.list_child_chunks.return_value = ChildChunkPage((child,), 1, 1, 1, 20)
    segments.update_child_chunk.return_value = child.model_copy(update={"content": "updated"})

    create = unwrap(ChildChunkApi.post)
    with app.test_request_context("/", method="POST"), _services(segments):
        response, status = create(
            ChildChunkApi(),
            ChildChunkCreatePayload(content="child"),
            _context(),
            _DATASET_ID,
            _DOCUMENT_ID,
            _SEGMENT_ID,
        )
    assert status == 200
    assert response["data"]["content"] == "child"

    with app.test_request_context("/?page=1&limit=20"), _services(segments):
        response, status = ChildChunkApi().get(_context(), _DATASET_ID, _DOCUMENT_ID, _SEGMENT_ID)
    assert status == 200
    assert response["total"] == 1

    update = unwrap(DatasetChildChunkApi.patch)
    with app.test_request_context("/", method="PATCH"), _services(segments):
        response, status = update(
            DatasetChildChunkApi(),
            ChildChunkUpdatePayload(content="updated"),
            _context(),
            _DATASET_ID,
            _DOCUMENT_ID,
            _SEGMENT_ID,
            _CHILD_ID,
        )
    assert status == 200
    assert response["data"]["content"] == "updated"

    with app.test_request_context("/", method="DELETE"), _services(segments):
        response = DatasetChildChunkApi().delete(_context(), _DATASET_ID, _DOCUMENT_ID, _SEGMENT_ID, _CHILD_ID)
    assert response == ("", 204)


def test_delete_child_chunk_maps_index_failure_to_service_api_error(app: Flask) -> None:
    segments = create_autospec(DatasetSegmentApplicationService, instance=True, spec_set=True)
    segments.delete_child_chunk.side_effect = ChildChunkDeleteIndexApplicationError("Delete child chunk index failed")

    with (
        app.test_request_context("/", method="DELETE"),
        _services(segments),
        pytest.raises(ChildChunkIndexingError, match="Delete child chunk index failed"),
    ):
        DatasetChildChunkApi().delete(_context(), _DATASET_ID, _DOCUMENT_ID, _SEGMENT_ID, _CHILD_ID)


@pytest.mark.parametrize(
    ("error", "expected", "message"),
    [
        (SegmentDatasetNotFoundError(), NotFoundError, "Dataset not found."),
        (SegmentDocumentNotFoundError(), NotFoundError, "Document not found."),
        (SegmentDocumentNotCompletedError(), NotFoundError, "Document is not completed."),
        (SegmentDocumentDisabledError(), NotFoundError, "Document is disabled."),
        (SegmentNotFoundError(), NotFoundError, "Segment not found."),
        (SegmentUploadFileNotFoundError(), NotFoundError, "UploadFile not found."),
        (SegmentPermissionDeniedError("denied"), ForbiddenError, "denied"),
        (SegmentInvalidFileTypeError("invalid file"), ValueError, "invalid file"),
        (SegmentDocumentIndexingError("Segment is indexing"), InvalidActionError, "Segment is indexing"),
    ],
)
def test_domain_errors_are_translated_at_transport(error: Exception, expected: type[Exception], message: str) -> None:
    with pytest.raises(expected, match=message):
        _raise_segment_error(error)


@pytest.mark.parametrize("translate", [_raise_child_chunk_create_error, _raise_child_chunk_write_error])
def test_child_indexing_error_is_translated_at_transport(translate: Callable[[Exception], Never]) -> None:
    with pytest.raises(ChildChunkIndexingError, match="Segment is indexing"):
        translate(ChildChunkIndexingApplicationError("Segment is indexing"))


def test_child_delete_indexing_error_is_translated_at_transport() -> None:
    with pytest.raises(ChildChunkIndexingError, match="Delete child chunk index failed"):
        _raise_child_chunk_write_error(ChildChunkDeleteIndexApplicationError("Delete child chunk index failed"))


@dataclass
class _RateLimitRedisStub:
    request_count: int = 1

    def register_script(self, script: str) -> Callable[..., int]:
        del script

        def execute(*, keys: object, args: object, client: object | None = None) -> int:
            del keys, args, client
            return self.request_count

        return execute


@dataclass
class _RateLimitLoggerStub:
    events: list[tuple[str, str]] = field(default_factory=list)

    def record_knowledge_rate_limit(self, tenant_id: str, subscription_plan: str) -> None:
        self.events.append((tenant_id, subscription_plan))


@dataclass
class _AdmissionDatasetsStub:
    api_enabled: bool | None = True

    def get_api_enabled(self, dataset_ref: DatasetRef) -> bool | None:
        del dataset_ref
        return self.api_enabled


@dataclass
class _AdmissionKeysStub:
    scope: DatasetApiKeyScope | None = field(
        default_factory=lambda: DatasetApiKeyScope(dataset_ids=frozenset({str(_DATASET_ID)}), restricted=True)
    )

    def get_active_scope(self, workspace_id: str, api_key_id: str) -> DatasetApiKeyScope | None:
        del workspace_id, api_key_id
        return self.scope


@dataclass
class _AdmissionWorkspacesStub:
    owner_id: str | None = "owner-1"

    def active_owner_id(self, workspace_id: str) -> str | None:
        del workspace_id
        return self.owner_id


@dataclass
class _AccountIdentityStub:
    account: Account

    def get_account_for_workspace(self, account_id: str, workspace_id: str) -> Account | None:
        del account_id, workspace_id
        return self.account


@dataclass
class _ChildChunkServiceRoutes:
    client: FlaskClient
    segments: Mock
    redis: _RateLimitRedisStub
    keys: _AdmissionKeysStub
    rate_limit_logs: _RateLimitLoggerStub
    set_plan: Callable[[CloudPlan], None]
    set_auth_error: Callable[[Exception | None], None]


@pytest.fixture
def child_chunk_service_routes(monkeypatch: pytest.MonkeyPatch) -> _ChildChunkServiceRoutes:
    app = Flask(__name__)
    app.config.update(TESTING=False, PROPAGATE_EXCEPTIONS=False)
    LoginManager(app)
    api = ExternalApi(app)
    api.add_resource(
        ChildChunkApi,
        "/datasets/<uuid:dataset_id>/documents/<uuid:document_id>/segments/<uuid:segment_id>/child_chunks",
    )
    api.add_resource(
        DatasetChildChunkApi,
        "/datasets/<uuid:dataset_id>/documents/<uuid:document_id>/segments/<uuid:segment_id>/child_chunks/<uuid:child_chunk_id>",
    )

    state: dict[str, object] = {
        "plan": CloudPlan.SANDBOX,
        "auth_error": None,
    }
    redis = _RateLimitRedisStub(request_count=1)
    rate_limit_logs = _RateLimitLoggerStub()
    keys = _AdmissionKeysStub()

    def get_features(workspace_id: str) -> FeatureModel:
        del workspace_id
        features = FeatureModel()
        plan = state["plan"]
        assert isinstance(plan, CloudPlan)
        features.billing.subscription.plan = plan
        return features

    def get_rate_limit(workspace_id: str) -> KnowledgeRateLimitModel:
        del workspace_id
        plan = state["plan"]
        subscription_plan = "sandbox" if plan == CloudPlan.SANDBOX else "professional"
        return KnowledgeRateLimitModel(enabled=True, limit=10, subscription_plan=subscription_plan)

    limits = KnowledgeApiLimitsGateway(
        redis=redis,
        get_features=get_features,
        get_vector_space=lambda _workspace_id: VectorSpaceLimitationModel(size=1, limit=100),
        get_knowledge_rate_limit=get_rate_limit,
        rate_limit_logs=rate_limit_logs,
        subscription_limits=True,
    )
    admission = DatasetAdmissionService(
        datasets=_AdmissionDatasetsStub(),
        keys=keys,
        workspaces=_AdmissionWorkspacesStub(),
        limits=limits,
    )
    segments = create_autospec(DatasetSegmentApplicationService, instance=True, spec_set=True)
    child = _child_record()
    segments.create_child_chunk.return_value = child
    segments.update_child_chunk.return_value = child.model_copy(update={"content": "updated"})
    account = make_account(account_id="owner-1", role=TenantAccountRole.OWNER)

    services_stub = SimpleNamespace(
        knowledge=SimpleNamespace(admission=admission, segments=segments),
        accounts=SimpleNamespace(identity=_AccountIdentityStub(account=account)),
    )

    def validate_token(_scope: str) -> object:
        auth_error = state["auth_error"]
        if isinstance(auth_error, Exception):
            raise auth_error
        return SimpleNamespace(tenant_id="workspace-1", id="api-key-1")

    monkeypatch.setattr(flask_admission, "validate_and_get_api_token", validate_token)
    monkeypatch.setattr(flask_admission, "application_services", lambda: services_stub)
    monkeypatch.setattr(service_segment_controller, "application_services", lambda: services_stub)

    def set_plan(plan: CloudPlan) -> None:
        state["plan"] = plan

    def set_auth_error(error: Exception | None) -> None:
        state["auth_error"] = error

    return _ChildChunkServiceRoutes(
        client=app.test_client(),
        segments=segments,
        redis=redis,
        keys=keys,
        rate_limit_logs=rate_limit_logs,
        set_plan=set_plan,
        set_auth_error=set_auth_error,
    )


_SERVICE_CHILD_CHUNKS_PATH = f"/datasets/{_DATASET_ID}/documents/{_DOCUMENT_ID}/segments/{_SEGMENT_ID}/child_chunks"
_SERVICE_CHILD_CHUNK_ITEM_PATH = f"{_SERVICE_CHILD_CHUNKS_PATH}/{_CHILD_ID}"


def test_service_api_child_chunk_delete_allows_authorized_sandbox(
    child_chunk_service_routes: _ChildChunkServiceRoutes,
) -> None:
    response = child_chunk_service_routes.client.delete(
        _SERVICE_CHILD_CHUNK_ITEM_PATH,
        headers={"Authorization": "Bearer dataset-token"},
    )

    assert response.status_code == 204
    child_chunk_service_routes.segments.delete_child_chunk.assert_called_once()


def test_service_api_child_chunk_delete_preserves_auth_scope_and_rate_limit(
    child_chunk_service_routes: _ChildChunkServiceRoutes,
) -> None:
    # 1. Authentication failure -> 401
    child_chunk_service_routes.set_auth_error(Unauthorized("Invalid Authorization token."))
    unauth_response = child_chunk_service_routes.client.delete(_SERVICE_CHILD_CHUNK_ITEM_PATH)
    assert unauth_response.status_code == 401
    child_chunk_service_routes.segments.delete_child_chunk.assert_not_called()

    # 2. Out-of-scope dataset key -> 403
    child_chunk_service_routes.set_auth_error(None)
    child_chunk_service_routes.keys.scope = DatasetApiKeyScope(
        dataset_ids=frozenset({"99999999-0000-0000-0000-000000000009"}),
        restricted=True,
    )
    scope_response = child_chunk_service_routes.client.delete(
        _SERVICE_CHILD_CHUNK_ITEM_PATH,
        headers={"Authorization": "Bearer dataset-token"},
    )
    assert scope_response.status_code == 403
    child_chunk_service_routes.segments.delete_child_chunk.assert_not_called()

    # 3. Knowledge rate limit exceeded -> 403
    child_chunk_service_routes.keys.scope = DatasetApiKeyScope(
        dataset_ids=frozenset({str(_DATASET_ID)}),
        restricted=True,
    )
    child_chunk_service_routes.redis.request_count = 11
    rate_limit_response = child_chunk_service_routes.client.delete(
        _SERVICE_CHILD_CHUNK_ITEM_PATH,
        headers={"Authorization": "Bearer dataset-token"},
    )
    assert rate_limit_response.status_code == 403
    assert len(child_chunk_service_routes.rate_limit_logs.events) == 1
    child_chunk_service_routes.segments.delete_child_chunk.assert_not_called()


def test_service_api_child_chunk_edit_allows_authorized_sandbox(
    child_chunk_service_routes: _ChildChunkServiceRoutes,
) -> None:
    response = child_chunk_service_routes.client.patch(
        _SERVICE_CHILD_CHUNK_ITEM_PATH,
        json={"content": "updated"},
        headers={"Authorization": "Bearer dataset-token"},
    )

    assert response.status_code == 200
    assert response.get_json()["data"]["content"] == "updated"
    child_chunk_service_routes.segments.update_child_chunk.assert_called_once()


def test_service_api_child_chunk_create_blocks_sandbox_and_allows_paid_plan(
    child_chunk_service_routes: _ChildChunkServiceRoutes,
) -> None:
    sandbox_response = child_chunk_service_routes.client.post(
        _SERVICE_CHILD_CHUNKS_PATH,
        json={"content": "new child"},
        headers={"Authorization": "Bearer dataset-token"},
    )
    assert sandbox_response.status_code == 403
    assert "upgrade to a paid plan" in sandbox_response.get_json()["message"]
    child_chunk_service_routes.segments.create_child_chunk.assert_not_called()

    child_chunk_service_routes.set_plan(CloudPlan.PROFESSIONAL)
    paid_response = child_chunk_service_routes.client.post(
        _SERVICE_CHILD_CHUNKS_PATH,
        json={"content": "new child"},
        headers={"Authorization": "Bearer dataset-token"},
    )
    assert paid_response.status_code == 200
    assert paid_response.get_json()["data"]["content"] == "child"
    child_chunk_service_routes.segments.create_child_chunk.assert_called_once()
