from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import create_autospec
from uuid import uuid4

import pytest
from flask.testing import FlaskClient
from sqlalchemy import select

from controllers.console import bp
from dify_app import DifyApp
from enums import CloudPlan, DeploymentEdition
from enums.account import TenantAccountRole
from enums.creator import CreatorUserRole
from extensions.ext_application_services import application_services, build_application_services
from extensions.ext_login import login_manager
from extensions.ext_redis import RedisClientWrapper
from graphon.enums import WorkflowExecutionStatus
from libs.datetime_utils import naive_utc_now
from libs.passport import PassportService
from libs.token import generate_csrf_token
from models import Account, App, AppMode, Conversation, Message
from models.agent import Agent, AgentScope, AgentSource
from models.enums import ConversationFromSource, InvokeFrom, WorkflowRunTriggeredFrom
from models.model import DifySetup
from models.workflow import WorkflowAppLog, WorkflowAppLogCreatedFrom, WorkflowRun, WorkflowType
from repositories.log_deletion import (
    SQLAlchemyLogDeletionTaskRepository,
    conversation_deleter,
    record_log_deletion_batch_progress_in_session,
)
from services.errors.billing import BillingError
from services.feature_service import FeatureService
from services.log_deletion.confirmation import LogDeletionConfirmationService
from services.log_deletion.preview_adapters import RedisLogDeletionPreviews
from tests.helpers.unit.log_deletion import PreviewRedis
from tests.helpers.unit.model_factories import make_account, make_app, make_conversation, make_message, make_tenant
from tests.helpers.unit.rbac_fakes import RBACDomain

_TARGETS = (
    ("apps", str(uuid4()), "app_log_and_annotation"),
    ("agent", str(uuid4()), "agent_log_manage"),
)
_TASK_ID = str(uuid4())
_OPERATIONS = (
    ("POST", "/preview"),
    ("POST", ""),
    ("GET", ""),
    ("GET", "/latest"),
    ("GET", f"/{_TASK_ID}"),
    ("POST", f"/{_TASK_ID}/cancel"),
)


@pytest.fixture(scope="module")
def console() -> DifyApp:
    app = DifyApp(__name__)
    app.testing = True
    login_manager.init_app(app)
    app.register_blueprint(bp)
    return app


@pytest.fixture
def account() -> Account:
    return make_account(
        account_id=str(uuid4()), tenant=make_tenant(tenant_id=str(uuid4())), role=TenantAccountRole.OWNER
    )


@pytest.fixture
def browser(
    console: DifyApp,
    account: Account,
    rbac_domain: RBACDomain,
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> FlaskClient:
    """Admit only the test account in an isolated Console session with RBAC enabled."""
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE,
        LOGIN_DISABLED=False,
        RBAC_ENABLED=True,
        SECRET_KEY="test-only-browser-signing-key-32-bytes",
        CONSOLE_API_URL="http://localhost",
    )
    with rbac_domain.sessions.begin() as session:
        session.add(DifySetup(version="test"))
    monkeypatch.setitem(console.extensions, "application_services", rbac_domain)
    monkeypatch.setitem(
        console.extensions, "account_identity_loader", lambda uid: account if uid == account.id else None
    )
    return _signed_in_client(console, account)


def _signed_in_client(console: DifyApp, account: Account) -> FlaskClient:
    """Issue a separate browser session and matching CSRF token for a known account."""
    client = console.test_client()
    client.set_cookie("access_token", PassportService().issue({"user_id": account.id}))
    csrf = generate_csrf_token(account.id)
    client.set_cookie("csrf_token", csrf)
    client.environ_base["HTTP_X_CSRF_TOKEN"] = csrf
    return client


def _assert_denied(browser: FlaskClient, status: int) -> None:
    """Deny every operation before parsing an empty payload or looking up an unknown task."""
    for route, target_id, _ in _TARGETS:
        for method, suffix in _OPERATIONS:
            path = f"/console/api/{route}/{target_id}/log-deletions{suffix}"
            response = browser.open(path, method=method, json={})
            assert response.status_code == status, (method, path, response.get_json())


# spec: app-log-deletion/preserve-export-access-for-non-owners
def test_non_owners_cannot_manage_deletions_even_with_log_access(
    browser: FlaskClient, account: Account, rbac_domain: RBACDomain, config_overrides: Callable[..., None]
) -> None:
    """All deletion operations reject non-Owners with or without Enterprise log permissions."""
    rbac_domain.transport.response = {"allowed": True}
    for enabled in (True, False):
        config_overrides(RBAC_ENABLED=enabled)
        for role in TenantAccountRole:
            if role != TenantAccountRole.OWNER:
                account.role = role
                _assert_denied(browser, 403)


# spec: app-log-deletion/ee-enforce-the-target-s-log-permission
def test_owner_needs_the_targets_log_permission(
    browser: FlaskClient, account: Account, rbac_domain: RBACDomain
) -> None:
    rbac_domain.transport.response = {"allowed": False}
    _assert_denied(browser, 403)
    assert [request.json for request in rbac_domain.transport.requests] == [
        {
            "tenant_id": account.current_tenant_id,
            "account_id": account.id,
            "resource_type": route.removesuffix("s"),
            "resource_id": target_id,
            "scene": scene,
        }
        for route, target_id, scene in _TARGETS
        for _ in _OPERATIONS
    ]


def test_deletion_requires_a_browser_session(
    browser: FlaskClient, account: Account, config_overrides: Callable[..., None]
) -> None:
    config_overrides(ADMIN_API_KEY_ENABLE=True, ADMIN_API_KEY="test-admin-key")
    assert account.current_tenant_id is not None
    browser.environ_base["HTTP_AUTHORIZATION"] = "Bearer test-admin-key"
    browser.environ_base["HTTP_X_WORKSPACE_ID"] = account.current_tenant_id
    _assert_denied(browser, 401)
    browser.delete_cookie("access_token")
    token = PassportService().issue({"user_id": account.id})
    browser.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    _assert_denied(browser, 401)


_START = "2025-01-01T00:00:00Z"
_END = "2025-02-01T00:00:00Z"
_PERIOD = {"start": _START, "end": _END}
_USERS: dict[str, list[str]] = {"account_ids": [], "end_user_ids": []}
_CHAT = {"log_kind": "conversation", **_PERIOD, **_USERS, "annotation_status": "all"}
_WORKFLOW = {"log_kind": "workflow", "created_at__after": _START, "created_at__before": _END, **_USERS, "status": None}
_AGENT = {"log_kind": "agent", **_PERIOD, **_USERS}
_CREATED_AT = datetime(2025, 1, 8)


@pytest.fixture
def target(
    browser: FlaskClient,
    account: Account,
    rbac_domain: RBACDomain,
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> App:
    """Exercise the real Console application graph and SQLite, keeping task dispatch local."""
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY, RBAC_ENABLED=False)
    redis = create_autospec(RedisClientWrapper, instance=True)
    redis.register_script.return_value.return_value = None
    services = build_application_services(
        database_client=rbac_domain.sessions,
        deployment_edition=DeploymentEdition.COMMUNITY,
        initialization_password="",
        redis=redis,
    )
    confirmation = LogDeletionConfirmationService(
        tasks=services.log_deletion_tasks, previews=RedisLogDeletionPreviews(redis=PreviewRedis())
    )
    monkeypatch.setitem(
        browser.application.extensions,
        "application_services",
        replace(services, log_deletion_confirmation=confirmation),
    )
    assert account.current_tenant_id
    app = make_app(app_id=str(uuid4()), tenant_id=account.current_tenant_id)
    with rbac_domain.sessions.begin() as session:
        session.add(app)
    return app


def _seed_conversation(rbac_domain: RBACDomain, app: App) -> None:
    conversation = make_conversation(
        conversation_id=None,
        app_id=app.id,
        mode=app.mode,
        from_source=ConversationFromSource.API,
        invoke_from=InvokeFrom.WEB_APP,
    )
    conversation.created_at = conversation.updated_at = _CREATED_AT
    with rbac_domain.sessions.begin() as session:
        session.add(conversation)
        session.flush()
        for _ in range(2):
            session.add(
                make_message(
                    message_id=None,
                    app_id=app.id,
                    conversation_id=conversation.id,
                    query="Question",
                    answer="Answer",
                    message={},
                    invoke_from=InvokeFrom.WEB_APP,
                    from_source=ConversationFromSource.API,
                    message_unit_price=Decimal(0),
                    answer_unit_price=Decimal(0),
                    total_price=Decimal(0),
                    currency="USD",
                    created_at=_CREATED_AT,
                    updated_at=_CREATED_AT,
                )
            )


@pytest.fixture
def chat_path(target: App, rbac_domain: RBACDomain) -> str:
    _seed_conversation(rbac_domain, target)
    return f"/console/api/apps/{target.id}/log-deletions"


def _preview(browser: FlaskClient, path: str, filters: Mapping[str, object]) -> dict[str, str]:
    response = browser.post(f"{path}/preview", json={"filters": filters})
    assert response.status_code == 200, response.get_json()
    data = response.get_json()
    assert data["log_count"] == 1
    assert data["row_count"] == (1 if filters["log_kind"] == "workflow" else 2)
    assert data["preview_id"]
    return {"preview_id": data["preview_id"], "confirmation_name": data["target_name"]}


def _assert_task_reads(browser: FlaskClient, path: str, task: dict[str, object]) -> None:
    """An Owner reading a single submitted task must receive fresh progress on every GET route."""
    latest = browser.get(f"{path}/latest")
    history = browser.get(path)
    detail = browser.get(f"{path}/{task['task_id']}")
    for response in (latest, history, detail):
        assert response.status_code == 200, response.get_json()
        assert response.headers["Cache-Control"] == "no-store"
    assert latest.get_json() == {"task": task}
    assert history.get_json()["items"] == [task]
    assert detail.get_json() == task


def _execute_and_verify_deletion(
    browser: FlaskClient, target: App, path: str, task_id: str, filters: Mapping[str, object]
) -> None:
    """Run a submitted task against the seeded log and verify the committed counts and remaining selection."""
    with browser.application.app_context():
        application_services().log_deletion_tasks.execute_task(
            tenant_id=target.tenant_id, app_id=target.id, task_id=task_id
        )
    finished = browser.get(f"{path}/{task_id}").get_json()
    assert finished["status"] == "completed"
    assert finished["deleted_log_count"] == 1
    assert finished["deleted_row_count"] == (1 if filters["log_kind"] == "workflow" else 2)
    assert finished["skipped_count"] == 0
    assert finished["filters"] == filters
    assert browser.post(f"{path}/preview", json={"filters": filters}).get_json()["log_count"] == 0


# spec: app-log-deletion/confirm-a-specific-application-and-selection
def test_confirm_exact_scope_only_once(
    browser: FlaskClient, chat_path: str, target: App, account: Account, rbac_domain: RBACDomain
) -> None:
    empty = browser.get(f"{chat_path}/latest")
    assert empty.headers["Cache-Control"] == "no-store"
    assert empty.get_json() == {"task": None}
    confirmation = _preview(browser, chat_path, {**_CHAT, "start": "2025-01-01T08:00:00+08:00"})
    assert confirmation["confirmation_name"] == target.name
    assert browser.post(chat_path, json={**confirmation, "filters": _CHAT}).status_code == 422
    assert browser.post(chat_path, json={**confirmation, "confirmation_name": target.name + " "}).status_code == 400
    created = browser.post(chat_path, json=confirmation)
    assert created.status_code == 202, created.get_json()
    task = created.get_json()
    assert task["filters"] == _CHAT
    assert task["estimated_count"] == 1
    assert task["requested_by"] == account.id
    assert task["cutoff_at"] == _END
    assert task["status"] == "pending"
    assert browser.post(chat_path, json=confirmation).status_code == 409
    other = make_app(app_id=str(uuid4()), tenant_id=target.tenant_id)
    with rbac_domain.sessions.begin() as session:
        session.add(other)
    other_path = f"/console/api/apps/{other.id}/log-deletions"
    assert browser.get(other_path).get_json()["total"] == 0
    assert browser.get(f"{other_path}/{task['task_id']}").status_code == 404
    assert browser.post(f"{other_path}/{task['task_id']}/cancel").status_code == 404
    _assert_task_reads(browser, chat_path, task)


# spec: app-log-deletion/review-the-applicable-filters
@pytest.mark.parametrize("mode", [AppMode.CHAT, AppMode.COMPLETION, AppMode.AGENT_CHAT, AppMode.ADVANCED_CHAT])
def test_console_selection_reaches_the_conversation_worker(
    browser: FlaskClient, target: App, rbac_domain: RBACDomain, mode: AppMode
) -> None:
    """Verify that the worker deletes the conversation selected through each conversation app's Console route."""
    with rbac_domain.sessions.begin() as session:
        target.mode = mode
        session.add(target)
    _seed_conversation(rbac_domain, target)
    path = f"/console/api/apps/{target.id}/log-deletions"
    filters = {**_CHAT, "annotation_status": "not_annotated"}
    confirmation = _preview(browser, path, filters)
    task_id = browser.post(path, json=confirmation).get_json()["task_id"]
    _execute_and_verify_deletion(browser, target, path, task_id, filters)


# spec: app-log-deletion/plan-expires-between-preview-and-submission
# spec: app-log-deletion/manage-existing-work-after-a-downgrade
def test_cloud_plan_rechecked_only_for_new_work(
    browser: FlaskClient, chat_path: str, config_overrides: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    plan = CloudPlan.PROFESSIONAL
    monkeypatch.setattr(FeatureService, "get_workspace_plan", lambda tenant_id: plan)
    confirmation = _preview(browser, chat_path, _CHAT)
    plan = CloudPlan.SANDBOX
    assert browser.post(chat_path, json=confirmation).status_code == 403
    assert browser.post(f"{chat_path}/preview", json={"filters": _CHAT}).status_code == 403
    assert browser.get(chat_path).get_json()["total"] == 0

    plan = CloudPlan.TEAM
    task = browser.post(chat_path, json=_preview(browser, chat_path, _CHAT)).get_json()
    plan = CloudPlan.SANDBOX
    assert browser.get(f"{chat_path}/latest").get_json()["task"] == task
    task_path = f"{chat_path}/{task['task_id']}"
    assert browser.get(task_path).get_json() == task
    stopped = browser.post(f"{task_path}/cancel")
    assert stopped.get_json()["status"] == "canceled"
    assert browser.post(f"{task_path}/cancel").status_code == 409
    assert browser.get(chat_path).get_json()["items"] == [stopped.get_json()]


def test_billing_outage_blocks_new_work_but_not_history(
    browser: FlaskClient, chat_path: str, config_overrides: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    def unavailable(_tenant_id: str) -> CloudPlan:
        raise BillingError

    confirmation = _preview(browser, chat_path, _CHAT)
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    monkeypatch.setattr(FeatureService, "get_workspace_plan", unavailable)
    for response in (
        browser.post(f"{chat_path}/preview", json={"filters": _CHAT}),
        browser.post(chat_path, json=confirmation),
    ):
        assert response.status_code == 503
        assert response.get_json() == {
            "code": "service_unavailable",
            "message": "Billing entitlement is temporarily unavailable.",
            "status": 503,
        }
    assert browser.get(chat_path).get_json()["total"] == 0


def test_owner_change_and_cross_workspace_isolation(
    browser: FlaskClient, account: Account, chat_path: str, rbac_domain: RBACDomain
) -> None:
    confirmation = _preview(browser, chat_path, _CHAT)
    account.role = TenantAccountRole.ADMIN
    assert browser.post(chat_path, json=confirmation).status_code == 403
    assert browser.get(chat_path).status_code == 403
    account.role = TenantAccountRole.OWNER
    foreign = make_app(app_id=str(uuid4()), tenant_id=str(uuid4()))
    with rbac_domain.sessions.begin() as session:
        session.add(foreign)
    path = f"/console/api/apps/{foreign.id}/log-deletions"
    assert browser.post(path, json=confirmation).status_code == 404
    assert browser.get(f"{path}/latest").status_code == 404
    assert browser.get(chat_path).get_json()["total"] == 0


# spec: app-log-deletion/a-timeout-is-distinguishable-from-an-empty-period
# spec: app-log-deletion/require-a-new-preview-after-a-timeout
def test_timeout_clears_a_previous_confirmation_and_allows_retry(
    browser: FlaskClient, chat_path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    previous = _preview(browser, chat_path, _CHAT)
    with monkeypatch.context() as patch:
        patch.setattr(conversation_deleter, "execute_log_export_count", lambda *args: None)
        result = browser.post(f"{chat_path}/preview", json={"filters": _CHAT}).get_json()
    assert result["log_count"] is result["row_count"] is result["preview_id"] is None
    assert browser.post(chat_path, json=previous).get_json()["code"] == "log_deletion_preview_required"
    assert browser.get(f"{chat_path}/latest").get_json()["task"] is None
    assert browser.post(chat_path, json=_preview(browser, chat_path, _CHAT)).status_code == 202


# spec: app-log-deletion/reopen-an-application-with-active-work
# spec: app-log-deletion/a-second-submission-conflicts-with-active-work
def test_new_owner_can_manage_an_active_task_but_cannot_reuse_a_preview(
    browser: FlaskClient, chat_path: str, account: Account, console: DifyApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After ownership transfers, the app retains its task but each preview stays bound to its caller."""
    original = browser.post(chat_path, json=_preview(browser, chat_path, _CHAT)).get_json()
    task_path = f"{chat_path}/{original['task_id']}"
    different_period = {**_CHAT, "start": "2024-01-01T00:00:00Z"}
    previous_preview = _preview(browser, chat_path, different_period)

    account.role = TenantAccountRole.ADMIN
    successor = make_account(account_id=str(uuid4()), tenant=account.current_tenant, role=TenantAccountRole.OWNER)
    accounts = {account.id: account, successor.id: successor}
    monkeypatch.setitem(console.extensions, "account_identity_loader", accounts.get)
    new_browser = _signed_in_client(console, successor)
    assert browser.get(task_path).status_code == 403
    assert browser.post(f"{task_path}/cancel").status_code == 403
    rejected = new_browser.post(chat_path, json=previous_preview)
    assert rejected.status_code == 409
    assert rejected.get_json()["code"] == "log_deletion_preview_required"

    conflict = new_browser.post(chat_path, json=_preview(new_browser, chat_path, different_period))
    assert conflict.status_code == 409
    assert conflict.get_json()["code"] == "log_deletion_task_in_progress"
    assert new_browser.get(f"{chat_path}/latest").get_json()["task"] == original
    stopped = new_browser.post(f"{task_path}/cancel").get_json()
    assert stopped["status"] == "canceled"
    assert stopped["requested_by"] == account.id


# spec: app-log-deletion/stop-a-running-deletion
# spec: app-log-deletion/log-deletion-fails-partway-through
# spec: app-log-deletion/inspect-a-partial-failure
@pytest.mark.parametrize("stop", [True, False])
def test_committed_progress_survives_stop_or_failure(
    browser: FlaskClient, chat_path: str, target: App, rbac_domain: RBACDomain, stop: bool
) -> None:
    confirmation = _preview(browser, chat_path, _CHAT)
    task_id = browser.post(chat_path, json=confirmation).get_json()["task_id"]
    repo = SQLAlchemyLogDeletionTaskRepository(session_factory=rbac_domain.sessions)
    claim = str(uuid4())
    now = naive_utc_now()
    lease = timedelta(seconds=120)
    assert repo.claim_next_for_task(
        tenant_id=target.tenant_id,
        app_id=target.id,
        task_id=task_id,
        claim_token=claim,
        now=now,
        lease_duration=lease,
        max_attempts=3,
    )
    with rbac_domain.sessions.begin() as session:
        record_log_deletion_batch_progress_in_session(
            session,
            task_id=task_id,
            claim_token=claim,
            deleted_logs=10,
            deleted_rows=20,
            skipped=1,
            now=now,
            lease_duration=lease,
        )
    if stop:
        stopping = browser.post(f"{chat_path}/{task_id}/cancel").get_json()
        assert stopping["status"] == "processing"
        assert stopping["cancel_requested"]
        repo.prepare_next_batch(task_id=task_id, claim_token=claim, now=now)
    else:
        repo.fail(
            task_id=task_id, claim_token=claim, now=now, error_code="test_failure", error_message="Stopped early."
        )
    finished = browser.get(f"{chat_path}/{task_id}").get_json()
    assert finished["status"] == ("canceled" if stop else "failed")
    assert finished["deleted_log_count"] == 10
    assert finished["deleted_row_count"] == 20
    assert finished["skipped_count"] == 1
    assert finished["error_message"] == (None if stop else "Stopped early.")
    assert browser.post(chat_path, json=confirmation).status_code == 409
    assert browser.post(chat_path, json=_preview(browser, chat_path, _CHAT)).status_code == 202
    history = browser.get(f"{chat_path}?limit=1").get_json()
    assert history["total"] == 2
    assert history["has_more"]
    assert browser.get(f"{chat_path}?limit=1&page=2").get_json()["items"] == [finished]


# spec: app-log-deletion/reject-an-ambiguous-scope
# spec: app-log-deletion/select-a-bounded-deletion-period
# spec: app-log-deletion/resolve-unsupported-filters-before-preview
def test_missing_or_unsupported_filters_do_not_widen_a_preview(browser: FlaskClient, chat_path: str) -> None:
    for filters in (
        {**_CHAT, "keyword": "no silent widening"},
        {**_CHAT, "account_ids": ["bad-id"]},
        {**_CHAT, "end_user_ids": [str(uuid4()) for _ in range(101)]},
        {**_CHAT, "end": "2025-01-10T00:00:00"},
        {**_CHAT, "start": "2025"},
        {**_CHAT, "start": 0},
        {key: value for key, value in _CHAT.items() if key != "start"},
        {key: value for key, value in _CHAT.items() if key != "end_user_ids"},
        _AGENT,
    ):
        assert browser.post(f"{chat_path}/preview", json={"filters": filters}).status_code == 422
    for filters in ({**_CHAT, "start": "2025-03-01T00:00:00Z"}, _WORKFLOW):
        assert browser.post(f"{chat_path}/preview", json={"filters": filters}).status_code == 400
    assert browser.get(chat_path).get_json()["total"] == 0


# spec: app-log-deletion/preview-the-number-of-workflow-runs
# spec: app-log-deletion/select-historical-workflow-runs
def test_workflow_accepts_only_terminal_filters_and_requires_a_nonempty_preview(
    browser: FlaskClient, target: App, rbac_domain: RBACDomain, account: Account
) -> None:
    """Only a matching terminal run can be confirmed and deleted along with its app log."""
    path = f"/console/api/apps/{target.id}/log-deletions"
    with rbac_domain.sessions.begin() as session:
        target.mode = AppMode.WORKFLOW
        session.add(target)
        run = WorkflowRun(
            tenant_id=target.tenant_id,
            app_id=target.id,
            workflow_id=str(uuid4()),
            type=WorkflowType.WORKFLOW,
            triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
            version="v1",
            status=WorkflowExecutionStatus.SUCCEEDED,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=account.id,
        )
        run.created_at = _CREATED_AT
        session.add(run)
        session.flush()
        entry = WorkflowAppLog(
            tenant_id=target.tenant_id,
            app_id=target.id,
            workflow_id=run.workflow_id,
            workflow_run_id=run.id,
            created_from=WorkflowAppLogCreatedFrom.WEB_APP,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=account.id,
        )
        entry.created_at = _CREATED_AT
        session.add(entry)
    for status in ("running", "paused"):
        invalid = browser.post(f"{path}/preview", json={"filters": {**_WORKFLOW, "status": status}})
        assert invalid.status_code == 422
    previous = _preview(browser, path, _WORKFLOW)
    empty = browser.post(f"{path}/preview", json={"filters": {**_WORKFLOW, "status": "failed"}}).get_json()
    assert empty["log_count"] == empty["row_count"] == 0
    assert empty["preview_id"] is None
    assert browser.post(path, json=previous).status_code == 409
    selection = {**_WORKFLOW, "status": "succeeded", "account_ids": [account.id]}
    created = browser.post(path, json=_preview(browser, path, selection))
    assert created.status_code == 202
    assert created.get_json()["filters"] == selection
    _execute_and_verify_deletion(browser, target, path, created.get_json()["task_id"], selection)
    with rbac_domain.sessions() as session:
        assert session.get(WorkflowRun, run.id) is None
        assert session.get(WorkflowAppLog, entry.id) is None


# spec: app-log-deletion/review-the-applicable-filters
# spec: app-log-deletion/keep-new-agent-cleanup-separate-from-host-workflows
def test_agent_uses_its_own_route_and_existing_runtime(
    browser: FlaskClient, target: App, rbac_domain: RBACDomain
) -> None:
    """Cancel an Agent task, then delete its conversation through a fresh preview of the same runtime."""
    with rbac_domain.sessions.begin() as session:
        target.mode = AppMode.AGENT
        session.add(target)
        agent = Agent(
            tenant_id=target.tenant_id,
            name=target.name,
            scope=AgentScope.ROSTER,
            source=AgentSource.AGENT_APP,
            app_id=target.id,
        )
        session.add(agent)
    _seed_conversation(rbac_domain, target)
    app_path = f"/console/api/apps/{target.id}/log-deletions"
    assert browser.get(f"{app_path}/latest").status_code == 404
    path = f"/console/api/agent/{agent.id}/log-deletions"
    for extra in ({"sources": ["webapp"]}, {"annotation_status": "all"}):
        assert browser.post(f"{path}/preview", json={"filters": {**_AGENT, **extra}}).status_code == 422
    confirmation = _preview(browser, path, _AGENT)
    assert confirmation["confirmation_name"] == target.name
    created = browser.post(path, json=confirmation)
    assert created.status_code == 202
    task = created.get_json()
    assert task["filters"] == _AGENT
    _assert_task_reads(browser, path, task)
    task_path = f"{path}/{task['task_id']}"
    assert browser.post(f"{app_path}/{task['task_id']}/cancel").status_code == 404
    assert browser.post(f"{task_path}/cancel").get_json()["status"] == "canceled"

    resubmitted = browser.post(path, json=_preview(browser, path, _AGENT))
    assert resubmitted.status_code == 202
    _execute_and_verify_deletion(browser, target, path, resubmitted.get_json()["task_id"], _AGENT)
    with rbac_domain.sessions() as session:
        assert session.scalar(select(Conversation.id).where(Conversation.app_id == target.id)) is None
        assert session.scalar(select(Message.id).where(Message.app_id == target.id)) is None
