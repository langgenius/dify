"""Request contracts for evaluator publication and workflow kind conversion."""

from datetime import datetime
from inspect import unwrap
from uuid import UUID

import pytest
from flask import Flask
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import HTTPException, NotFound

from controllers.console.app import workflow as workflow_module
from controllers.console.error import PaidPlanRequiredError
from enums import WorkflowKind
from extensions.ext_application_services import ApplicationServices
from machinery.context import RequestContext
from models.model import AppMode
from services.errors.app import WorkflowNotFoundError
from services.errors.evaluation import (
    EvaluationDisabledError,
    EvaluationEntitlementUnavailableError,
    EvaluationPlanRequiredError,
)
from services.workflow_service import WorkflowService
from tests.helpers.unit.model_factories import make_account, make_app


@pytest.fixture(autouse=True)
def _install_application_services(
    app: Flask, monkeypatch: pytest.MonkeyPatch, account_application_services: ApplicationServices
) -> None:
    monkeypatch.setitem(app.extensions, "application_services", account_application_services)


def _service(sqlite_session: Session, monkeypatch: pytest.MonkeyPatch) -> WorkflowService:
    service = WorkflowService(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False))
    monkeypatch.setattr(workflow_module, "WorkflowService", lambda: service)
    return service


def test_publish_evaluation_workflow_route_forwards_marking_and_returns_timestamp(
    account_application_services: ApplicationServices,
    app: Flask,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(sqlite_session, monkeypatch)
    account = make_account()
    target_app = make_app(mode=AppMode.WORKFLOW)
    calls: list[dict[str, object]] = []

    def publish(**kwargs: object) -> datetime:
        calls.append(kwargs)
        return datetime(2026, 11, 13)

    monkeypatch.setattr(service, "publish_evaluation_workflow_for_app", publish)
    api = workflow_module.EvaluationPublishedWorkflowApi()
    with app.test_request_context("/apps/app-1/workflows/publish/evaluation", method="POST"):
        response = unwrap(api.post)(
            api,
            workflow_module.PublishWorkflowPayload(marked_name="Evaluator", marked_comment="Quality checks"),
            account,
            target_app,
        )

    assert calls == [
        {
            "app_model": target_app,
            "account": account,
            "credentials": account_application_services.credential_queries,
            "marked_name": "Evaluator",
            "marked_comment": "Quality checks",
        }
    ]
    assert response["result"] == "success"
    assert isinstance(response["created_at"], int)


def test_publish_evaluation_workflow_route_rejects_invalid_draft(
    app: Flask, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _service(sqlite_session, monkeypatch)

    def invalid_draft(**_kwargs: object) -> None:
        raise ValueError("draft has no evaluator outputs")

    monkeypatch.setattr(service, "publish_evaluation_workflow_for_app", invalid_draft)
    api = workflow_module.EvaluationPublishedWorkflowApi()
    with app.test_request_context("/apps/app-1/workflows/publish/evaluation", method="POST"):
        with pytest.raises(HTTPException, match="draft has no evaluator outputs") as exc_info:
            unwrap(api.post)(
                api, workflow_module.PublishWorkflowPayload(), make_account(), make_app(mode=AppMode.WORKFLOW)
            )

    assert exc_info.value.code == 400


def test_publish_evaluation_workflow_route_maps_plan_denial(
    app: Flask, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _service(sqlite_session, monkeypatch)

    def deny_publish(**_kwargs: object) -> None:
        raise EvaluationPlanRequiredError()

    monkeypatch.setattr(service, "publish_evaluation_workflow_for_app", deny_publish)
    api = workflow_module.EvaluationPublishedWorkflowApi()
    with app.test_request_context("/apps/app-1/workflows/publish/evaluation", method="POST"):
        with pytest.raises(PaidPlanRequiredError):
            unwrap(api.post)(
                api, workflow_module.PublishWorkflowPayload(), make_account(), make_app(mode=AppMode.WORKFLOW)
            )


@pytest.mark.parametrize(
    ("service_error", "http_error"),
    [(EvaluationPlanRequiredError, PaidPlanRequiredError), (EvaluationDisabledError, NotFound)],
)
def test_ordinary_publish_route_maps_evaluation_denial(
    app: Flask,
    account_application_services: ApplicationServices,
    monkeypatch: pytest.MonkeyPatch,
    service_error: type[Exception],
    http_error: type[HTTPException],
) -> None:
    def deny_publish(*_args: object, **_kwargs: object) -> None:
        raise service_error()

    monkeypatch.setitem(app.extensions, "application_services", account_application_services)
    monkeypatch.setattr(account_application_services.console_workflows, "publish", deny_publish)
    api = workflow_module.PublishedWorkflowApi()
    with app.test_request_context("/apps/app-1/workflows/publish", method="POST"):
        with pytest.raises(http_error):
            unwrap(api.post)(
                api,
                workflow_module.PublishWorkflowPayload(),
                RequestContext("request", "trace", "account", "tenant"),
                UUID(int=1),
            )


def test_convert_workflow_kind_route_maps_query_and_response(
    app: Flask, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _service(sqlite_session, monkeypatch)
    account = make_account()
    target_app = make_app(mode=AppMode.WORKFLOW)
    selected: list[WorkflowKind] = []

    def convert(**kwargs: object) -> tuple[str, str, str, datetime]:
        kind = kwargs["target_kind"]
        assert isinstance(kind, WorkflowKind)
        selected.append(kind)
        assert kwargs["app_model"] is target_app
        assert kwargs["account"] is account
        return "workflow-1", "workflow", kind.value, datetime(2026, 11, 13)

    monkeypatch.setattr(service, "convert_published_workflow_kind_for_app", convert)
    api = workflow_module.WorkflowKindConvertApi()
    with app.test_request_context("/apps/app-1/workflows/convert-type?target_type=evaluation", method="POST"):
        response = unwrap(api.post)(api, account, target_app)

    assert selected == [WorkflowKind.EVALUATION]
    assert response["workflow_id"] == "workflow-1"
    assert response["kind"] == "evaluation"
    assert isinstance(response["updated_at"], int)


def test_convert_workflow_kind_route_selects_standard_kind(
    app: Flask, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _service(sqlite_session, monkeypatch)
    selected: list[WorkflowKind] = []

    def convert(**kwargs: object) -> tuple[str, str, str, datetime]:
        kind = kwargs["target_kind"]
        assert isinstance(kind, WorkflowKind)
        selected.append(kind)
        return "workflow-1", "workflow", kind.value, datetime(2026, 11, 13)

    monkeypatch.setattr(service, "convert_published_workflow_kind_for_app", convert)
    api = workflow_module.WorkflowKindConvertApi()
    with app.test_request_context("/apps/app-1/workflows/convert-type?target_type=workflow", method="POST"):
        response = unwrap(api.post)(api, make_account(), make_app(mode=AppMode.WORKFLOW))

    assert selected == [WorkflowKind.STANDARD]
    assert response["kind"] == "standard"


@pytest.mark.parametrize("target_type", ["evaluation", "workflow"])
def test_convert_workflow_kind_route_maps_plan_denial_for_both_targets(
    app: Flask, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch, target_type: str
) -> None:
    service = _service(sqlite_session, monkeypatch)

    def deny_convert(**_kwargs: object) -> None:
        raise EvaluationPlanRequiredError()

    monkeypatch.setattr(service, "convert_published_workflow_kind_for_app", deny_convert)
    api = workflow_module.WorkflowKindConvertApi()
    with app.test_request_context(f"/apps/app-1/workflows/convert-type?target_type={target_type}", method="POST"):
        with pytest.raises(PaidPlanRequiredError):
            unwrap(api.post)(api, make_account(), make_app(mode=AppMode.WORKFLOW))


def test_convert_workflow_kind_route_maps_billing_failure_to_service_unavailable(
    app: Flask, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _service(sqlite_session, monkeypatch)

    def fail_billing(**_kwargs: object) -> None:
        raise EvaluationEntitlementUnavailableError()

    monkeypatch.setattr(service, "convert_published_workflow_kind_for_app", fail_billing)
    api = workflow_module.WorkflowKindConvertApi()
    with app.test_request_context("/apps/app-1/workflows/convert-type?target_type=workflow", method="POST"):
        with pytest.raises(HTTPException) as exc_info:
            unwrap(api.post)(api, make_account(), make_app(mode=AppMode.WORKFLOW))

    assert exc_info.value.code == 503


@pytest.mark.parametrize(
    ("error", "status_code"),
    [
        (WorkflowNotFoundError("missing workflow"), 404),
        (ValueError("invalid workflow"), 400),
    ],
)
def test_convert_workflow_kind_route_maps_service_errors(
    app: Flask, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch, error: Exception, status_code: int
) -> None:
    service = _service(sqlite_session, monkeypatch)

    def fail_convert(**_kwargs: object) -> None:
        raise error

    monkeypatch.setattr(service, "convert_published_workflow_kind_for_app", fail_convert)
    api = workflow_module.WorkflowKindConvertApi()
    with app.test_request_context("/apps/app-1/workflows/convert-type?target_type=workflow", method="POST"):
        with pytest.raises(HTTPException) as exc_info:
            unwrap(api.post)(api, make_account(), make_app(mode=AppMode.WORKFLOW))

    assert exc_info.value.code == status_code
