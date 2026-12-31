from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import ANY, Mock

import pytest
from flask import Flask, Response, has_request_context
from pytest_mock import MockerFixture
from sqlalchemy.orm import Session, sessionmaker

from controllers.common.errors import NotFoundError
from controllers.common.human_input import HumanInputFormSubmitPayload
from controllers.common.rbac import locators as rbac_locators
from controllers.console.human_input_form import (
    ConsoleHumanInputFormApi,
    ConsoleWorkflowEventsApi,
    WorkflowRepositoryFactory,
    _jsonify_form_definition,
)
from core.app.entities.task_entities import WorkflowFinishStreamResponse
from core.rbac import RBACPermission, RBACResourceScope
from core.repositories.human_input_repository import HumanInputFormRecord
from core.workflow.human_input_adapter import DeliveryMethodType
from core.workflow.human_input_policy import HumanInputSurface
from core.workflow.nodes.human_input.entities import (
    FormDefinition,
    SelectInputConfig,
    StringListSource,
    UserActionConfig,
)
from core.workflow.nodes.human_input.enums import HumanInputFormKind, HumanInputFormStatus, ValueSourceType
from enums import DeploymentEdition
from enums.creator import CreatorUserRole
from extensions.ext_login import DifyLoginManager, unauthorized_handler
from graphon.enums import WorkflowExecutionStatus, WorkflowType
from libs.external_api import ExternalApi
from models import Account
from models.account import TenantAccountRole
from models.enums import WorkflowRunTriggeredFrom
from models.human_input import HumanInputDelivery, HumanInputForm, HumanInputFormRecipient, RecipientType
from models.model import App, AppMode
from models.workflow import WorkflowRun
from models.workflow import WorkflowType as ModelWorkflowType
from services.enterprise.rbac_service import RBACService
from services.entities.app_entities import AppAgentBinding
from services.human_input_service import Form
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_account, make_app
from tests.helpers.unit.rbac_fakes import RBACDomain


def _account(*, account_id: str = "user-1", role: TenantAccountRole | None = None) -> Account:
    return make_account(account_id=account_id, name="Console User", email=f"{account_id}@example.com", role=role)


def _app() -> App:
    return make_app(
        tenant_id="t1",
        name="Human Input App",
        mode=AppMode.WORKFLOW,
        icon_type=None,
        max_active_requests=0,
    )


def _workflow_run(
    *,
    created_by_role: CreatorUserRole = CreatorUserRole.ACCOUNT,
    created_by: str = "user-1",
    finished_at: datetime | None = None,
) -> WorkflowRun:
    workflow_run = WorkflowRun(
        id="run-1",
        tenant_id="t1",
        app_id="app-1",
        workflow_id="workflow-1",
        type=ModelWorkflowType(WorkflowType.WORKFLOW),
        triggered_from=WorkflowRunTriggeredFrom.DEBUGGING,
        version="draft",
        graph="{}",
        inputs="{}",
        status=WorkflowExecutionStatus.SUCCEEDED if finished_at else WorkflowExecutionStatus.RUNNING,
        created_by_role=created_by_role,
        created_by=created_by,
        finished_at=finished_at,
    )
    workflow_run.created_at = datetime(2024, 1, 1, tzinfo=UTC)
    return workflow_run


def _form(
    *,
    definition: FormDefinition,
    tenant_id: str = "tenant-1",
    recipient_type: RecipientType | None = None,
) -> Form:
    """Build a real ``Form`` around a record so no test double is needed."""
    expiration = definition.expiration_time
    record = HumanInputFormRecord(
        form_id="form-1",
        workflow_run_id=None,
        node_id="node-1",
        tenant_id=tenant_id,
        app_id="app-1",
        form_kind=HumanInputFormKind.RUNTIME,
        definition=definition,
        rendered_content=definition.rendered_content,
        created_at=expiration,
        expiration_time=expiration,
        status=HumanInputFormStatus.WAITING,
        selected_action_id=None,
        submitted_data=None,
        submitted_at=None,
        submission_user_id=None,
        submission_end_user_id=None,
        completed_by_recipient_id=None,
        recipient_id=None,
        recipient_type=recipient_type,
        access_token=None,
    )
    return Form(record)


def test_jsonify_form_definition() -> None:
    expiration = datetime(2024, 1, 1, tzinfo=UTC)
    definition = FormDefinition(
        form_content="# Title",
        rendered_content="# Title",
        expiration_time=expiration,
    )
    form = _form(definition=definition)

    response = _jsonify_form_definition(form)

    assert isinstance(response, Response)
    payload = json.loads(response.get_data(as_text=True))
    assert payload["expiration_time"] == int(expiration.timestamp())


def test_get_form_definition_success(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    expiration = datetime(2024, 1, 1, tzinfo=UTC)
    definition = FormDefinition(
        form_content="# Pick one",
        rendered_content="# Rendered prompt",
        expiration_time=expiration,
    )
    form = _form(definition=definition, tenant_id="tenant-1")
    resolved_input = SelectInputConfig(
        output_variable_name="choice",
        option_source=StringListSource(type=ValueSourceType.CONSTANT, value=["a"]),
    )

    class _ServiceStub:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        def get_form_definition_by_token_for_console(self, _token: str) -> Mock:
            return form

        def resolve_form_inputs(self, resolved_form: Mock) -> list[SelectInputConfig]:
            assert resolved_form is form
            return [resolved_input]

    monkeypatch.setattr("controllers.console.human_input_form.HumanInputService", _ServiceStub)

    api = ConsoleHumanInputFormApi()
    handler = unwrap(api.get)

    with app.test_request_context("/console/api/form/human_input/token", method="GET"):
        response = handler(api, "tenant-1", _account(), form_token="token")

    payload = json.loads(response.get_data(as_text=True))
    assert payload["form_content"] == definition.form_content
    assert payload["rendered_content"] == definition.rendered_content
    assert payload["inputs"] == [resolved_input.model_dump(mode="json")]


def test_get_form_definition_not_found(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    class _ServiceStub:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        def get_form_definition_by_token_for_console(self, _token: str) -> Mock:
            return None

    monkeypatch.setattr("controllers.console.human_input_form.HumanInputService", _ServiceStub)

    api = ConsoleHumanInputFormApi()
    handler = unwrap(api.get)

    with app.test_request_context("/console/api/form/human_input/token", method="GET"):
        with pytest.raises(NotFoundError):
            handler(api, "tenant-1", _account(), form_token="token")


def test_post_form_invalid_recipient_type(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    form = SimpleNamespace(tenant_id="tenant-1", recipient_type=RecipientType.EMAIL_MEMBER)

    class _ServiceStub:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        def get_form_by_token(self, _token: str) -> Mock:
            return form

    monkeypatch.setattr("controllers.console.human_input_form.HumanInputService", _ServiceStub)

    api = ConsoleHumanInputFormApi()
    handler = unwrap(api.post)

    with app.test_request_context(
        "/console/api/form/human_input/token",
        method="POST",
        json={"inputs": {"content": "ok"}, "action": "approve"},
    ):
        with pytest.raises(NotFoundError):
            handler(
                api,
                HumanInputFormSubmitPayload.model_validate({"inputs": {"content": "ok"}, "action": "approve"}),
                "tenant-1",
                _account(),
                form_token="token",
            )


def test_post_form_rejects_webapp_recipient_type(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    form = SimpleNamespace(tenant_id="tenant-1", recipient_type=RecipientType.STANDALONE_WEB_APP)

    class _ServiceStub:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        def get_form_by_token(self, _token: str) -> Mock:
            return form

    monkeypatch.setattr("controllers.console.human_input_form.HumanInputService", _ServiceStub)

    api = ConsoleHumanInputFormApi()
    handler = unwrap(api.post)

    with app.test_request_context(
        "/console/api/form/human_input/token",
        method="POST",
        json={"inputs": {"content": "ok"}, "action": "approve"},
    ):
        with pytest.raises(NotFoundError):
            handler(
                api,
                HumanInputFormSubmitPayload.model_validate({"inputs": {"content": "ok"}, "action": "approve"}),
                "tenant-1",
                _account(),
                form_token="token",
            )


def test_post_form_decorated_success_validates_request_body(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    submit_mock = Mock()
    form = SimpleNamespace(tenant_id="tenant-1", recipient_type=RecipientType.CONSOLE)
    current_user = _account()

    class _ServiceStub:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        def get_form_by_token(self, _token: str) -> Mock:
            return form

        def submit_form_by_token(self, **kwargs: object) -> None:
            submit_mock(**kwargs)

    monkeypatch.setattr("controllers.console.human_input_form.HumanInputService", _ServiceStub)
    monkeypatch.setattr(
        "controllers.console.wraps.current_account_with_tenant",
        lambda: (current_user, "tenant-1"),
    )
    apply_config_overrides(monkeypatch, LOGIN_DISABLED=True)

    with app.test_request_context(
        "/console/api/form/human_input/token",
        method="POST",
        json={"inputs": {"content": "ok"}, "action": "approve"},
    ):
        response = ConsoleHumanInputFormApi().post(form_token="token")

    assert response.get_json() == {}
    submit_mock.assert_called_once_with(
        recipient_type=RecipientType.CONSOLE,
        form_token="token",
        selected_action_id="approve",
        form_data={"content": "ok"},
        submission_user_id="user-1",
    )


def test_workflow_events_not_found(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    class _RepoStub:
        def get_workflow_run_by_id_and_tenant_id(self, **_kwargs: object) -> WorkflowRun | None:
            return None

    monkeypatch.setattr(
        WorkflowRepositoryFactory,
        "create_api_workflow_run_repository",
        lambda *_args, **_kwargs: _RepoStub(),
    )

    api = ConsoleWorkflowEventsApi()
    handler = unwrap(api.get)

    with app.test_request_context("/console/api/workflow/run/events", method="GET"):
        with pytest.raises(NotFoundError):
            handler(api, "t1", _account(account_id="u1"), workflow_run_id="run-1")


def test_workflow_events_requires_account(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    workflow_run = _workflow_run(created_by_role=CreatorUserRole.END_USER)

    class _RepoStub:
        def get_workflow_run_by_id_and_tenant_id(self, **_kwargs: object) -> WorkflowRun:
            return workflow_run

    monkeypatch.setattr(
        WorkflowRepositoryFactory,
        "create_api_workflow_run_repository",
        lambda *_args, **_kwargs: _RepoStub(),
    )

    api = ConsoleWorkflowEventsApi()
    handler = unwrap(api.get)

    with app.test_request_context("/console/api/workflow/run/events", method="GET"):
        with pytest.raises(NotFoundError):
            handler(api, "t1", _account(account_id="u1"), workflow_run_id="run-1")


def test_workflow_events_requires_creator(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    workflow_run = _workflow_run(created_by="user-2")

    class _RepoStub:
        def get_workflow_run_by_id_and_tenant_id(self, **_kwargs: object) -> WorkflowRun:
            return workflow_run

    monkeypatch.setattr(
        WorkflowRepositoryFactory,
        "create_api_workflow_run_repository",
        lambda *_args, **_kwargs: _RepoStub(),
    )

    api = ConsoleWorkflowEventsApi()
    handler = unwrap(api.get)

    with app.test_request_context("/console/api/workflow/run/events", method="GET"):
        with pytest.raises(NotFoundError):
            handler(api, "t1", _account(account_id="u1"), workflow_run_id="run-1")


@pytest.mark.parametrize(
    ("rbac_enabled", "has_permission", "is_maintainer", "agent_backed", "include_node_details"),
    [
        (True, False, False, False, False),
        (True, True, False, False, True),
        (True, False, True, False, True),
        (True, True, False, True, False),
        (False, False, False, False, True),
    ],
    ids=["run-only", "app-manager", "maintainer", "agent-app", "rbac-disabled"],
)
def test_workflow_events_snapshot_can_continue_across_pauses(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    rbac_domain: RBACDomain,
    rbac_enabled: bool,
    has_permission: bool,
    is_maintainer: bool,
    agent_backed: bool,
    include_node_details: bool,
    mocker: MockerFixture,
) -> None:
    workflow_run = _workflow_run()
    app_model = _app()
    apply_config_overrides(monkeypatch, RBAC_ENABLED=rbac_enabled)
    check_access = mocker.patch.object(RBACService.CheckAccess, "check", return_value=has_permission)
    monkeypatch.setattr(rbac_locators, "application_services", lambda: rbac_domain)
    monkeypatch.setattr(
        rbac_domain.rbac.queries,
        "get_app_agent_binding",
        lambda *_args, **_kwargs: AppAgentBinding(id="agent-1", workflow_only=False) if agent_backed else None,
    )
    monkeypatch.setattr(
        rbac_domain.rbac.queries, "get_app_maintainer", lambda *_args, **_kwargs: "user-1" if is_maintainer else None
    )

    class _RepoStub:
        def get_workflow_run_by_id_and_tenant_id(self, **_kwargs: object) -> WorkflowRun:
            return workflow_run

    snapshot_calls: list[dict[str, object]] = []

    def snapshot_events() -> Iterator[dict[str, str]]:
        assert has_request_context()
        yield {"event": "snapshot"}

    def snapshot_builder(**kwargs: object) -> Iterator[dict[str, str]]:
        snapshot_calls.append(kwargs)
        return snapshot_events()

    monkeypatch.setattr(
        WorkflowRepositoryFactory,
        "create_api_workflow_run_repository",
        lambda *_args, **_kwargs: _RepoStub(),
    )
    monkeypatch.setattr(
        "controllers.console.human_input_form._retrieve_app_for_workflow_run",
        lambda *_args, **_kwargs: app_model,
    )
    monkeypatch.setattr(
        "controllers.console.human_input_form.build_workflow_event_stream",
        snapshot_builder,
    )

    api = ConsoleWorkflowEventsApi()
    handler = unwrap(api.get)

    with app.test_request_context(
        "/console/api/workflow/run-1/events?include_state_snapshot=true&continue_on_pause=true",
        method="GET",
    ):
        response = handler(api, "t1", _account(), workflow_run_id="run-1")

    assert response.get_data(as_text=True) == 'data: {"event":"snapshot"}\n\n'
    assert snapshot_calls == [
        {
            "app_mode": AppMode.WORKFLOW,
            "workflow_run": workflow_run,
            "tenant_id": "t1",
            "app_id": "app-1",
            "session_maker": ANY,
            "human_input_surface": HumanInputSurface.CONSOLE,
            "include_node_details": include_node_details,
            "close_on_pause": False,
        }
    ]
    if rbac_enabled and not is_maintainer and not agent_backed:
        check_access.assert_called_once_with(
            "t1",
            "user-1",
            scene=RBACPermission.APP_CREATE_AND_MANAGEMENT,
            resource_type=RBACResourceScope.APP,
            resource_id="app-1",
        )
    else:
        check_access.assert_not_called()


def _persist_console_form(
    sqlite_session_factory: sessionmaker[Session],
    *,
    form_id: str,
    tenant_id: str,
    access_token: str,
    definition: FormDefinition,
    recipient_type: RecipientType = RecipientType.CONSOLE,
) -> None:
    form = HumanInputForm(
        id=form_id,
        tenant_id=tenant_id,
        app_id="app-1",
        workflow_run_id=None,
        conversation_id=None,
        node_id="node-1",
        form_kind=HumanInputFormKind.DELIVERY_TEST,
        form_definition=definition.model_dump_json(),
        rendered_content=definition.rendered_content,
        created_at=datetime(2024, 1, 1, tzinfo=UTC),
        expiration_time=definition.expiration_time,
        status=HumanInputFormStatus.WAITING,
    )
    delivery = HumanInputDelivery(
        id=f"delivery-{form_id}",
        form_id=form_id,
        delivery_method_type=DeliveryMethodType.WEBAPP,
        channel_payload="{}",
    )
    recipient = HumanInputFormRecipient(
        id=f"recipient-{form_id}",
        form_id=form_id,
        delivery_id=delivery.id,
        recipient_type=recipient_type,
        recipient_payload=json.dumps({"TYPE": recipient_type}),
        access_token=access_token,
    )
    with sqlite_session_factory.begin() as session:
        session.add_all([form, delivery, recipient])


def test_get_form_definition_reads_real_form_via_session_factory(
    app: Flask,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    expiration = datetime(2099, 1, 1, tzinfo=UTC)
    definition = FormDefinition(
        form_content="# Approve release",
        rendered_content="# Approve release",
        user_actions=[UserActionConfig(id="approve", title="Approve")],
        expiration_time=expiration,
    )
    _persist_console_form(
        sqlite_session_factory,
        form_id="form-get-1",
        tenant_id="tenant-1",
        access_token="console-get-token",
        definition=definition,
    )

    api = ConsoleHumanInputFormApi()
    handler = unwrap(api.get)

    with app.test_request_context("/console/api/form/human_input/console-get-token", method="GET"):
        response = handler(api, "tenant-1", _account(), form_token="console-get-token")

    parsed = FormDefinition.model_validate_json(response.get_data(as_text=True))
    assert parsed.form_content == "# Approve release"
    assert parsed.rendered_content == "# Approve release"
    assert [action.id for action in parsed.user_actions] == ["approve"]

    with app.test_request_context("/console/api/form/human_input/console-get-token", method="GET"):
        with pytest.raises(NotFoundError):
            handler(api, "tenant-other", _account(), form_token="console-get-token")


def test_post_form_submits_real_form_via_session_factory(
    app: Flask,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    expiration = datetime(2099, 1, 1, tzinfo=UTC)
    definition = FormDefinition(
        form_content="# Confirm",
        rendered_content="# Confirm",
        user_actions=[UserActionConfig(id="approve", title="Approve")],
        expiration_time=expiration,
    )
    _persist_console_form(
        sqlite_session_factory,
        form_id="form-post-1",
        tenant_id="tenant-1",
        access_token="console-post-token",
        definition=definition,
    )

    api = ConsoleHumanInputFormApi()
    handler = unwrap(api.post)
    account = _account(account_id="reviewer-1")

    with app.test_request_context(
        "/console/api/form/human_input/console-post-token",
        method="POST",
        json={"inputs": {}, "action": "approve"},
    ):
        response = handler(
            api,
            HumanInputFormSubmitPayload(inputs={}, action="approve"),
            "tenant-1",
            account,
            form_token="console-post-token",
        )

    assert response.get_json() == {}
    with sqlite_session_factory() as session:
        persisted = session.get(HumanInputForm, "form-post-1")
        assert persisted is not None
        assert persisted.status == HumanInputFormStatus.SUBMITTED
        assert persisted.selected_action_id == "approve"
        assert persisted.submission_user_id == account.id


def _persist_backstage_form(sqlite_session_factory: sessionmaker[Session]) -> None:
    _persist_console_form(
        sqlite_session_factory,
        form_id="form-backstage",
        tenant_id="tenant-1",
        access_token="backstage-token",
        definition=FormDefinition(
            form_content="# Release",
            rendered_content="# Release",
            user_actions=[UserActionConfig(id="approve", title="Approve")],
            expiration_time=datetime(2099, 1, 1, tzinfo=UTC),
        ),
        recipient_type=RecipientType.BACKSTAGE,
    )


@pytest.mark.parametrize("role", [TenantAccountRole.OWNER, TenantAccountRole.ADMIN])
# spec: human-input-classic-forms/only-workspace-admins-handle-a-backstage-link
def test_backstage_form_is_readable_and_submittable_by_workspace_admins(
    app: Flask, sqlite_session_factory: sessionmaker[Session], role: TenantAccountRole
) -> None:
    _persist_backstage_form(sqlite_session_factory)
    api = ConsoleHumanInputFormApi()
    account = _account(account_id="admin-1", role=role)

    with app.test_request_context("/console/api/form/human_input/backstage-token", method="GET"):
        response = unwrap(api.get)(api, "tenant-1", account, form_token="backstage-token")
    assert json.loads(response.get_data(as_text=True))["rendered_content"] == "# Release"

    with app.test_request_context("/console/api/form/human_input/backstage-token", method="POST"):
        unwrap(api.post)(
            api,
            HumanInputFormSubmitPayload(inputs={}, action="approve"),
            "tenant-1",
            account,
            form_token="backstage-token",
        )
    with sqlite_session_factory() as session:
        persisted = session.get(HumanInputForm, "form-backstage")
        assert persisted is not None
        assert persisted.status == HumanInputFormStatus.SUBMITTED
        assert persisted.submission_user_id == "admin-1"


@pytest.mark.parametrize(
    "role", [TenantAccountRole.EDITOR, TenantAccountRole.NORMAL, TenantAccountRole.DATASET_OPERATOR, None]
)
# spec: human-input-classic-forms/only-workspace-admins-handle-a-backstage-link
def test_backstage_form_is_missing_for_other_members_and_stays_open(
    app: Flask, sqlite_session_factory: sessionmaker[Session], role: TenantAccountRole | None
) -> None:
    _persist_backstage_form(sqlite_session_factory)
    api = ConsoleHumanInputFormApi()
    account = _account(role=role)

    with app.test_request_context("/console/api/form/human_input/backstage-token", method="GET"):
        with pytest.raises(NotFoundError):
            unwrap(api.get)(api, "tenant-1", account, form_token="backstage-token")
    with app.test_request_context("/console/api/form/human_input/backstage-token", method="POST"):
        with pytest.raises(NotFoundError):
            unwrap(api.post)(
                api,
                HumanInputFormSubmitPayload(inputs={}, action="approve"),
                "tenant-1",
                account,
                form_token="backstage-token",
            )
    with sqlite_session_factory() as session:
        persisted = session.get(HumanInputForm, "form-backstage")
        assert persisted is not None
        assert persisted.status == HumanInputFormStatus.WAITING
        assert persisted.submitted_at is None


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_backstage_form_requires_sign_in(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, method: str
) -> None:
    _persist_backstage_form(sqlite_session_factory)
    apply_config_overrides(monkeypatch, LOGIN_DISABLED=False, DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    app = Flask(__name__)
    manager = DifyLoginManager()
    manager.init_app(app)
    manager.request_loader(lambda _request: None)
    manager.unauthorized_handler(unauthorized_handler)
    ExternalApi(app).add_resource(ConsoleHumanInputFormApi, "/form/<string:form_token>")

    response = app.test_client().open(
        "/form/backstage-token",
        method=method,
        json={"inputs": {}, "action": "approve"} if method == "POST" else None,
    )

    assert response.status_code == 401
    with sqlite_session_factory() as session:
        persisted = session.get(HumanInputForm, "form-backstage")
        assert persisted is not None
        assert persisted.status == HumanInputFormStatus.WAITING


def test_workflow_events_finished_reads_real_run_and_app_via_session_factory(
    app: Flask,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    account = _account(account_id="owner-1")
    app_model = _app()
    workflow_run = _workflow_run(
        created_by=account.id,
        finished_at=datetime(2024, 1, 2, tzinfo=UTC),
    )
    workflow_run.app_id = app_model.id
    workflow_run.outputs = json.dumps({"answer": "done"})
    workflow_run.elapsed_time = 1.5
    workflow_run.total_tokens = 12
    workflow_run.total_steps = 2

    with sqlite_session_factory.begin() as session:
        session.add_all([app_model, workflow_run])

    api = ConsoleWorkflowEventsApi()
    handler = unwrap(api.get)

    with app.test_request_context(f"/console/api/workflow/{workflow_run.id}/events", method="GET"):
        response = handler(api, app_model.tenant_id, account, workflow_run_id=workflow_run.id)

    assert response.mimetype == "text/event-stream"
    body = response.get_data(as_text=True)
    assert body.startswith("data: ")
    parsed = WorkflowFinishStreamResponse.model_validate_json(body.removeprefix("data: ").strip())
    assert parsed.workflow_run_id == workflow_run.id
    assert parsed.data.outputs == {"answer": "done"}


def test_workflow_events_missing_app_raises_assertion_error_via_session_factory(
    app: Flask,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    account = _account(account_id="owner-2")
    workflow_run = _workflow_run(
        created_by=account.id,
        finished_at=datetime(2024, 1, 2, tzinfo=UTC),
    )
    workflow_run.id = "run-missing-app"
    workflow_run.app_id = "missing-app-id"

    with sqlite_session_factory.begin() as session:
        session.add(workflow_run)

    api = ConsoleWorkflowEventsApi()
    handler = unwrap(api.get)

    with app.test_request_context(f"/console/api/workflow/{workflow_run.id}/events", method="GET"):
        with pytest.raises(AssertionError, match="App not found for WorkflowRun"):
            handler(api, workflow_run.tenant_id, account, workflow_run_id=workflow_run.id)
