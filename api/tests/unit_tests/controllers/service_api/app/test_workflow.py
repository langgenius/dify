"""
Unit tests for Service API Workflow controllers.

Tests coverage for:
- WorkflowRunPayload and WorkflowLogQuery Pydantic models
- Workflow execution error handling
- App mode validation for workflow endpoints
- Workflow stop mechanism validation

Focus on:
- Pydantic model validation
- Error type mappings
- Service method interfaces
"""

import json
import sys
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from inspect import unwrap
from types import SimpleNamespace
from typing import Literal
from unittest.mock import Mock

import httpx
import pytest
from flask import Flask
from pytest_mock import MockerFixture
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import BadRequest, NotFound

from controllers.service_api.app.error import (
    NotWorkflowAppError,
    ProviderQuotaExceededError,
    TriggerWorkflowServiceModeUnavailableError,
    WorkflowVersionExecutionNotAllowedError,
)
from core.errors.error import InsufficientHostedCreditsError, QuotaExceededError
from controllers.service_api.app.workflow import (
    WorkflowAppLogApi,
    WorkflowLogQuery,
    WorkflowRunApi,
    WorkflowRunByIdApi,
    WorkflowRunDetailApi,
    WorkflowRunPayload,
    WorkflowRunResponse,
    WorkflowTaskStopApi,
)
from controllers.web.error import InvokeRateLimitError as InvokeRateLimitHttpError
from enums import (
    CloudPlan,
    DeploymentEdition,
)
from enums.creator import CreatorUserRole
from graphon.enums import WorkflowExecutionStatus
from graphon.model_runtime.errors.invoke import InvokeRateLimitError as ProviderInvokeRateLimitError
from models import Account
from models.enums import WorkflowRunTriggeredFrom
from models.model import App, AppMode, EndUser
from models.workflow import WorkflowAppLog, WorkflowAppLogCreatedFrom, WorkflowRun, WorkflowType
from repositories.workflow_app_log_query_repository import WorkflowAppLogQueryRepository
from services.billing_client import transport
from services.billing_service import BillingService
from services.errors.app import (
    IsDraftWorkflowError,
    WorkflowNotFoundError,
)
from services.errors.app import (
    TriggerWorkflowServiceModeUnavailableError as TriggerWorkflowServiceModeUnavailableServiceError,
)
from services.errors.billing import BillingUpstreamInvalidResponseError
from services.errors.llm import InvokeRateLimitError
from services.workflow_app_log_query_service import WorkflowAppLogQueryService
from tests.helpers import billing_builders as builders


class _AppGenerationBoundary:
    def generate(self, **_kwargs: object) -> object:
        raise AssertionError("the test must install its generation behavior")


@dataclass(frozen=True)
class _AppGenerationServices:
    app_generation: _AppGenerationBoundary


@pytest.fixture(autouse=True)
def app_generation(monkeypatch: pytest.MonkeyPatch) -> _AppGenerationBoundary:
    generator = _AppGenerationBoundary()
    application_services = _AppGenerationServices(app_generation=generator)
    monkeypatch.setattr(
        sys.modules["controllers.service_api.app.workflow"],
        "application_services",
        lambda: application_services,
    )
    return generator


def _default_workflow_inputs() -> dict[str, object]:
    return {"input": "value"}


def _make_workflow_run(
    run_id: str = "run-1",
    *,
    tenant_id: str = "tenant-1",
    app_id: str = "app-1",
    workflow_id: str = "wf-1",
    inputs: dict[str, object] | None = None,
    outputs: dict[str, object] | None = None,
    created_at: datetime | None = None,
    finished_at: datetime | None = None,
) -> WorkflowRun:
    run = WorkflowRun(
        id=run_id,
        tenant_id=tenant_id,
        app_id=app_id,
        workflow_id=workflow_id,
        type=WorkflowType.WORKFLOW,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version="2026-01-01",
        graph=json.dumps({"nodes": [], "edges": []}),
        inputs=json.dumps(inputs if inputs is not None else _default_workflow_inputs()),
        outputs=json.dumps(outputs if outputs is not None else {"output": "value"}),
        status=WorkflowExecutionStatus.SUCCEEDED,
        error=None,
        elapsed_time=0.1,
        total_tokens=10,
        total_steps=1,
        created_by_role=CreatorUserRole.END_USER,
        created_by="end-user-1",
        finished_at=finished_at or datetime(2026, 1, 1, tzinfo=UTC),
        exceptions_count=0,
    )
    run.created_at = created_at or datetime(2026, 1, 1, tzinfo=UTC)
    return run


def _make_workflow_app_log(
    *,
    tenant_id: str = "tenant-1",
    app_id: str = "app-1",
    workflow_run_id: str = "log-run-1",
) -> WorkflowAppLog:
    log = WorkflowAppLog(
        tenant_id=tenant_id,
        app_id=app_id,
        workflow_id="wf-1",
        workflow_run_id=workflow_run_id,
        created_from=WorkflowAppLogCreatedFrom.SERVICE_API,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
    )
    log.id = "app-log-1"
    log.created_at = datetime(2026, 1, 1, 1, 0, 3, tzinfo=UTC)
    return log


def _make_app_model(
    *,
    app_id: str = "app-1",
    tenant_id: str = "tenant-1",
    mode: AppMode = AppMode.WORKFLOW,
) -> App:
    app = App()
    app.id = app_id
    app.tenant_id = tenant_id
    app.mode = mode
    return app


def _make_end_user(user_id: str = "end-user-1") -> EndUser:
    end_user = EndUser()
    end_user.id = user_id
    return end_user


def _bind_sqlite_database(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_engine: Engine,
    sqlite_session: Session,
) -> None:
    """Bind controller- and model-owned database access to the test engine."""
    database = SimpleNamespace(engine=sqlite_engine, session=sqlite_session)
    monkeypatch.setattr(sys.modules["controllers.service_api.app.workflow"], "db", database)


def _persist_workflow_log(
    sqlite_session: Session,
    *,
    tenant_id: str,
    app_id: str,
) -> None:
    workflow_run_id = "log-run-1"
    account = Account(name="Log Account", email="log-account@example.com")
    account.id = "account-1"
    sqlite_session.add_all(
        [
            account,
            _make_workflow_run(
                run_id=workflow_run_id,
                tenant_id=tenant_id,
                app_id=app_id,
                created_at=datetime(2026, 1, 1, 1, tzinfo=UTC),
                finished_at=datetime(2026, 1, 1, 1, 0, 2, tzinfo=UTC),
            ),
            _make_workflow_app_log(
                tenant_id=tenant_id,
                app_id=app_id,
                workflow_run_id=workflow_run_id,
            ),
        ]
    )
    sqlite_session.commit()


def _expected_workflow_log_pagination_payload() -> dict[str, object]:
    return {
        "page": 1,
        "limit": 20,
        "total": 1,
        "has_more": False,
        "data": [
            {
                "id": "app-log-1",
                "workflow_run": {
                    "id": "log-run-1",
                    "version": "2026-01-01",
                    "status": "succeeded",
                    "triggered_from": "app-run",
                    "error": None,
                    "elapsed_time": 0.1,
                    "total_tokens": 10,
                    "total_steps": 1,
                    "created_at": int(datetime(2026, 1, 1, 1).timestamp()),
                    "finished_at": int(datetime(2026, 1, 1, 1, 0, 2).timestamp()),
                    "exceptions_count": 0,
                },
                "details": None,
                "created_from": "service-api",
                "created_by_role": "account",
                "created_by_account": {
                    "id": "account-1",
                    "name": "Log Account",
                    "email": "log-account@example.com",
                },
                "created_by_end_user": None,
                "created_at": int(datetime(2026, 1, 1, 1, 0, 3).timestamp()),
            }
        ],
    }


class _WorkflowAppLogsBoundary:
    def list_logs(self, **_kwargs: object) -> dict[str, object]:
        return _expected_workflow_log_pagination_payload()


@dataclass(frozen=True)
class _WorkflowLogServices:
    workflow_app_logs: _WorkflowAppLogsBoundary


def _stub_workflow_app_logs(monkeypatch: pytest.MonkeyPatch) -> _WorkflowAppLogsBoundary:
    workflow_app_logs = _WorkflowAppLogsBoundary()
    services = _WorkflowLogServices(workflow_app_logs=workflow_app_logs)
    monkeypatch.setattr(
        sys.modules["controllers.service_api.app.workflow"],
        "application_services",
        lambda: services,
    )
    return workflow_app_logs


class TestWorkflowRunPayload:
    """Test suite for WorkflowRunPayload Pydantic model."""

    def test_payload_with_required_inputs(self) -> None:
        """Test payload with required inputs field."""
        payload = WorkflowRunPayload(inputs={"key": "value"})
        assert payload.inputs == {"key": "value"}
        assert payload.files is None
        assert payload.response_mode is None

    def test_payload_with_all_fields(self) -> None:
        """Test payload with all fields populated."""
        files = [{"type": "image", "url": "http://example.com/img.png"}]
        payload = WorkflowRunPayload(inputs={"param1": "value1", "param2": 123}, files=files, response_mode="streaming")
        assert payload.inputs == {"param1": "value1", "param2": 123}
        assert payload.files == files
        assert payload.response_mode == "streaming"

    def test_payload_response_mode_blocking(self) -> None:
        """Test payload with blocking response mode."""
        payload = WorkflowRunPayload(inputs={}, response_mode="blocking")
        assert payload.response_mode == "blocking"

    def test_payload_with_complex_inputs(self) -> None:
        """Test payload with nested complex inputs."""
        complex_inputs = {
            "config": {"nested": {"value": 123}},
            "items": ["item1", "item2"],
            "metadata": {"key": "value"},
        }
        payload = WorkflowRunPayload(inputs=complex_inputs)
        assert payload.inputs == complex_inputs

    def test_payload_with_empty_inputs(self) -> None:
        """Test payload with empty inputs dict."""
        payload = WorkflowRunPayload(inputs={})
        assert payload.inputs == {}

    def test_payload_with_multiple_files(self) -> None:
        """Test payload with multiple file attachments."""
        files = [
            {"type": "image", "url": "http://example.com/img1.png"},
            {"type": "document", "upload_file_id": "file_123"},
            {"type": "audio", "url": "http://example.com/audio.mp3"},
        ]
        payload = WorkflowRunPayload(inputs={}, files=files)
        assert payload.files is not None
        assert len(payload.files) == 3


class TestWorkflowLogQuery:
    """Test suite for WorkflowLogQuery Pydantic model."""

    def test_query_with_defaults(self) -> None:
        """Test query with default values."""
        query = WorkflowLogQuery()
        assert query.keyword is None
        assert query.status is None
        assert query.created_at__before is None
        assert query.created_at__after is None
        assert query.created_by_end_user_session_id is None
        assert query.created_by_account is None
        assert query.page == 1
        assert query.limit == 20

    def test_query_with_all_filters(self) -> None:
        """Test query with all filter fields populated."""
        query = WorkflowLogQuery(
            keyword="search term",
            status="succeeded",
            created_at__before="2024-01-15T10:00:00Z",
            created_at__after="2024-01-01T00:00:00Z",
            created_by_end_user_session_id="session_123",
            created_by_account="user@example.com",
            page=2,
            limit=50,
        )
        assert query.keyword == "search term"
        assert query.status == "succeeded"
        assert query.created_at__before == "2024-01-15T10:00:00Z"
        assert query.created_at__after == "2024-01-01T00:00:00Z"
        assert query.created_by_end_user_session_id == "session_123"
        assert query.created_by_account == "user@example.com"
        assert query.page == 2
        assert query.limit == 50

    @pytest.mark.parametrize("status", ["succeeded", "failed", "stopped"])
    def test_query_valid_status_values(self, status: Literal["succeeded", "failed", "stopped"]) -> None:
        """Test all valid status values."""
        query = WorkflowLogQuery(status=status)
        assert query.status == status

    def test_query_pagination_limits(self) -> None:
        """Test query pagination boundaries."""
        query_min_page = WorkflowLogQuery(page=1)
        assert query_min_page.page == 1

        query_max_page = WorkflowLogQuery(page=99999)
        assert query_max_page.page == 99999

        query_min_limit = WorkflowLogQuery(limit=1)
        assert query_min_limit.limit == 1

        query_max_limit = WorkflowLogQuery(limit=100)
        assert query_max_limit.limit == 100

    def test_query_with_keyword_search(self) -> None:
        """Test query with keyword filter."""
        query = WorkflowLogQuery(keyword="workflow execution")
        assert query.keyword == "workflow execution"

    def test_query_with_date_filters(self) -> None:
        """Test query with before/after date filters."""
        query = WorkflowLogQuery(created_at__before="2024-12-31T23:59:59Z", created_at__after="2024-01-01T00:00:00Z")
        assert query.created_at__before == "2024-12-31T23:59:59Z"
        assert query.created_at__after == "2024-01-01T00:00:00Z"


class TestWorkflowRunResponse:
    def test_validates_workflow_run_object_shape_and_clears_paused_outputs(self) -> None:
        run = _make_workflow_run(run_id="run-paused")
        run.status = WorkflowExecutionStatus.PAUSED
        run.outputs = json.dumps({"should": "not leak"})

        result = WorkflowRunResponse.model_validate(run, from_attributes=True).model_dump(mode="json")

        assert result == {
            "id": "run-paused",
            "workflow_id": "wf-1",
            "status": "paused",
            "inputs": '{"input": "value"}',
            "outputs": {},
            "error": None,
            "total_steps": 1,
            "total_tokens": 10,
            "created_at": 1767225600,
            "finished_at": 1767225600,
            "elapsed_time": 0.1,
        }


class TestWorkflowRunRepository:
    """Test workflow run repository interface."""

    @pytest.mark.parametrize("sqlite_session", [(WorkflowRun,)], indirect=True)
    def test_workflow_run_repository_get_by_id(self, sqlite_engine: Engine, sqlite_session: Session) -> None:
        """Test repository lookup against committed tenant-scoped state."""
        run = _make_workflow_run(run_id=str(uuid.uuid4()))
        sqlite_session.add(run)
        sqlite_session.commit()
        from repositories.workflow.factory import WorkflowRepositoryFactory

        repo = WorkflowRepositoryFactory.create_api_workflow_run_repository(
            sessionmaker(bind=sqlite_engine, expire_on_commit=False)
        )

        result = repo.get_workflow_run_by_id(tenant_id="tenant-1", app_id="app-1", run_id=run.id)

        assert result is not None
        assert result.id == run.id
        assert repo.get_workflow_run_by_id(tenant_id="other-tenant", app_id="app-1", run_id=run.id) is None


class TestWorkflowRunDetailApi:
    def test_not_workflow_app(self, app: Flask) -> None:
        api = WorkflowRunDetailApi()
        handler = unwrap(api.get)
        app_model = _make_app_model(mode=AppMode.CHAT)

        with app.test_request_context("/workflows/run/1", method="GET"):
            with pytest.raises(NotWorkflowAppError):
                handler(api, app_model=app_model, workflow_run_id="run")

    @pytest.mark.parametrize("sqlite_session", [(WorkflowRun,)], indirect=True)
    def test_success(
        self,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_engine: Engine,
        sqlite_session: Session,
    ) -> None:
        run = _make_workflow_run(run_id="run", tenant_id="t1", app_id="a1")
        sqlite_session.add(run)
        sqlite_session.commit()
        _bind_sqlite_database(monkeypatch, sqlite_engine, sqlite_session)

        api = WorkflowRunDetailApi()
        handler = unwrap(api.get)
        app_model = _make_app_model(app_id="a1", tenant_id="t1")

        result = handler(api, app_model=app_model, workflow_run_id="run")
        assert result["id"] == "run"
        assert result["workflow_id"] == "wf-1"
        assert result["status"] == "succeeded"


class TestWorkflowRunApi:
    @pytest.mark.parametrize("sqlite_session", [()], indirect=True)
    def test_not_workflow_app(self, app: Flask, sqlite_session: Session) -> None:
        api = WorkflowRunApi()
        handler = unwrap(api.post)
        app_model = _make_app_model(mode=AppMode.CHAT)
        end_user = _make_end_user()

        with app.test_request_context("/workflows/run", method="POST", json={"inputs": {}}):
            with pytest.raises(NotWorkflowAppError):
                handler(api, session=sqlite_session, app_model=app_model, end_user=end_user)

    @pytest.mark.parametrize("sqlite_session", [()], indirect=True)
    @pytest.mark.parametrize("api_class", [WorkflowRunApi, WorkflowRunByIdApi])
    @pytest.mark.parametrize(
        "source_error",
        [
            pytest.param(InvokeRateLimitError, id="cloud-quota"),
            pytest.param(ProviderInvokeRateLimitError, id="provider"),
        ],
    )
    def test_maps_rate_limits_by_source(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        mocker: MockerFixture,
        sqlite_session: Session,
        config_overrides: Callable[..., None],
        api_class: type[WorkflowRunApi | WorkflowRunByIdApi],
        source_error: type[InvokeRateLimitError | ProviderInvokeRateLimitError],
        app_generation: _AppGenerationBoundary,
    ) -> None:
        """Map cloud quota and upstream provider throttles to the same HTTP 429 contract."""
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        mocker.patch.object(BillingService, "get_info", return_value=builders.subscription_info("professional"))
        generate = Mock(side_effect=source_error("rate limit reached"))
        monkeypatch.setattr(app_generation, "generate", generate)

        api = api_class()
        handler = unwrap(api.post)
        app_model = _make_app_model()
        end_user = _make_end_user()
        kwargs: dict[str, str] = {"workflow_id": str(uuid.uuid4())} if isinstance(api, WorkflowRunByIdApi) else {}

        with app.test_request_context(
            "/workflows/run", method="POST", json={"inputs": {}, "response_mode": "blocking"}
        ):
            with pytest.raises(InvokeRateLimitHttpError) as exc_info:
                handler(api, session=sqlite_session, app_model=app_model, end_user=end_user, **kwargs)

        generate.assert_called_once()
        assert exc_info.value.code == 429
        assert exc_info.value.error_code == "rate_limit_error"
        assert exc_info.value.description == "rate limit reached"

    @pytest.mark.parametrize("sqlite_session", [()], indirect=True)
    @pytest.mark.parametrize("api_class", [WorkflowRunApi, WorkflowRunByIdApi])
    @pytest.mark.parametrize(
        "source_error",
        [
            pytest.param(QuotaExceededError, id="quota"),
            pytest.param(InsufficientHostedCreditsError, id="hosted-credits"),
        ],
    )
    def test_maps_hosted_quota_exceeded(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        mocker: MockerFixture,
        sqlite_session: Session,
        config_overrides: Callable[..., None],
        api_class: type[WorkflowRunApi | WorkflowRunByIdApi],
        source_error: type[QuotaExceededError],
        app_generation: _AppGenerationBoundary,
    ) -> None:
        """Map hosted quota/credits exhaustion to a diagnosable provider_quota_exceeded contract."""
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        mocker.patch.object(BillingService, "get_info", return_value=builders.subscription_info("professional"))
        generate = Mock(side_effect=source_error())
        monkeypatch.setattr(app_generation, "generate", generate)

        api = api_class()
        handler = unwrap(api.post)
        app_model = _make_app_model()
        end_user = _make_end_user()
        kwargs: dict[str, str] = {"workflow_id": str(uuid.uuid4())} if isinstance(api, WorkflowRunByIdApi) else {}

        with app.test_request_context(
            "/workflows/run", method="POST", json={"inputs": {}, "response_mode": "blocking"}
        ):
            with pytest.raises(ProviderQuotaExceededError) as exc_info:
                handler(api, session=sqlite_session, app_model=app_model, end_user=end_user, **kwargs)

        generate.assert_called_once()
        assert exc_info.value.code == 400
        assert exc_info.value.error_code == "provider_quota_exceeded"
        assert "Hosted Model Provider" in exc_info.value.description
        assert "OpenAI" not in exc_info.value.description

    def test_trigger_workflow_returns_stable_unavailable_error(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        app_generation: _AppGenerationBoundary,
    ) -> None:
        monkeypatch.setattr(
            app_generation,
            "generate",
            Mock(side_effect=TriggerWorkflowServiceModeUnavailableServiceError()),
        )
        api = WorkflowRunApi()
        handler = unwrap(api.post)

        with app.test_request_context("/workflows/run", method="POST", json={"inputs": {}}):
            with pytest.raises(TriggerWorkflowServiceModeUnavailableError) as exc_info:
                handler(
                    api,
                    session=sqlite_session,
                    app_model=_make_app_model(),
                    end_user=_make_end_user(),
                )

        assert exc_info.value.code == 403
        assert exc_info.value.error_code == "trigger_workflow_service_mode_unavailable"

    def test_sandbox_billing_does_not_gate_default_workflow_run(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        mocker: MockerFixture,
        sqlite_session: Session,
        config_overrides: Callable[..., None],
        app_generation: _AppGenerationBoundary,
    ) -> None:
        """Allow a default sandbox workflow run without billing I/O and invoke generation once."""
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        sys.modules["controllers.service_api.app.workflow"]

        billing_get_info = mocker.patch.object(
            BillingService, "get_info", return_value=builders.subscription_info("sandbox")
        )
        generate = Mock(return_value={"result": "ok"})
        monkeypatch.setattr(app_generation, "generate", generate)

        api = WorkflowRunApi()
        handler = unwrap(api.post)

        with app.test_request_context("/workflows/run", method="POST", json={"inputs": {}}):
            response = handler(
                api,
                session=sqlite_session,
                app_model=_make_app_model(),
                end_user=_make_end_user(),
            )

        assert response.get_json() == {"result": "ok"}
        billing_get_info.assert_not_called()
        generate.assert_called_once()
        assert "external_retrieval" not in generate.call_args.kwargs


class TestWorkflowRunByIdApi:
    def test_missing_billing_plan_cannot_bypass_sandbox_restriction(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        config_overrides: Callable[..., None],
        app_generation: _AppGenerationBoundary,
    ) -> None:
        """Reject malformed Cloud billing data before the injected generation boundary is invoked."""
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, BILLING_API_URL="http://billing/v1")
        payload = builders.subscription_info().model_dump()
        del payload["subscription"]["plan"]

        def unexpected_generation(**_kwargs: object) -> object:
            """Fail if invalid billing data reaches execution; otherwise this callback has no side effects."""
            pytest.fail("Invalid billing data must be rejected before workflow execution")

        monkeypatch.setattr(app_generation, "generate", unexpected_generation)
        api = WorkflowRunByIdApi()
        with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload))) as client:
            monkeypatch.setattr(transport, "_http_client", client)
            with (
                app.test_request_context("/workflows/w1/run", method="POST", json={"inputs": {}}),
                pytest.raises(BillingUpstreamInvalidResponseError),
            ):
                unwrap(api.post)(
                    api,
                    session=sqlite_session,
                    app_model=_make_app_model(),
                    end_user=_make_end_user(),
                    workflow_id="w1",
                )

    def test_trigger_workflow_version_returns_stable_unavailable_error(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        app_generation: _AppGenerationBoundary,
    ) -> None:
        monkeypatch.setattr(
            app_generation,
            "generate",
            Mock(side_effect=TriggerWorkflowServiceModeUnavailableServiceError()),
        )
        api = WorkflowRunByIdApi()
        handler = unwrap(api.post)

        with app.test_request_context("/workflows/w1/run", method="POST", json={"inputs": {}}):
            with pytest.raises(TriggerWorkflowServiceModeUnavailableError) as exc_info:
                handler(
                    api,
                    session=sqlite_session,
                    app_model=_make_app_model(),
                    end_user=_make_end_user(),
                    workflow_id=str(uuid.uuid4()),
                )

        assert exc_info.value.code == 403
        assert exc_info.value.error_code == "trigger_workflow_service_mode_unavailable"

    def test_rejects_sandbox_plan_with_upgrade_error(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        mocker: MockerFixture,
        sqlite_session: Session,
        config_overrides: Callable[..., None],
        app_generation: _AppGenerationBoundary,
    ) -> None:
        """Reject a versioned sandbox run before the injected generation boundary is invoked."""
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        sys.modules["controllers.service_api.app.workflow"]

        billing_get_info = mocker.patch.object(
            BillingService, "get_info", return_value=builders.subscription_info("sandbox")
        )
        generate = Mock()
        monkeypatch.setattr(app_generation, "generate", generate)

        api = WorkflowRunByIdApi()
        handler = unwrap(api.post)
        app_model = _make_app_model()

        with app.test_request_context("/workflows/w1/run", method="POST", json={"inputs": {}}):
            with pytest.raises(WorkflowVersionExecutionNotAllowedError) as exc_info:
                handler(
                    api,
                    session=sqlite_session,
                    app_model=app_model,
                    end_user=_make_end_user(),
                    workflow_id="w1",
                )

        billing_get_info.assert_called_once_with(app_model.tenant_id, exclude_vector_space=True)
        generate.assert_not_called()
        assert exc_info.value.code == 403
        assert exc_info.value.error_code == "workflow_version_execution_not_allowed"
        assert exc_info.value.description == (
            "Workflow version execution is not available on your current plan. Please upgrade to a paid plan."
        )
        assert exc_info.value.data == {
            "code": "workflow_version_execution_not_allowed",
            "message": exc_info.value.description,
            "status": 403,
        }

    @pytest.mark.parametrize(
        ("deployment_edition", "plan"),
        [
            (DeploymentEdition.COMMUNITY, CloudPlan.SANDBOX),
            (DeploymentEdition.ENTERPRISE, CloudPlan.SANDBOX),
            (DeploymentEdition.CLOUD, CloudPlan.PROFESSIONAL),
        ],
    )
    def test_allows_execution_outside_enabled_sandbox_plan(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        mocker: MockerFixture,
        deployment_edition: DeploymentEdition,
        plan: CloudPlan,
        sqlite_session: Session,
        config_overrides: Callable[..., None],
        app_generation: _AppGenerationBoundary,
    ) -> None:
        """Execute once when deployment or typed billing data permits versioned workflows."""
        config_overrides(DEPLOYMENT_EDITION=deployment_edition)

        billing_get_info = mocker.patch.object(
            BillingService, "get_info", return_value=builders.subscription_info(plan)
        )
        generate = Mock(return_value={"result": "ok"})
        monkeypatch.setattr(app_generation, "generate", generate)

        api = WorkflowRunByIdApi()
        handler = unwrap(api.post)
        app_model = _make_app_model()

        with app.test_request_context("/workflows/w1/run", method="POST", json={"inputs": {}}):
            response = handler(
                api,
                session=sqlite_session,
                app_model=app_model,
                end_user=_make_end_user(),
                workflow_id="w1",
            )

        assert response.get_json() == {"result": "ok"}
        generate.assert_called_once()
        assert "external_retrieval" not in generate.call_args.kwargs
        if deployment_edition == DeploymentEdition.CLOUD:
            billing_get_info.assert_called_once_with(app_model.tenant_id, exclude_vector_space=True)
        else:
            billing_get_info.assert_not_called()

    @pytest.mark.parametrize("sqlite_session", [()], indirect=True)
    def test_not_found(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        config_overrides: Callable[..., None],
        app_generation: _AppGenerationBoundary,
    ) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
        sys.modules["controllers.service_api.app.workflow"]
        monkeypatch.setattr(
            app_generation,
            "generate",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(WorkflowNotFoundError("missing")),
        )

        api = WorkflowRunByIdApi()
        handler = unwrap(api.post)
        app_model = _make_app_model()
        end_user = _make_end_user()

        with app.test_request_context("/workflows/1/run", method="POST", json={"inputs": {}}):
            with pytest.raises(NotFound):
                handler(api, session=sqlite_session, app_model=app_model, end_user=end_user, workflow_id="w1")

    @pytest.mark.parametrize("sqlite_session", [()], indirect=True)
    def test_draft_workflow(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        config_overrides: Callable[..., None],
        app_generation: _AppGenerationBoundary,
    ) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
        sys.modules["controllers.service_api.app.workflow"]
        monkeypatch.setattr(
            app_generation,
            "generate",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(IsDraftWorkflowError("draft")),
        )

        api = WorkflowRunByIdApi()
        handler = unwrap(api.post)
        app_model = _make_app_model()
        end_user = _make_end_user()

        with app.test_request_context("/workflows/1/run", method="POST", json={"inputs": {}}):
            with pytest.raises(BadRequest):
                handler(api, session=sqlite_session, app_model=app_model, end_user=end_user, workflow_id="w1")


class TestWorkflowTaskStopApi:
    @pytest.mark.parametrize("mode", [AppMode.CHAT, AppMode.COMPLETION])
    def test_wrong_mode(self, app: Flask, mode: AppMode) -> None:
        api = WorkflowTaskStopApi()
        handler = unwrap(api.post)
        app_model = _make_app_model(mode=mode)
        end_user = _make_end_user()

        with app.test_request_context("/workflows/tasks/1/stop", method="POST"):
            with pytest.raises(NotWorkflowAppError):
                handler(api, app_model=app_model, end_user=end_user, task_id="t1")

    def test_success(self, app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
        stop_mock = Mock()
        workflow_module = sys.modules["controllers.service_api.app.workflow"]
        monkeypatch.setattr(workflow_module.AppTaskService, "stop_workflow_task", stop_mock)

        api = WorkflowTaskStopApi()
        handler = unwrap(api.post)
        app_model = _make_app_model()
        end_user = _make_end_user(user_id="u1")

        with app.test_request_context("/workflows/tasks/1/stop", method="POST"):
            response = handler(api, app_model=app_model, end_user=end_user, task_id="t1")

        assert response == {"result": "success"}
        stop_mock.assert_called_once_with(
            tenant_id=app_model.tenant_id,
            app_id=app_model.id,
            task_id="t1",
            app_mode=AppMode.WORKFLOW,
            owner=None,
        )


class TestWorkflowAppLogApi:
    def test_success(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        api = WorkflowAppLogApi()
        handler = unwrap(api.get)
        app_model = _make_app_model(app_id="a1")
        _persist_workflow_log(sqlite_session, tenant_id=app_model.tenant_id, app_id=app_model.id)

        workflow_app_logs = WorkflowAppLogQueryService(
            logs=WorkflowAppLogQueryRepository(session_factory=sqlite_session_factory),
        )
        monkeypatch.setattr(
            sys.modules["controllers.service_api.app.workflow"],
            "application_services",
            lambda: SimpleNamespace(workflow_app_logs=workflow_app_logs),
        )

        with app.test_request_context("/workflows/logs", method="GET"):
            response = handler(api, app_model=app_model)

        assert response == _expected_workflow_log_pagination_payload()


# =============================================================================
# API Endpoint Tests
#
# ``WorkflowRunDetailApi``, ``WorkflowTaskStopApi``, and
# ``WorkflowAppLogApi`` use ``@validate_app_token`` which preserves
# ``__wrapped__`` via ``functools.wraps``.  We call the unwrapped method
# directly to bypass the decorator.
# =============================================================================


@pytest.fixture
def workflow_app() -> App:
    return _make_app_model(app_id=str(uuid.uuid4()), tenant_id=str(uuid.uuid4()))


class TestWorkflowRunDetailApiGet:
    """Test suite for WorkflowRunDetailApi.get() endpoint.

    ``get`` is wrapped by ``@validate_app_token`` (preserves ``__wrapped__``),
    and we call the unwrapped method directly in tests.
    """

    @pytest.mark.parametrize("sqlite_session", [(WorkflowRun,)], indirect=True)
    def test_get_workflow_run_success(
        self,
        app: Flask,
        workflow_app: App,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_engine: Engine,
        sqlite_session: Session,
    ) -> None:
        """Test successful workflow run detail retrieval."""
        run = _make_workflow_run(
            run_id="run-1",
            tenant_id=workflow_app.tenant_id,
            app_id=workflow_app.id,
        )
        sqlite_session.add(run)
        sqlite_session.commit()
        _bind_sqlite_database(monkeypatch, sqlite_engine, sqlite_session)

        from controllers.service_api.app.workflow import WorkflowRunDetailApi

        with app.test_request_context(
            f"/workflows/run/{run.id}",
            method="GET",
        ):
            api = WorkflowRunDetailApi()
            result = unwrap(api.get)(api, app_model=workflow_app, workflow_run_id=run.id)

        assert result == {
            "id": "run-1",
            "workflow_id": "wf-1",
            "status": "succeeded",
            "inputs": '{"input": "value"}',
            "outputs": {"output": "value"},
            "error": None,
            "total_steps": 1,
            "total_tokens": 10,
            "created_at": int(datetime(2026, 1, 1).timestamp()),
            "finished_at": int(datetime(2026, 1, 1).timestamp()),
            "elapsed_time": 0.1,
        }

    def test_get_workflow_run_wrong_app_mode(self, app: Flask) -> None:
        """Test NotWorkflowAppError when app mode is not workflow or advanced_chat."""
        from controllers.service_api.app.workflow import WorkflowRunDetailApi

        app_model = _make_app_model(mode=AppMode.CHAT)

        with app.test_request_context("/workflows/run/run-1", method="GET"):
            api = WorkflowRunDetailApi()
            with pytest.raises(NotWorkflowAppError):
                unwrap(api.get)(api, app_model=app_model, workflow_run_id="run-1")


class TestWorkflowAppLogApiGet:
    """Test suite for WorkflowAppLogApi.get() endpoint.

    ``get`` is wrapped by ``@validate_app_token``.
    """

    def test_get_workflow_logs_success(
        self,
        app: Flask,
        workflow_app: App,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test successful workflow log retrieval."""
        _stub_workflow_app_logs(monkeypatch)

        from controllers.service_api.app.workflow import WorkflowAppLogApi

        with app.test_request_context("/workflows/logs?page=1&limit=20", method="GET"):
            api = WorkflowAppLogApi()
            result = unwrap(api.get)(api, app_model=workflow_app)

        assert result == _expected_workflow_log_pagination_payload()
