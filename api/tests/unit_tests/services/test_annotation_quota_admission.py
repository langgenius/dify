"""Unified workspace annotation quota admission, non-blocking existing operations, and concurrency tests (SNP-1341)."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
import sqlalchemy as sa
from flask import Blueprint, Flask
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from constants import COOKIE_NAME_CSRF_TOKEN, HEADER_NAME_CSRF_TOKEN
from controllers.console.app import annotation as console_annotation
from controllers.console.wraps import _is_setup_completed
from controllers.service_api.app import annotation as service_api_annotation
from enums import DeploymentEdition
from enums.account import TenantAccountRole
from extensions.ext_application_services import build_application_services
from extensions.ext_database import db
from extensions.ext_login import DifyLoginManager, bind_account_loader, load_user_from_request, unauthorized_handler
from extensions.ext_redis import RedisClientWrapper
from libs.datetime_utils import naive_utc_now
from libs.external_api import ExternalApi
from libs.passport import PassportService
from libs.token import generate_csrf_token
from models import Account, App, Tenant
from models.account import TenantAccountJoin
from models.base import TypeBase
from models.dataset import DatasetCollectionBinding
from models.enums import AppStatus, CollectionBindingType, ConversationFromSource
from models.model import AppAnnotationSetting, DifySetup, MessageAnnotation
from models.resource_access_token import (
    ResourceAccessToken,
    ResourceAccessTokenRelation,
    ResourceAccessTokenResourceType,
)
from repositories.annotation_repository import AnnotationRepository, count_workspace_annotations_in_session
from services.annotation_command_service import (
    ANNOTATION_QUOTA_EXCEEDED_MESSAGE,
    AnnotationCommandService,
    AnnotationQuotaExceededError,
)
from services.annotation_import_service import (
    AnnotationImportJob,
    AnnotationImportLimits,
    AnnotationImportQuota,
    AnnotationImportService,
)
from services.entities.feature_entities import FeatureModel, LimitationModel
from services.feature_service import FeatureService
from tasks.annotation import batch_import_annotations_task as batch_task_module
from tests.helpers.unit.model_factories import make_account, make_app, make_conversation, make_message


class _InMemoryRedis:
    """Minimal Redis stub for CSV batch import worker and job status tests."""

    def __init__(self) -> None:
        self.values: dict[str, bytes] = {}
        self.zsets: dict[str, dict[str, float]] = {}

    def get(self, key: str) -> bytes | None:
        return self.values.get(key)

    def set(self, key: str, value: str | bytes, nx: bool = False, **_kwargs: object) -> bool:
        if nx and key in self.values:
            return False
        self.values[key] = value.encode() if isinstance(value, str) else value
        return True

    def setex(self, key: str, _ttl: int, value: str | bytes) -> bool:
        self.values[key] = value.encode() if isinstance(value, str) else value
        return True

    def delete(self, *keys: str) -> int:
        deleted = 0
        for key in keys:
            if key in self.values:
                del self.values[key]
                deleted += 1
        return deleted

    def expire(self, _key: str, _ttl: int, **_kwargs: object) -> bool:
        return True

    def zadd(self, key: str, mapping: dict[str, float], **_kwargs: object) -> int:
        bucket = self.zsets.setdefault(key, {})
        bucket.update(mapping)
        return len(mapping)

    def zrem(self, key: str, *members: str) -> int:
        bucket = self.zsets.get(key, {})
        removed = 0
        for member in members:
            if member in bucket:
                del bucket[member]
                removed += 1
        return removed

    def zremrangebyscore(self, key: str, min_score: float, max_score: float) -> int:
        bucket = self.zsets.get(key, {})
        to_remove = [member for member, score in bucket.items() if min_score <= score <= max_score]
        for member in to_remove:
            del bucket[member]
        return len(to_remove)

    def zcard(self, key: str) -> int:
        return len(self.zsets.get(key, {}))

    def register_script(self, script: str) -> Callable[..., int]:
        del script
        return lambda *_args, **_kwargs: 1


class _InMemoryImportJobStore:
    def __init__(self) -> None:
        self.created_jobs: dict[str, tuple[str, str]] = {}

    def record_request(self, *, tenant_id: str, window_seconds: int, now_ms: int) -> int:
        del tenant_id, window_seconds, now_ms
        return 1

    def count_active(self, *, tenant_id: str, now_ms: int) -> int:
        del tenant_id, now_ms
        return 0

    def create(self, *, tenant_id: str, app_id: str, job_id: str, now_ms: int) -> None:
        del now_ms
        self.created_jobs[job_id] = (tenant_id, app_id)

    def release(self, *, tenant_id: str, app_id: str, job_id: str) -> None:
        del tenant_id, app_id
        self.created_jobs.pop(job_id, None)

    def get(self, *, tenant_id: str, app_id: str, job_id: str) -> AnnotationImportJob | None:
        if self.created_jobs.get(job_id) != (tenant_id, app_id):
            return None
        return AnnotationImportJob(job_id=job_id, job_status="waiting")


@dataclass(frozen=True)
class _HttpHarness:
    app: Flask
    tenant: Tenant
    account: Account
    primary_app: App
    secondary_app: App
    disabled_app: App
    token: ResourceAccessToken
    factory: sessionmaker[Session]
    redis: _InMemoryRedis

    def console_headers(self) -> tuple[dict[str, str], str]:
        csrf = generate_csrf_token(self.account.id)
        headers = {
            HEADER_NAME_CSRF_TOKEN: csrf,
            "Authorization": f"Bearer {PassportService().issue({'user_id': self.account.id})}",
        }
        return headers, csrf

    def service_headers(self, *, app_id: str | None = None) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self.token.token}"}
        if app_id is not None:
            headers["X-Dify-App-ID"] = app_id
        return headers


def _patch_annotation_features(
    monkeypatch: pytest.MonkeyPatch,
    *,
    limit: int,
    stale_size: int = 0,
) -> None:
    features = FeatureModel(annotation_quota_limit=LimitationModel(size=stale_size, limit=limit))
    monkeypatch.setattr(FeatureService, "get_features", classmethod(lambda _cls, *_args, **_kwargs: features))


@pytest.fixture
def http_harness(
    config_overrides: Callable[..., None],
    sqlite_session_factory: sessionmaker[Session],
) -> Iterator[_HttpHarness]:
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
        SECRET_KEY="annotation-quota-test-secret-key-32bytes",
        LOGIN_DISABLED=False,
        INIT_PASSWORD="",
        CONSOLE_API_URL="http://localhost",
        CONSOLE_WEB_URL="http://localhost",
        COOKIE_DOMAIN="",
        RBAC_ENABLED=False,
    )
    tenant = Tenant(name="Quota Workspace")
    account = make_account(account_id=str(uuid4()), email=f"{uuid4()}@example.com")
    account.last_active_at = naive_utc_now()
    primary_app = make_app(app_id=str(uuid4()), tenant_id=tenant.id, name="Primary App", status=AppStatus.NORMAL)
    secondary_app = make_app(app_id=str(uuid4()), tenant_id=tenant.id, name="Secondary App", status=AppStatus.NORMAL)
    disabled_app = make_app(app_id=str(uuid4()), tenant_id=tenant.id, name="Disabled App", status=AppStatus.DISABLED)
    token = ResourceAccessToken(
        id=str(uuid4()),
        tenant_id=tenant.id,
        name="Annotation API token",
        track_id=uuid4().hex,
        token=f"sk-{uuid4()}",
        created_by=account.id,
    )
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                tenant,
                account,
                primary_app,
                secondary_app,
                disabled_app,
                TenantAccountJoin(
                    tenant_id=tenant.id,
                    account_id=account.id,
                    role=TenantAccountRole.OWNER,
                    current=True,
                ),
                token,
                ResourceAccessTokenRelation(
                    token_id=token.id,
                    resource_type=ResourceAccessTokenResourceType.APP,
                    app_id=primary_app.id,
                ),
                ResourceAccessTokenRelation(
                    token_id=token.id,
                    resource_type=ResourceAccessTokenResourceType.APP,
                    app_id=secondary_app.id,
                ),
                DifySetup(version="test"),
            ]
        )

    fake_redis = _InMemoryRedis()
    redis_wrapper = RedisClientWrapper()
    redis_wrapper._client = fake_redis  # type: ignore[assignment]

    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        RESTX_ERROR_404_HELP=False,
        SQLALCHEMY_DATABASE_URI=str(sqlite_session_factory.kw["bind"].url),
    )
    db.init_app(app)
    services = build_application_services(
        database_client=sqlite_session_factory,
        deployment_edition=DeploymentEdition.CLOUD,
        initialization_password="",
        redis=redis_wrapper,
    )
    app.extensions["application_services"] = services
    app.extensions["redis"] = redis_wrapper

    login_manager = DifyLoginManager()
    login_manager.request_loader(load_user_from_request)
    login_manager.unauthorized_handler(unauthorized_handler)
    login_manager.init_app(app)
    bind_account_loader(app, services.accounts.identity.load_user)

    console_bp = Blueprint("console", __name__, url_prefix="/console/api")
    console_api = ExternalApi(console_bp)
    console_api.add_resource(console_annotation.AnnotationApi, "/apps/<uuid:app_id>/annotations")
    console_api.add_resource(
        console_annotation.AnnotationUpdateDeleteApi, "/apps/<uuid:app_id>/annotations/<uuid:annotation_id>"
    )
    console_api.add_resource(console_annotation.AnnotationExportApi, "/apps/<uuid:app_id>/annotations/export")
    console_api.add_resource(console_annotation.MessageAnnotationCountApi, "/apps/<uuid:app_id>/annotations/count")
    console_api.add_resource(
        console_annotation.AnnotationBatchImportApi, "/apps/<uuid:app_id>/annotations/batch-import"
    )
    console_api.add_resource(
        console_annotation.AnnotationBatchImportStatusApi,
        "/apps/<uuid:app_id>/annotations/batch-import-status/<uuid:job_id>",
    )
    console_api.add_resource(
        console_annotation.AnnotationReplyActionApi, "/apps/<uuid:app_id>/annotation-reply/<string:action>"
    )
    console_api.add_resource(
        console_annotation.AnnotationReplyActionStatusApi,
        "/apps/<uuid:app_id>/annotation-reply/<string:action>/status/<uuid:job_id>",
    )
    app.register_blueprint(console_bp)

    service_bp = Blueprint("service_api_test", __name__, url_prefix="/v1")
    service_api = ExternalApi(service_bp)
    service_api.add_resource(service_api_annotation.AnnotationListApi, "/apps/annotations")
    service_api.add_resource(service_api_annotation.AnnotationUpdateDeleteApi, "/apps/annotations/<uuid:annotation_id>")
    service_api.add_resource(service_api_annotation.AnnotationReplyActionApi, "/apps/annotation-reply/<string:action>")
    service_api.add_resource(
        service_api_annotation.AnnotationReplyActionStatusApi,
        "/apps/annotation-reply/<string:action>/status/<uuid:job_id>",
    )
    app.register_blueprint(service_bp)

    _is_setup_completed.reset_success()
    try:
        yield _HttpHarness(
            app=app,
            tenant=tenant,
            account=account,
            primary_app=primary_app,
            secondary_app=secondary_app,
            disabled_app=disabled_app,
            token=token,
            factory=sqlite_session_factory,
            redis=fake_redis,
        )
    finally:
        _is_setup_completed.reset_success()


def _seed_annotations(
    factory: sessionmaker[Session],
    *,
    app_id: str,
    account_id: str,
    count: int,
) -> list[str]:
    ids: list[str] = []
    with factory.begin() as session:
        for index in range(count):
            ann = MessageAnnotation(
                app_id=app_id,
                question=f"Q-{index}",
                content=f"A-{index}",
                account_id=account_id,
            )
            session.add(ann)
            session.flush()
            ids.append(ann.id)
    return ids


def _seed_message(factory: sessionmaker[Session], *, app_id: str, account_id: str) -> str:
    conv = make_conversation(
        conversation_id=str(uuid4()),
        app_id=app_id,
        inputs={},
        from_source=ConversationFromSource.CONSOLE,
        from_account_id=account_id,
    )
    msg = make_message(
        message_id=str(uuid4()),
        app_id=app_id,
        conversation_id=conv.id,
        inputs={},
        message={},
        query="Message query",
        answer="Model answer",
        message_unit_price=Decimal(0),
        answer_unit_price=Decimal(0),
        currency="USD",
        from_source=ConversationFromSource.CONSOLE,
        from_account_id=account_id,
    )
    with factory.begin() as session:
        session.add_all([conv, msg])
    return msg.id


def test_workspace_quota_shared_across_apps_enforces_exact_boundary_for_console_and_service_api(
    http_harness: _HttpHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 5 on primary, 2 on secondary, 2 on quota-disabled app => 9 total in workspace (limit = 10).
    # Also seed annotations in another workspace to prove tenant isolation.
    other_tenant = Tenant(name="Other Workspace")
    other_app = make_app(app_id=str(uuid4()), tenant_id=other_tenant.id)
    with http_harness.factory.begin() as session:
        session.add_all([other_tenant, other_app])
    _seed_annotations(http_harness.factory, app_id=other_app.id, account_id=http_harness.account.id, count=5)
    _seed_annotations(
        http_harness.factory, app_id=http_harness.primary_app.id, account_id=http_harness.account.id, count=5
    )
    _seed_annotations(
        http_harness.factory, app_id=http_harness.secondary_app.id, account_id=http_harness.account.id, count=2
    )
    _seed_annotations(
        http_harness.factory, app_id=http_harness.disabled_app.id, account_id=http_harness.account.id, count=2
    )
    unannotated_msg_id = _seed_message(
        http_harness.factory, app_id=http_harness.primary_app.id, account_id=http_harness.account.id
    )

    # Deliberately pass a stale-high Billing size (12) to prove real-time DB count is authoritative.
    _patch_annotation_features(monkeypatch, limit=10, stale_size=12)
    cache_clears: list[str] = []
    monkeypatch.setattr(
        "extensions.ext_application_services.BillingService.clean_billing_info_cache",
        lambda tenant_id: cache_clears.append(tenant_id),
    )

    client = http_harness.app.test_client()
    headers, csrf = http_harness.console_headers()
    client.set_cookie(COOKIE_NAME_CSRF_TOKEN, csrf)

    # 9 -> 10 succeeds on Console manual create.
    created = client.post(
        f"/console/api/apps/{http_harness.primary_app.id}/annotations",
        json={"question": "Tenth Q", "answer": "Tenth A"},
        headers=headers,
    )
    assert created.status_code == 201
    assert cache_clears == [http_harness.tenant.id]

    # Now at 10/10 even with stale-low Billing size (0), all additive endpoints reject with 403.
    _patch_annotation_features(monkeypatch, limit=10, stale_size=0)

    # 1) Console manual create on secondary app -> 403.
    blocked_manual = client.post(
        f"/console/api/apps/{http_harness.secondary_app.id}/annotations",
        json={"question": "Eleventh Q", "answer": "Eleventh A"},
        headers=headers,
    )
    assert blocked_manual.status_code == 403
    assert blocked_manual.get_json()["message"] == ANNOTATION_QUOTA_EXCEEDED_MESSAGE

    # 2) Console message upsert for a message WITHOUT an existing annotation -> 403.
    blocked_upsert = client.post(
        f"/console/api/apps/{http_harness.primary_app.id}/annotations",
        json={"message_id": unannotated_msg_id, "question": "New msg Q", "answer": "New msg A"},
        headers=headers,
    )
    assert blocked_upsert.status_code == 403
    assert blocked_upsert.get_json()["message"] == ANNOTATION_QUOTA_EXCEEDED_MESSAGE

    # 3) Service API single create -> 403.
    blocked_service = client.post(
        "/v1/apps/annotations",
        json={"question": "Service Q", "answer": "Service A"},
        headers=http_harness.service_headers(app_id=http_harness.primary_app.id),
    )
    assert blocked_service.status_code == 403
    assert blocked_service.get_json()["message"] == ANNOTATION_QUOTA_EXCEEDED_MESSAGE

    with http_harness.factory() as session:
        assert count_workspace_annotations_in_session(session, tenant_id=http_harness.tenant.id) == 10


def test_over_quota_existing_annotations_remain_readable_editable_deletable_and_reply_switch_is_blocked(
    http_harness: _HttpHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Simulate downgrade: 12 existing annotations under limit = 10.
    ann_ids = _seed_annotations(
        http_harness.factory, app_id=http_harness.primary_app.id, account_id=http_harness.account.id, count=11
    )
    existing_msg_id = _seed_message(
        http_harness.factory, app_id=http_harness.primary_app.id, account_id=http_harness.account.id
    )
    with http_harness.factory.begin() as session:
        msg_ann = MessageAnnotation(
            app_id=http_harness.primary_app.id,
            message_id=existing_msg_id,
            question="Existing msg Q",
            content="Existing msg A",
            account_id=http_harness.account.id,
        )
        session.add(msg_ann)
        session.flush()
        msg_ann_id = msg_ann.id

    _patch_annotation_features(monkeypatch, limit=10, stale_size=12)
    cache_clears: list[str] = []
    monkeypatch.setattr(
        "extensions.ext_application_services.BillingService.clean_billing_info_cache",
        lambda tenant_id: cache_clears.append(tenant_id),
    )

    client = http_harness.app.test_client()
    headers, csrf = http_harness.console_headers()
    client.set_cookie(COOKIE_NAME_CSRF_TOKEN, csrf)

    # Read operations succeed at 12/10.
    assert (
        client.get(f"/console/api/apps/{http_harness.primary_app.id}/annotations", headers=headers).status_code == 200
    )
    assert (
        client.get(f"/console/api/apps/{http_harness.primary_app.id}/annotations/count", headers=headers).get_json()[
            "count"
        ]
        == 12
    )
    assert (
        client.get(f"/console/api/apps/{http_harness.primary_app.id}/annotations/export", headers=headers).status_code
        == 200
    )

    # Read-only status endpoints are NOT blocked by 403 (return 404 for unknown job instead of 403).
    assert (
        client.get(
            f"/console/api/apps/{http_harness.primary_app.id}/annotation-reply/enable/status/{uuid4()}",
            headers=headers,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/console/api/apps/{http_harness.primary_app.id}/annotations/batch-import-status/{uuid4()}",
            headers=headers,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/v1/apps/annotation-reply/enable/status/{uuid4()}",
            headers=http_harness.service_headers(app_id=http_harness.primary_app.id),
        ).status_code
        == 404
    )

    # Reply switch (enable & disable) IS blocked at 12/10 on both Console and Service API.
    reply_payload = {
        "score_threshold": 0.8,
        "embedding_provider_name": "openai",
        "embedding_model_name": "text-embedding-3-small",
    }
    for action in ("enable", "disable"):
        reply_res = client.post(
            f"/console/api/apps/{http_harness.primary_app.id}/annotation-reply/{action}",
            json=reply_payload,
            headers=headers,
        )
        assert reply_res.status_code == 403
        assert reply_res.get_json()["message"] == ANNOTATION_QUOTA_EXCEEDED_MESSAGE

        service_reply_res = client.post(
            f"/v1/apps/annotation-reply/{action}",
            json=reply_payload,
            headers=http_harness.service_headers(app_id=http_harness.primary_app.id),
        )
        assert service_reply_res.status_code == 403
        assert service_reply_res.get_json()["message"] == ANNOTATION_QUOTA_EXCEEDED_MESSAGE

    # Direct edit of existing annotation succeeds at 12/10.
    edited = client.post(
        f"/console/api/apps/{http_harness.primary_app.id}/annotations/{ann_ids[0]}",
        json={"question": "Edited Q", "answer": "Edited A"},
        headers=headers,
    )
    assert edited.status_code == 200
    assert edited.get_json()["question"] == "Edited Q"

    # Console message upsert updating an EXISTING message annotation succeeds at 12/10 without consuming quota.
    upserted = client.post(
        f"/console/api/apps/{http_harness.primary_app.id}/annotations",
        json={"message_id": existing_msg_id, "question": "Updated msg Q", "answer": "Updated msg A"},
        headers=headers,
    )
    assert upserted.status_code == 201
    assert upserted.get_json()["id"] == msg_ann_id
    assert upserted.get_json()["answer"] == "Updated msg A"

    # Service API edit succeeds at 12/10.
    service_edited = client.put(
        f"/v1/apps/annotations/{ann_ids[1]}",
        json={"question": "Service Edited Q", "answer": "Service Edited A"},
        headers=http_harness.service_headers(app_id=http_harness.primary_app.id),
    )
    assert service_edited.status_code == 200

    # Delete 3 annotations (12 -> 9): 1 via Console single delete, 2 via Console batch delete.
    assert (
        client.delete(
            f"/console/api/apps/{http_harness.primary_app.id}/annotations/{ann_ids[0]}",
            headers=headers,
        ).status_code
        == 204
    )
    assert (
        client.delete(
            f"/console/api/apps/{http_harness.primary_app.id}/annotations",
            query_string=[("annotation_id", ann_ids[1]), ("annotation_id", ann_ids[2])],
            headers=headers,
        ).status_code
        == 204
    )
    assert len(cache_clears) == 2

    # Now at 9/10 (even with stale Billing size=12): Service API create succeeds (9 -> 10).
    re_added = client.post(
        "/v1/apps/annotations",
        json={"question": "Re-added Q", "answer": "Re-added A"},
        headers=http_harness.service_headers(app_id=http_harness.secondary_app.id),
    )
    assert re_added.status_code == 201


def test_csv_batch_import_uses_live_workspace_count_and_preserves_http_200_error_msg_contract(
    http_harness: _HttpHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_annotations(
        http_harness.factory, app_id=http_harness.primary_app.id, account_id=http_harness.account.id, count=9
    )
    # Stale Billing size=0 must NOT allow importing 2 rows when DB has 9 and limit is 10.
    _patch_annotation_features(monkeypatch, limit=10, stale_size=0)

    published: list[dict[str, object]] = []
    monkeypatch.setattr(
        "extensions.ext_application_services.batch_import_annotations_task.delay",
        lambda **kwargs: published.append(kwargs),
    )
    # Rebuild services so the monkeypatched publish hook is wired into annotation_imports.
    redis_wrapper = http_harness.app.extensions["redis"]
    http_harness.app.extensions["application_services"] = build_application_services(
        database_client=http_harness.factory,
        deployment_edition=DeploymentEdition.CLOUD,
        initialization_password="",
        redis=redis_wrapper,
    )

    client = http_harness.app.test_client()
    headers, csrf = http_harness.console_headers()
    client.set_cookie(COOKIE_NAME_CSRF_TOKEN, csrf)

    # 9 existing + 2 CSV rows > 10 -> rejected whole-batch with HTTP 200 error_msg, no job/task published.
    two_row_csv = b"question,answer\nQ1,A1\nQ2,A2\n"
    rejected = client.post(
        f"/console/api/apps/{http_harness.secondary_app.id}/annotations/batch-import",
        data={"file": (BytesIO(two_row_csv), "batch.csv")},
        content_type="multipart/form-data",
        headers=headers,
    )
    assert rejected.status_code == 200
    body = rejected.get_json()
    assert body["job_id"] is None
    assert "exceeds the limit of your subscription" in body["error_msg"]
    assert published == []

    # 9 existing + 1 CSV row == 10 (even if Billing cached size is stale 12) -> accepted!
    _patch_annotation_features(monkeypatch, limit=10, stale_size=12)
    one_row_csv = b"question,answer\nQ1,A1\n"
    accepted = client.post(
        f"/console/api/apps/{http_harness.secondary_app.id}/annotations/batch-import",
        data={"file": (BytesIO(one_row_csv), "one.csv")},
        content_type="multipart/form-data",
        headers=headers,
    )
    assert accepted.status_code == 200
    accepted_body = accepted.get_json()
    assert accepted_body["job_id"] is not None
    assert accepted_body["job_status"] == "waiting"
    assert accepted_body["record_count"] == 1
    assert len(published) == 1


def test_unlimited_and_community_editions_allow_additions_and_batch_imports(
    http_harness: _HttpHarness,
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    _seed_annotations(
        http_harness.factory, app_id=http_harness.primary_app.id, account_id=http_harness.account.id, count=12
    )
    client = http_harness.app.test_client()
    headers, csrf = http_harness.console_headers()
    client.set_cookie(COOKIE_NAME_CSRF_TOKEN, csrf)

    # Cloud unlimited (limit = 0): single create and CSV validation both pass.
    _patch_annotation_features(monkeypatch, limit=0, stale_size=12)
    res_console = client.post(
        f"/console/api/apps/{http_harness.primary_app.id}/annotations",
        json={"question": "Unlimited Q", "answer": "Unlimited A"},
        headers=headers,
    )
    assert res_console.status_code == 201
    res_service = client.post(
        "/v1/apps/annotations",
        json={"question": "Unlimited Service Q", "answer": "Unlimited Service A"},
        headers=http_harness.service_headers(app_id=http_harness.primary_app.id),
    )
    assert res_service.status_code == 201

    job_store = _InMemoryImportJobStore()
    published: list[dict[str, object]] = []

    def _unlimited_quota(*, tenant_id: str) -> AnnotationImportQuota:
        del tenant_id
        return AnnotationImportQuota(limit=0, size=14)

    import_service = AnnotationImportService(
        apps=AnnotationRepository(session_factory=http_harness.factory),
        jobs=job_store,
        publish=lambda **kwargs: published.append(dict(kwargs)),
        quota=_unlimited_quota,
        limits=AnnotationImportLimits(
            min_records=1, max_records=100, requests_per_minute=10, requests_per_hour=100, max_concurrent=5
        ),
    )
    result = import_service.import_csv(
        tenant_id=http_harness.tenant.id,
        app_id=http_harness.primary_app.id,
        account_id=http_harness.account.id,
        stream=BytesIO(b"question,answer\nQ1,A1\nQ2,A2\n"),
    )
    assert result.record_count == 2
    assert len(published) == 1

    # Community edition ignores Cloud limits altogether.
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
    res_community = client.post(
        "/v1/apps/annotations",
        json={"question": "Community Q", "answer": "Community A"},
        headers=http_harness.service_headers(app_id=http_harness.primary_app.id),
    )
    assert res_community.status_code == 201


def test_batch_import_worker_rechecks_quota_under_lock_and_never_partially_imports(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    tenant = Tenant(name="Worker Workspace")
    account = make_account(account_id=str(uuid4()), email=f"{uuid4()}@example.com")
    app_model = make_app(app_id=str(uuid4()), tenant_id=tenant.id)
    binding = DatasetCollectionBinding(
        provider_name="openai",
        model_name="text-embedding-3-small",
        collection_name="annotation_col",
        type=CollectionBindingType.ANNOTATION,
    )
    with sqlite_session_factory.begin() as session:
        session.add_all([tenant, account, app_model, binding])
        session.flush()
        session.add(
            AppAnnotationSetting(
                app_id=app_model.id,
                score_threshold=0.8,
                collection_binding_id=binding.id,
                created_user_id=account.id,
                updated_user_id=account.id,
            )
        )
    _seed_annotations(sqlite_session_factory, app_id=app_model.id, account_id=account.id, count=9)
    _patch_annotation_features(monkeypatch, limit=10, stale_size=0)

    fake_redis = _InMemoryRedis()
    monkeypatch.setattr(batch_task_module, "redis_client", fake_redis)
    monkeypatch.setattr(batch_task_module, "session_factory", SimpleNamespace(create_session=sqlite_session_factory))
    vector_mock = MagicMock()
    monkeypatch.setattr(batch_task_module, "Vector", vector_mock)
    cache_clears: list[str] = []
    monkeypatch.setattr(
        batch_task_module.BillingService, "clean_billing_info_cache", lambda tid: cache_clears.append(tid)
    )

    # Case 1: 9 existing + 2 batch > 10 -> whole batch rejected before insert or vector indexing.
    job_rejected = str(uuid4())
    fake_redis.zadd(f"annotation_import_active:{tenant.id}", {job_rejected: 1.0})
    batch_task_module.batch_import_annotations_task.run(
        job_id=job_rejected,
        content_list=[{"question": "Q1", "answer": "A1"}, {"question": "Q2", "answer": "A2"}],
        app_id=app_model.id,
        tenant_id=tenant.id,
        user_id=account.id,
    )
    assert fake_redis.get(f"app_annotation_batch_import_{job_rejected}") == b"error"
    assert b"exceeds the limit of your subscription" in (
        fake_redis.get(f"app_annotation_batch_import_error_msg_{job_rejected}") or b""
    )
    assert fake_redis.zcard(f"annotation_import_active:{tenant.id}") == 0
    vector_mock.assert_not_called()
    with sqlite_session_factory() as session:
        assert count_workspace_annotations_in_session(session, tenant_id=tenant.id) == 9

    # Case 2: 9 existing + 1 batch == 10, but Vector.create fails -> compensating delete leaves 9 rows.
    failing_vector = MagicMock()
    failing_vector.create.side_effect = RuntimeError("vector unavailable")
    vector_mock.return_value = failing_vector
    job_vec_fail = str(uuid4())
    batch_task_module.batch_import_annotations_task.run(
        job_id=job_vec_fail,
        content_list=[{"question": "Q-fail", "answer": "A-fail"}],
        app_id=app_model.id,
        tenant_id=tenant.id,
        user_id=account.id,
    )
    assert fake_redis.get(f"app_annotation_batch_import_{job_vec_fail}") == b"error"
    with sqlite_session_factory() as session:
        assert count_workspace_annotations_in_session(session, tenant_id=tenant.id) == 9

    # Case 3: 9 existing + 1 batch == 10, Vector.create succeeds -> committed (10 rows), cache invalidated.
    ok_vector = MagicMock()
    vector_mock.return_value = ok_vector
    job_ok = str(uuid4())
    batch_task_module.batch_import_annotations_task.run(
        job_id=job_ok,
        content_list=[{"question": "Q-ok", "answer": "A-ok"}],
        app_id=app_model.id,
        tenant_id=tenant.id,
        user_id=account.id,
    )
    assert fake_redis.get(f"app_annotation_batch_import_{job_ok}") == b"completed"
    ok_vector.create.assert_called_once()
    assert tenant.id in cache_clears
    with sqlite_session_factory() as session:
        assert count_workspace_annotations_in_session(session, tenant_id=tenant.id) == 10


def test_concurrent_last_slot_contention_serializes_across_apps_and_same_message_upsert(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "concurrent_annotation_quota.sqlite3"
    engine = sa.create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(engine, "connect")
    def _configure_sqlite(dbapi_connection: object, _connection_record: object) -> None:
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()

    TypeBase.metadata.create_all(engine)
    concurrent_factory = sessionmaker(bind=engine, expire_on_commit=False)

    try:
        tenant = Tenant(name="Concurrent Workspace")
        account = make_account(account_id=str(uuid4()), email=f"{uuid4()}@example.com")
        app_a = make_app(app_id=str(uuid4()), tenant_id=tenant.id, name="App A")
        app_b = make_app(app_id=str(uuid4()), tenant_id=tenant.id, name="App B")
        with concurrent_factory.begin() as session:
            session.add_all([tenant, account, app_a, app_b])
        _seed_annotations(concurrent_factory, app_id=app_a.id, account_id=account.id, count=9)

        def _fixed_limit(*, tenant_id: str) -> int:
            del tenant_id
            return 10

        repo = AnnotationRepository(session_factory=concurrent_factory)
        service = AnnotationCommandService(
            annotations=repo,
            add_index=lambda **_kwargs: None,
            update_index=lambda **_kwargs: None,
            delete_index=lambda **_kwargs: None,
            resolve_quota_limit=_fixed_limit,
        )

        # Case A: Console upsert on App A vs Service API create on App B race for the 10th slot.
        barrier = threading.Barrier(2)
        winners: list[str] = []
        quota_errors: list[AnnotationQuotaExceededError] = []
        unexpected: list[Exception] = []
        mu = threading.Lock()

        def _race_console() -> None:
            try:
                barrier.wait(timeout=5)
                service.upsert(
                    tenant_id=tenant.id,
                    app_id=app_a.id,
                    account_id=account.id,
                    message_id=None,
                    question="Race Console Q",
                    answer="Race Console A",
                    content=None,
                )
                with mu:
                    winners.append("console")
            except AnnotationQuotaExceededError as exc:
                with mu:
                    quota_errors.append(exc)
            except Exception as exc:
                with mu:
                    unexpected.append(exc)

        def _race_service_api() -> None:
            try:
                barrier.wait(timeout=5)
                service.create(
                    tenant_id=tenant.id,
                    app_id=app_b.id,
                    account_id=account.id,
                    question="Race Service Q",
                    answer="Race Service A",
                )
                with mu:
                    winners.append("service_api")
            except AnnotationQuotaExceededError as exc:
                with mu:
                    quota_errors.append(exc)
            except Exception as exc:
                with mu:
                    unexpected.append(exc)

        t1 = threading.Thread(target=_race_console)
        t2 = threading.Thread(target=_race_service_api)
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)

        assert unexpected == []
        assert len(winners) == 1
        assert len(quota_errors) == 1
        with concurrent_factory() as session:
            assert count_workspace_annotations_in_session(session, tenant_id=tenant.id) == 10

        # Case B: Delete 1 back to 9/10, then two threads race to upsert the SAME message_id.
        with concurrent_factory.begin() as session:
            one = session.scalars(select(MessageAnnotation).limit(1)).one()
            session.delete(one)
        shared_msg_id = _seed_message(concurrent_factory, app_id=app_a.id, account_id=account.id)

        barrier2 = threading.Barrier(2)
        returned_ids: list[str] = []
        unexpected2: list[Exception] = []

        def _race_same_message(label: str) -> None:
            try:
                barrier2.wait(timeout=5)
                rec = service.upsert(
                    tenant_id=tenant.id,
                    app_id=app_a.id,
                    account_id=account.id,
                    message_id=shared_msg_id,
                    question=f"Same msg {label}",
                    answer=f"Answer {label}",
                    content=None,
                )
                with mu:
                    returned_ids.append(rec.id)
            except Exception as exc:
                with mu:
                    unexpected2.append(exc)

        t3 = threading.Thread(target=_race_same_message, args=("A",))
        t4 = threading.Thread(target=_race_same_message, args=("B",))
        t3.start()
        t4.start()
        t3.join(timeout=10)
        t4.join(timeout=10)

        assert unexpected2 == []
        assert len(returned_ids) == 2
        assert returned_ids[0] == returned_ids[1]
        with concurrent_factory() as session:
            assert count_workspace_annotations_in_session(session, tenant_id=tenant.id) == 10
    finally:
        engine.dispose()
