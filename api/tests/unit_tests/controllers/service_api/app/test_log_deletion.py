"""End-to-end HTTP admission, safety gate, strict filter, and lifecycle tests for Service API log deletions."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from http import HTTPStatus
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, scoped_session, sessionmaker
from werkzeug.test import TestResponse

from controllers.service_api import bp as service_api_bp
from controllers.service_api import wraps as service_api_wraps
from enums import CloudPlan, DeploymentEdition
from extensions.ext_application_services import build_application_services
from extensions.ext_database import db
from extensions.ext_redis import RedisClientWrapper
from models import (
    Account,
    App,
    AppMode,
    Conversation,
    EndUser,
    Message,
    Tenant,
    TenantAccountJoin,
)
from models.account import TenantAccountRole
from models.enums import (
    ApiTokenType,
    ConversationFromSource,
    EndUserType,
    InvokeFrom,
)
from models.log_deletion import AppLogDeletionTask
from models.model import ApiToken
from models.resource_access_token import (
    ResourceAccessToken,
    ResourceAccessTokenRelation,
    ResourceAccessTokenResourceType,
)
from repositories.log_deletion.gray_seed import seed_gray_logs
from services.errors.billing import BillingError
from services.feature_service import FeatureService
from services.log_deletion.queue_adapters import RedisLogDeletionWorkspaceQueue
from tasks.log_deletion_tasks import CeleryLogDeletionDispatcher
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.redis_commands import RedisCommandEmulator

_SEED_AT = datetime(2026, 5, 10, 12)


@dataclass
class _InMemoryWorkspaceQueue:
    """Minimal in-memory FIFO queue matching ``RedisLogDeletionWorkspaceQueue`` for offline HTTP tests."""

    queues: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    reserved: dict[str, tuple[str, str]] = field(default_factory=dict)

    def enqueue(self, *, tenant_id: str, app_id: str, task_id: str) -> bool:
        items = self.queues.setdefault(tenant_id, [])
        entry = (app_id, task_id)
        if entry not in items:
            items.append(entry)
        return items[0] == entry

    def reserve_head(self, *, tenant_id: str) -> tuple[str, str] | None:
        items = self.queues.get(tenant_id)
        if not items or tenant_id in self.reserved:
            return None
        self.reserved[tenant_id] = items[0]
        return items[0]

    def release_and_peek_next(self, *, tenant_id: str, app_id: str, task_id: str) -> tuple[str, str] | None:
        items = self.queues.get(tenant_id)
        entry = (app_id, task_id)
        if items and entry in items:
            items.remove(entry)
        if self.reserved.get(tenant_id) == entry:
            del self.reserved[tenant_id]
        return items[0] if items else None

    def release_dispatch_lease(self, *, tenant_id: str, app_id: str, task_id: str) -> None:
        if self.reserved.get(tenant_id) == (app_id, task_id):
            del self.reserved[tenant_id]


@dataclass
class _BillingPlanStub:
    plan: CloudPlan | None = CloudPlan.PROFESSIONAL
    raise_error: bool = False

    def get_workspace_plan(self, _cls: type[FeatureService], tenant_id: str) -> CloudPlan | None:
        del _cls, tenant_id
        if self.raise_error:
            raise BillingError("billing service unreachable")
        return self.plan


@dataclass
class _ServiceLogDeletionHarness:
    client: FlaskClient
    sessions: sessionmaker[Session]
    redis: RedisClientWrapper
    tenant_id: str
    account_id: str
    billing: _BillingPlanStub
    dispatched: list[tuple[str, str, str]] = field(default_factory=list)

    def create_app_with_tokens(
        self,
        *,
        mode: AppMode,
        enable_api: bool = True,
        enable_api_log_deletion: bool = True,
    ) -> tuple[str, str, str]:
        """Create an app, both tokens and an optional temporary Redis grant.

        Returns ``(app_id, api_token_secret, resource_token_secret)``.
        """
        with self.sessions.begin() as session:
            app_model = App(
                tenant_id=self.tenant_id,
                name=f"App-{mode.value}",
                mode=mode,
                enable_site=True,
                enable_api=enable_api,
            )
            session.add(app_model)
            session.flush()

            api_token = ApiToken(
                tenant_id=self.tenant_id,
                app_id=app_model.id,
                token=f"app-{uuid4().hex}",
                type=ApiTokenType.APP,
            )
            resource_token = ResourceAccessToken(
                tenant_id=self.tenant_id,
                name=f"rat-{mode.value}",
                token=f"sk-{uuid4().hex}",
                track_id=uuid4().hex,
                created_by=self.account_id,
            )
            session.add_all([api_token, resource_token])
            session.flush()
            session.add(
                ResourceAccessTokenRelation(
                    token_id=resource_token.id,
                    resource_type=ResourceAccessTokenResourceType.APP,
                    app_id=app_model.id,
                )
            )
            session.flush()
            app_id, token, rat = app_model.id, api_token.token, resource_token.token
        if enable_api_log_deletion:
            self.redis.set(f"log_deletion_gray:service_api:{self.tenant_id}:{app_id}", "1", ex=3600)
        return app_id, token, rat

    def auth_headers(self, token: str, *, app_id: str | None = None) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {token}"}
        if app_id is not None:
            headers["X-Dify-App-ID"] = app_id
        return headers

    def post(self, path: str, *, token: str | None, json_body: object, app_id: str | None = None) -> TestResponse:
        headers = self.auth_headers(token, app_id=app_id) if token is not None else {}
        return self.client.post(path, headers=headers, json=json_body)

    def get(self, path: str, *, token: str | None, app_id: str | None = None) -> TestResponse:
        headers = self.auth_headers(token, app_id=app_id) if token is not None else {}
        return self.client.get(path, headers=headers)

    def task_count(self) -> int:
        with self.sessions() as session:
            return session.scalar(select(func.count()).select_from(AppLogDeletionTask)) or 0

    def seed(self, app_id: str, *, count: int = 1) -> tuple[str, str]:
        """Use the gray CLI's generator and return the public session marker and the private user UUID."""
        marker = f"logdel-test-{uuid4().hex}"
        user_id = seed_gray_logs(
            self.sessions,
            tenant_id=self.tenant_id,
            app_id=app_id,
            session_id=marker,
            count=count,
            created_at=_SEED_AT,
        )
        return marker, user_id

    def assert_scoped_task(self, task_id: str, user_id: str) -> None:
        """Check that the persisted filter only selects the seeded user at its exact timestamp."""
        with self.sessions() as session:
            task = session.get(AppLogDeletionTask, task_id)
            assert task is not None
            filters = task.filters_snapshot
            assert filters["end_user_ids"] == [user_id]
            assert filters["end_user_session_ids"] == []
            assert filters["account_ids"] == []
            bounds = ("created_at__after", "created_at__before") if task.log_kind == "workflow" else ("start", "end")
            for field_name in bounds:
                assert filters[field_name] == "2026-05-10T12:00:00Z"


@pytest.fixture
def harness(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    redis_transport: tuple[RedisClientWrapper, MagicMock],
) -> Iterator[_ServiceLogDeletionHarness]:
    """Exercise the HTTP gates with isolated temporary grants and a local dispatch queue."""
    redis, commands = redis_transport
    commands.side_effect = RedisCommandEmulator()
    billing = _BillingPlanStub()
    dispatched: list[tuple[str, str, str]] = []
    queue = _InMemoryWorkspaceQueue()

    def _record_dispatch(_self: CeleryLogDeletionDispatcher, *, tenant_id: str, app_id: str, task_id: str) -> None:
        dispatched.append((tenant_id, app_id, task_id))

    monkeypatch.setattr(CeleryLogDeletionDispatcher, "dispatch", _record_dispatch)
    monkeypatch.setattr(
        RedisLogDeletionWorkspaceQueue,
        "enqueue",
        lambda _self, *, tenant_id, app_id, task_id: queue.enqueue(tenant_id=tenant_id, app_id=app_id, task_id=task_id),
    )
    monkeypatch.setattr(
        RedisLogDeletionWorkspaceQueue,
        "reserve_head",
        lambda _self, *, tenant_id: queue.reserve_head(tenant_id=tenant_id),
    )
    monkeypatch.setattr(
        RedisLogDeletionWorkspaceQueue,
        "release_and_peek_next",
        lambda _self, *, tenant_id, app_id, task_id: queue.release_and_peek_next(
            tenant_id=tenant_id, app_id=app_id, task_id=task_id
        ),
    )
    monkeypatch.setattr(
        RedisLogDeletionWorkspaceQueue,
        "release_dispatch_lease",
        lambda _self, *, tenant_id, app_id, task_id: queue.release_dispatch_lease(
            tenant_id=tenant_id, app_id=app_id, task_id=task_id
        ),
    )
    monkeypatch.setattr(FeatureService, "get_workspace_plan", classmethod(billing.get_workspace_plan))

    with config_overrides_context(
        DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
        SECRET_KEY="service-api-log-deletion-secret-key-32-bytes",
    ):
        app = Flask(__name__)
        app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=str(sqlite_engine.url))
        db.init_app(app)
        services = build_application_services(
            database_client=sqlite_session_factory,
            deployment_edition=DeploymentEdition.COMMUNITY,
            initialization_password="",
            redis=redis,
        )
        app.extensions["application_services"] = services

        session_proxy = scoped_session(sqlite_session_factory)
        monkeypatch.setitem(service_api_wraps.db._app_engines, app, {None: sqlite_engine})
        monkeypatch.setattr(service_api_wraps.db, "session", session_proxy)

        app.register_blueprint(service_api_bp)

        with sqlite_session_factory.begin() as session:
            tenant = Tenant(name="Service API Tenant")
            account = Account(name="Workspace Owner", email="owner@example.com")
            session.add_all([tenant, account])
            session.flush()
            session.add(
                TenantAccountJoin(
                    tenant_id=tenant.id,
                    account_id=account.id,
                    role=TenantAccountRole.OWNER,
                )
            )
            tenant_id, account_id = tenant.id, account.id

        yield _ServiceLogDeletionHarness(
            client=app.test_client(),
            sessions=sqlite_session_factory,
            redis=redis,
            tenant_id=tenant_id,
            account_id=account_id,
            billing=billing,
            dispatched=dispatched,
        )
        session_proxy.remove()


# spec: app-log-deletion/a-second-submission-conflicts-with-active-work
def test_service_api_workflow_log_deletion_full_lifecycle_with_api_token_and_resource_access_token(
    harness: _ServiceLogDeletionHarness,
) -> None:
    """Run the Workflow lifecycle with both credentials and persist only the generated user's point in time."""
    app_id, api_token, rat_token = harness.create_app_with_tokens(mode=AppMode.WORKFLOW)
    marker, user_id = harness.seed(app_id, count=2)
    harness.seed(app_id)  # Same app and timestamp, different user.

    payload: dict[str, object] = {
        "created_at__after": "2026-05-01T00:00:00Z",
        "created_at__before": "2026-05-31T23:59:59Z",
        "status": "succeeded",
        "end_user_session_ids": [marker],
        "account_ids": [],
    }

    # 1. Preview returns exact count via ApiToken without creating or dispatching tasks.
    preview_resp = harness.post("/v1/workflow-log-deletions/preview", token=api_token, json_body=payload)
    assert preview_resp.status_code == HTTPStatus.OK
    assert preview_resp.get_json() == {"log_count": 2, "row_count": 2}
    assert harness.dispatched == []
    assert harness.task_count() == 0

    # 2. Create task via ApiToken returns 202 with workspace-owner attribution and dispatches once.
    create_resp = harness.post("/v1/workflow-log-deletions", token=api_token, json_body=payload)
    assert create_resp.status_code == HTTPStatus.ACCEPTED
    created = create_resp.get_json()
    assert created["app_id"] == app_id
    assert created["log_kind"] == "workflow"
    assert created["actor_type"] == "service_api_token"
    assert created["requested_by"] == harness.account_id
    assert created["status"] == "pending"
    assert created["cutoff_at"].endswith("Z")
    task_id = created["task_id"]
    harness.assert_scoped_task(task_id, user_id)
    assert harness.dispatched == [(harness.tenant_id, app_id, task_id)]
    assert harness.task_count() == 1

    # 3. Concurrent create for same app is rejected with 409 without creating or dispatching another task.
    conflict_resp = harness.post("/v1/workflow-log-deletions", token=api_token, json_body=payload)
    assert conflict_resp.status_code == HTTPStatus.CONFLICT
    assert conflict_resp.get_json()["code"] == "log_deletion_task_in_progress"
    assert harness.dispatched == [(harness.tenant_id, app_id, task_id)]
    assert harness.task_count() == 1

    # 4. Get task and list tasks return the persisted task.
    get_resp = harness.get(f"/v1/workflow-log-deletions/{task_id}", token=api_token)
    assert get_resp.status_code == HTTPStatus.OK
    assert get_resp.get_json()["task_id"] == task_id

    list_resp = harness.get("/v1/workflow-log-deletions?page=1&limit=10", token=api_token)
    assert list_resp.status_code == HTTPStatus.OK
    listed = list_resp.get_json()
    assert listed["total"] == 1
    assert listed["has_more"] is False
    assert [item["task_id"] for item in listed["data"]] == [task_id]

    # 5. Cancel pending task transitions immediately to canceled (no body required); canceling again returns 409.
    cancel_resp = harness.client.post(
        f"/v1/workflow-log-deletions/{task_id}/cancel",
        headers=harness.auth_headers(api_token),
    )
    assert cancel_resp.status_code == HTTPStatus.OK
    assert cancel_resp.get_json()["status"] == "canceled"
    assert cancel_resp.get_json()["cancel_requested"] is True

    cancel_again = harness.client.post(
        f"/v1/workflow-log-deletions/{task_id}/cancel",
        headers=harness.auth_headers(api_token),
    )
    assert cancel_again.status_code == HTTPStatus.CONFLICT
    assert cancel_again.get_json()["code"] == "log_deletion_task_not_cancelable"

    # 6. Unknown task ID returns 404 log_deletion_task_not_found.
    missing_id = str(uuid4())
    missing_get = harness.get(f"/v1/workflow-log-deletions/{missing_id}", token=api_token)
    assert missing_get.status_code == HTTPStatus.NOT_FOUND
    assert missing_get.get_json()["code"] == "log_deletion_task_not_found"

    # 7. ResourceAccessToken + X-Dify-App-ID is admitted cleanly via shared account admission.
    rat_create = harness.post("/v1/workflow-log-deletions", token=rat_token, app_id=app_id, json_body=payload)
    assert rat_create.status_code == HTTPStatus.ACCEPTED
    rat_task = rat_create.get_json()
    harness.assert_scoped_task(rat_task["task_id"], user_id)
    assert rat_task["actor_type"] == "service_api_token"
    assert rat_task["requested_by"] == harness.account_id
    assert harness.dispatched == [
        (harness.tenant_id, app_id, task_id),
        (harness.tenant_id, app_id, rat_task["task_id"]),
    ]


def test_service_api_conversation_and_agent_routes_preview_create_and_cross_app_isolation(
    harness: _ServiceLogDeletionHarness,
) -> None:
    """Exercise Chat and Agent previews using seeded users, including a debugger conversation."""
    chat_app_id, chat_token, _ = harness.create_app_with_tokens(mode=AppMode.CHAT)
    agent_app_id, agent_token, _ = harness.create_app_with_tokens(mode=AppMode.AGENT)
    chat_marker, chat_user_id = harness.seed(chat_app_id)
    agent_marker, agent_user_id = harness.seed(agent_app_id, count=2)
    with harness.sessions.begin() as session:
        # A second message counts as a row in the same conversation.
        chat_id = session.scalars(select(Conversation.id).where(Conversation.app_id == chat_app_id)).one()
        extra = Message(
            app_id=chat_app_id,
            conversation_id=chat_id,
            query="second",
            message=[{"text": "second"}],
            answer="answer",
            from_source=ConversationFromSource.API,
            from_end_user_id=chat_user_id,
            invoke_from=InvokeFrom.SERVICE_API,
        )
        extra.created_at = _SEED_AT
        extra.updated_at = _SEED_AT
        session.add(extra)
        # The debugger row must be excluded even if the user and timestamp match.
        debug = session.scalar(select(Conversation).where(Conversation.app_id == agent_app_id).limit(1))
        assert debug is not None
        debug.invoke_from = InvokeFrom.DEBUGGER

    conv_payload: dict[str, object] = {
        "start": "2026-05-01T00:00:00+00:00",
        "end": "2026-05-31T23:59:59+00:00",
        "annotation_status": "all",
        "end_user_session_ids": [chat_marker],
        "account_ids": [],
    }
    conv_preview = harness.post("/v1/conversation-log-deletions/preview", token=chat_token, json_body=conv_payload)
    assert conv_preview.status_code == HTTPStatus.OK
    assert conv_preview.get_json() == {"log_count": 1, "row_count": 2}

    conv_create = harness.post("/v1/conversation-log-deletions", token=chat_token, json_body=conv_payload)
    assert conv_create.status_code == HTTPStatus.ACCEPTED
    conv_task = conv_create.get_json()
    harness.assert_scoped_task(conv_task["task_id"], chat_user_id)

    agent_payload: dict[str, object] = {
        "start": "2026-05-01T00:00:00Z",
        "end": "2026-05-31T23:59:59Z",
        "end_user_session_ids": [agent_marker],
        "account_ids": [],
    }
    agent_preview = harness.post("/v1/agent-log-deletions/preview", token=agent_token, json_body=agent_payload)
    assert agent_preview.status_code == HTTPStatus.OK
    assert agent_preview.get_json() == {"log_count": 1, "row_count": 1}

    agent_create = harness.post("/v1/agent-log-deletions", token=agent_token, json_body=agent_payload)
    assert agent_create.status_code == HTTPStatus.ACCEPTED
    agent_task_id = agent_create.get_json()["task_id"]
    harness.assert_scoped_task(agent_task_id, agent_user_id)

    # Cross-app task lookup is isolated with 404.
    cross_get = harness.get(f"/v1/conversation-log-deletions/{agent_task_id}", token=chat_token)
    assert cross_get.status_code == HTTPStatus.NOT_FOUND
    assert cross_get.get_json()["code"] == "log_deletion_task_not_found"


def test_gray_preview_and_create_reject_unscoped_or_foreign_sessions(harness: _ServiceLogDeletionHarness) -> None:
    """An enabled app token cannot preview or queue work beyond a single local seed."""
    app_id, token, _ = harness.create_app_with_tokens(mode=AppMode.CHAT)
    other_app_id, _, _ = harness.create_app_with_tokens(mode=AppMode.CHAT)
    marker, _ = harness.seed(app_id)
    other_marker, _ = harness.seed(other_app_id)
    ordinary_id = uuid4()
    lookalike = f"logdel-test-{ordinary_id.hex}"
    with harness.sessions.begin() as session:
        ordinary = EndUser(
            id=str(ordinary_id),
            tenant_id=harness.tenant_id,
            app_id=app_id,
            type=EndUserType.SERVICE_API,
            session_id=lookalike,
            name="Regular user",
        )
        ordinary.created_at = _SEED_AT
        session.add(ordinary)

    base: dict[str, object] = {
        "start": "2026-05-01T00:00:00Z",
        "end": "2026-05-31T23:59:59Z",
        "annotation_status": "all",
        "end_user_session_ids": [marker],
        "account_ids": [],
    }
    invalid_filters: tuple[dict[str, object], ...] = (
        {"end_user_session_ids": []},
        {"end_user_session_ids": ["regular-user"]},
        {"end_user_session_ids": [lookalike]},
        {"end_user_session_ids": [other_marker]},
        {"end_user_session_ids": [marker, other_marker]},
        {"account_ids": [harness.account_id]},
        {"start": "2026-05-11T00:00:00Z"},
    )
    for overrides in invalid_filters:
        for path in ("/v1/conversation-log-deletions/preview", "/v1/conversation-log-deletions"):
            response = harness.post(path, token=token, json_body={**base, **overrides})
            assert response.status_code == HTTPStatus.BAD_REQUEST
            assert response.get_json()["code"] == "invalid_param"
    assert harness.task_count() == 0
    assert harness.dispatched == []


# spec: app-log-deletion/reject-an-unsupported-mode-or-mismatched-log-kind
# spec: app-log-deletion/a-valid-credential-alone-cannot-authorize-cleanup
# spec: app-log-deletion/free-and-downgraded-workspaces-cannot-use-cleanup
def test_service_api_log_deletion_safety_gates_toggle_enable_api_cloud_plan_and_mode_mismatch(
    harness: _ServiceLogDeletionHarness,
) -> None:
    """Exercise admission and plan checks before scoped preview for a valid seed."""
    wf_disabled_id, wf_disabled_token, _ = harness.create_app_with_tokens(
        mode=AppMode.WORKFLOW,
        enable_api=True,
        enable_api_log_deletion=False,
    )
    _, wf_api_off_token, _ = harness.create_app_with_tokens(
        mode=AppMode.WORKFLOW,
        enable_api=False,
        enable_api_log_deletion=True,
    )
    wf_enabled_id, wf_enabled_token, _ = harness.create_app_with_tokens(
        mode=AppMode.WORKFLOW,
        enable_api=True,
        enable_api_log_deletion=True,
    )
    _, rag_token, _ = harness.create_app_with_tokens(
        mode=AppMode.RAG_PIPELINE,
        enable_api=True,
        enable_api_log_deletion=True,
    )

    marker, _ = harness.seed(wf_enabled_id)
    wf_payload: dict[str, object] = {
        "created_at__after": "2026-05-01T00:00:00Z",
        "created_at__before": "2026-05-31T23:59:59Z",
        "status": None,
        "end_user_session_ids": [marker],
        "account_ids": [],
    }
    conv_payload: dict[str, object] = {
        "start": "2026-05-01T00:00:00Z",
        "end": "2026-05-31T23:59:59Z",
        "annotation_status": "all",
        "end_user_session_ids": [],
        "account_ids": [],
    }

    # 1. Missing bearer token -> 401.
    unauth = harness.post("/v1/workflow-log-deletions/preview", token=None, json_body=wf_payload)
    assert unauth.status_code == HTTPStatus.UNAUTHORIZED

    # 2. App Service API disabled (enable_api=False) -> 403 app_api_disabled even if log deletion toggle is True.
    api_off = harness.post("/v1/workflow-log-deletions/preview", token=wf_api_off_token, json_body=wf_payload)
    assert api_off.status_code == HTTPStatus.FORBIDDEN
    assert api_off.get_json()["code"] == "app_api_disabled"

    # 3. Per-app toggle disabled (default False) -> 403 api_log_deletion_disabled across all operations
    #    (evaluated before payload validation so callers with invalid/empty payloads still hit 403).
    assert wf_disabled_id
    for resp in (
        harness.post("/v1/workflow-log-deletions/preview", token=wf_disabled_token, json_body={}),
        harness.post("/v1/workflow-log-deletions", token=wf_disabled_token, json_body=wf_payload),
        harness.get("/v1/workflow-log-deletions", token=wf_disabled_token),
        harness.get(f"/v1/workflow-log-deletions/{uuid4()}", token=wf_disabled_token),
        harness.post(f"/v1/workflow-log-deletions/{uuid4()}/cancel", token=wf_disabled_token, json_body={}),
    ):
        assert resp.status_code == HTTPStatus.FORBIDDEN
        assert resp.get_json()["code"] == "api_log_deletion_disabled"

    # 4. Mode mismatch (workflow app hitting conversation route) & unsupported mode (rag-pipeline) -> 400.
    mismatch = harness.post("/v1/conversation-log-deletions/preview", token=wf_enabled_token, json_body=conv_payload)
    assert mismatch.status_code == HTTPStatus.BAD_REQUEST
    assert mismatch.get_json()["code"] == "log_deletion_unsupported_app_mode"

    unsupported = harness.post("/v1/workflow-log-deletions/preview", token=rag_token, json_body=wf_payload)
    assert unsupported.status_code == HTTPStatus.BAD_REQUEST
    assert unsupported.get_json()["code"] == "log_deletion_unsupported_app_mode"

    # 5. Cloud deployment: downgraded free plan (SANDBOX) blocks runtime calls immediately with 403 paid_plan_required.
    with config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD):
        harness.billing.plan = CloudPlan.SANDBOX
        for resp in (
            harness.post("/v1/workflow-log-deletions/preview", token=wf_enabled_token, json_body=wf_payload),
            harness.post("/v1/workflow-log-deletions", token=wf_enabled_token, json_body=wf_payload),
            harness.get("/v1/workflow-log-deletions", token=wf_enabled_token),
        ):
            assert resp.status_code == HTTPStatus.FORBIDDEN
            assert resp.get_json()["code"] == "paid_plan_required"

        # Cloud paid plan (PROFESSIONAL) succeeds.
        harness.billing.plan = CloudPlan.PROFESSIONAL
        paid_ok = harness.post("/v1/workflow-log-deletions/preview", token=wf_enabled_token, json_body=wf_payload)
        assert paid_ok.status_code == HTTPStatus.OK

        # Cloud billing outage fails closed with 503.
        harness.billing.raise_error = True
        outage = harness.post("/v1/workflow-log-deletions", token=wf_enabled_token, json_body=wf_payload)
        assert outage.status_code == HTTPStatus.SERVICE_UNAVAILABLE
        harness.billing.raise_error = False

    # Rejected safety-gate requests must never persist a task or dispatch a worker.
    assert harness.dispatched == []
    assert harness.task_count() == 0


# spec: app-log-deletion/reject-an-ambiguous-scope
# spec: app-log-deletion/select-historical-workflow-runs
def test_service_api_log_deletion_strict_no_default_filter_validation(
    harness: _ServiceLogDeletionHarness,
) -> None:
    """Verify malformed requests are rejected even with an otherwise valid seed."""
    wf_id, wf_token, _ = harness.create_app_with_tokens(mode=AppMode.WORKFLOW)
    _, chat_token, _ = harness.create_app_with_tokens(mode=AppMode.CHAT)
    marker, _ = harness.seed(wf_id)

    valid_wf: dict[str, object] = {
        "created_at__after": "2026-05-01T00:00:00Z",
        "created_at__before": "2026-05-31T23:59:59Z",
        "status": None,
        "end_user_session_ids": [marker],
        "account_ids": [],
    }
    assert harness.post("/v1/workflow-log-deletions/preview", token=wf_token, json_body=valid_wf).status_code == 200

    # Omitting ANY required key (no implicit server defaults).
    for key in ("created_at__after", "created_at__before", "status", "end_user_session_ids", "account_ids"):
        missing = dict(valid_wf)
        del missing[key]
        resp = harness.post("/v1/workflow-log-deletions/preview", token=wf_token, json_body=missing)
        assert resp.status_code == HTTPStatus.BAD_REQUEST
        assert resp.get_json()["code"] == "invalid_param"

    # Extra / undeclared field (e.g. keyword) rejected.
    with_extra = {**valid_wf, "keyword": "secret"}
    resp_extra = harness.post("/v1/workflow-log-deletions/preview", token=wf_token, json_body=with_extra)
    assert resp_extra.status_code == HTTPStatus.BAD_REQUEST
    assert resp_extra.get_json()["code"] == "invalid_param"

    # Non-terminal workflow statuses (running, paused, scheduled) rejected at admission.
    for bad_status in ("running", "paused", "scheduled"):
        resp_status = harness.post(
            "/v1/workflow-log-deletions/preview",
            token=wf_token,
            json_body={**valid_wf, "status": bad_status},
        )
        assert resp_status.status_code == HTTPStatus.BAD_REQUEST
        assert resp_status.get_json()["code"] == "invalid_param"

    # Naive datetime (missing timezone) and inverted range rejected.
    naive_resp = harness.post(
        "/v1/workflow-log-deletions/preview",
        token=wf_token,
        json_body={**valid_wf, "created_at__after": "2026-05-01T00:00:00"},
    )
    assert naive_resp.status_code == HTTPStatus.BAD_REQUEST
    assert naive_resp.get_json()["code"] == "invalid_param"

    inverted_resp = harness.post(
        "/v1/workflow-log-deletions/preview",
        token=wf_token,
        json_body={
            **valid_wf,
            "created_at__after": "2026-06-01T00:00:00Z",
            "created_at__before": "2026-05-01T00:00:00Z",
        },
    )
    assert inverted_resp.status_code == HTTPStatus.BAD_REQUEST
    assert inverted_resp.get_json()["code"] == "invalid_param"

    # Non-object JSON body and invalid pagination query rejected.
    array_body = harness.post("/v1/workflow-log-deletions/preview", token=wf_token, json_body=["not", "an", "object"])
    assert array_body.status_code == HTTPStatus.BAD_REQUEST
    assert array_body.get_json()["code"] == "invalid_param"

    bad_query = harness.get("/v1/workflow-log-deletions?limit=0", token=wf_token)
    assert bad_query.status_code == HTTPStatus.BAD_REQUEST
    assert bad_query.get_json()["code"] == "invalid_param"

    # Conversation schema rejects omitted annotation_status and empty end_user_session_ids string.
    missing_ann = harness.post(
        "/v1/conversation-log-deletions/preview",
        token=chat_token,
        json_body={
            "start": "2026-05-01T00:00:00Z",
            "end": "2026-05-31T23:59:59Z",
            "end_user_session_ids": [],
            "account_ids": [],
        },
    )
    assert missing_ann.status_code == HTTPStatus.BAD_REQUEST
    assert missing_ann.get_json()["code"] == "invalid_param"

    empty_session = harness.post(
        "/v1/conversation-log-deletions",
        token=chat_token,
        json_body={
            "start": "2026-05-01T00:00:00Z",
            "end": "2026-05-31T23:59:59Z",
            "annotation_status": "all",
            "end_user_session_ids": [""],
            "account_ids": [],
        },
    )
    assert empty_session.status_code == HTTPStatus.BAD_REQUEST
    assert empty_session.get_json()["code"] == "invalid_param"

    # Invalid filter submissions must never persist a task or dispatch a worker.
    assert harness.dispatched == []
    assert harness.task_count() == 0


# spec: app-log-deletion/warn-operators-to-download-files-before-deletion
def test_service_api_openapi_exposes_log_deletion_paths_and_documented_responses() -> None:
    with config_overrides_context(SWAGGER_UI_ENABLED=True):
        app = Flask(__name__)
        app.config["TESTING"] = True
        app.register_blueprint(service_api_bp)
        resp = app.test_client().get("/v1/openapi.json")

    assert resp.status_code == HTTPStatus.OK
    spec = resp.get_json()
    paths = spec["paths"]

    for prefix in ("/conversation-log-deletions", "/workflow-log-deletions", "/agent-log-deletions"):
        preview_responses = paths[f"{prefix}/preview"]["post"]["responses"]
        assert {"200", "400", "403", "503"}.issubset(preview_responses.keys())

        description = paths[prefix]["post"]["description"]
        assert "Download any files you need" in description
        assert "permanent" in description
        assert "uploaded or generated files" in description
        assert "saved annotations" in description
        assert "other completed workflow runs" in description
        create_responses = paths[prefix]["post"]["responses"]
        assert {"202", "400", "403", "409", "503"}.issubset(create_responses.keys())

        list_responses = paths[prefix]["get"]["responses"]
        assert {"200", "400", "403", "503"}.issubset(list_responses.keys())

        detail_responses = paths[f"{prefix}/{{task_id}}"]["get"]["responses"]
        assert {"200", "400", "403", "404", "503"}.issubset(detail_responses.keys())

        cancel_responses = paths[f"{prefix}/{{task_id}}/cancel"]["post"]["responses"]
        assert {"200", "400", "403", "404", "409", "503"}.issubset(cancel_responses.keys())
