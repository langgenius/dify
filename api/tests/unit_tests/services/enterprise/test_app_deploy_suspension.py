"""Unit tests for Enterprise Built-in Environment suspension admission and cleanup."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import NoReturn

import httpx
import pytest
from flask import Flask
from pytest_mock import MockerFixture
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

import controllers.console.explore.message as explore_message_module
import controllers.mcp.mcp as mcp_controller_module
import controllers.openapi.app_run as openapi_app_run_module
import controllers.trigger.webhook as webhook_controller_module
import services.app_generate_service as app_generate_module
import services.enterprise.app_deploy_suspension as suspension_module
import services.message_more_like_this_generator as more_like_this_module
import services.plugin.app_invocation as plugin_app_invocation_module
import services.trigger.schedule_service as schedule_service_module
import services.trigger.webhook_service as webhook_service_module
import services.trigger.workflow_dispatch_service as workflow_dispatch_module
import tasks.remove_app_and_related_data_task as remove_app_task_module
from controllers.service_api.app.error import (
    AppDeploymentSuspendedError as ServiceApiSuspendedError,
)
from controllers.service_api.app.error import (
    AppDeploymentSuspensionUnavailableError as ServiceApiSuspensionUnavailableError,
)
from controllers.web.error import (
    AppDeploymentSuspendedError as WebSuspendedError,
)
from controllers.web.error import (
    AppDeploymentSuspensionUnavailableError as WebSuspensionUnavailableError,
)
from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom, WorkflowAppGenerateEntity
from core.mcp import types as mcp_types
from core.plugin.entities.plugin_daemon import CredentialType
from core.plugin.entities.request import TriggerInvokeEventResponse
from core.trigger.entities.entities import Subscription
from enums import DeploymentEdition
from graphon.entities.base_node_data import BaseNodeData
from graphon.enums import BuiltinNodeTypes, WorkflowExecutionStatus
from models.enums import AppTriggerStatus, CreatorUserRole, WorkflowRunTriggeredFrom, WorkflowTriggerStatus
from models.model import App, AppMCPServer, AppMode, EndUser
from models.workflow import WorkflowRun, WorkflowType
from services.app.mcp_server_service import AppMCPServerStatus
from services.enterprise.app_deploy_suspension import (
    complete_app_deletion,
    ensure_built_in_not_suspended,
)
from services.entities.message_entities import MessageAccount
from services.errors.app import (
    AppDeploymentSuspendedError,
    AppDeploymentSuspensionCheckError,
)
from services.errors.enterprise import EnterpriseAPIError
from services.knowledge.entities.retrieval import (
    KnowledgeRetrievalRequest,
    KnowledgeRetrievalResult,
    RetrievableDataset,
)
from services.message_more_like_this_service import MoreLikeThisSource
from services.quota_service import QuotaCharge, unlimited
from services.trigger.event_service import (
    PreparedTriggerEvent,
    TriggerEventDefinition,
    TriggerEventService,
)
from services.trigger.schedule_store import ClaimedSchedules, ScheduleExecution, TriggerSchedule
from services.trigger.subscription_binding_service import TriggerSubscriber
from services.trigger.subscription_query_service import TriggerSubscriptionRuntime
from services.trigger.webhook_service import WebhookContext, WebhookService
from services.trigger.workflow_dispatch_service import PluginTriggerWorkflowDispatchService
from services.workflow.entities import AsyncTriggerResponse, TriggerActor, TriggerData, TriggerWorkflowSnapshot
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_app, make_end_user, make_tenant, make_workflow


class _StubNodeData(BaseNodeData):
    pass


def _make_mock_http_client(
    handler: Callable[[httpx.Request], httpx.Response],
) -> tuple[httpx.Client, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def _transport_handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    client = httpx.Client(
        transport=httpx.MockTransport(_transport_handler),
        base_url="http://enterprise",
    )
    return client, requests


def _raise_http_error(error: httpx.HTTPError) -> Callable[[httpx.Request], httpx.Response]:
    def _handler(request: httpx.Request) -> httpx.Response:
        del request
        raise error

    return _handler


def _unexpected(*args: object, **kwargs: object) -> NoReturn:
    del args, kwargs
    raise AssertionError("unexpected dependency call")


class _UnusedKnowledgeRetriever:
    def list_datasets(self, *, tenant_id: str, dataset_ids: Sequence[str]) -> list[RetrievableDataset]:
        del tenant_id, dataset_ids
        raise AssertionError("unexpected knowledge retrieval")

    def retrieve(
        self,
        request: KnowledgeRetrievalRequest,
        *,
        request_metadata: Mapping[str, object] | None,
    ) -> KnowledgeRetrievalResult:
        del request, request_metadata
        raise AssertionError("unexpected knowledge retrieval")


class _RecordingPublisher:
    def __init__(self) -> None:
        self.published: list[bytes] = []

    def publish(self, data: bytes) -> None:
        self.published.append(data)


class _FinishResponse:
    def model_dump_json(self) -> str:
        return "{}"


class _WorkflowPause:
    def __init__(self, *, pause_id: str, state: bytes) -> None:
        self.id = pause_id
        self._state = state

    def get_state(self) -> bytes:
        return self._state


class _ResumptionContext:
    def __init__(self, *, serialized_graph_runtime_state: str, generate_entity: WorkflowAppGenerateEntity) -> None:
        self.serialized_graph_runtime_state = serialized_graph_runtime_state
        self._generate_entity = generate_entity

    def get_response_stream_filter(self) -> None:
        return None

    def get_generate_entity(self) -> WorkflowAppGenerateEntity:
        return self._generate_entity


class _WorkflowRunRepository:
    def __init__(self, *, pause: _WorkflowPause, failed_run: WorkflowRun) -> None:
        self._pause = pause
        self._failed_run = failed_run
        self.fail_calls: list[dict[str, object]] = []
        self.delete_calls: list[_WorkflowPause] = []

    def get_workflow_pause(self, workflow_run_id: str) -> _WorkflowPause:
        del workflow_run_id
        return self._pause

    def fail_workflow_pause(self, **kwargs: object) -> WorkflowRun:
        self.fail_calls.append(kwargs)
        return self._failed_run

    def delete_workflow_pause(self, pause: _WorkflowPause) -> None:
        self.delete_calls.append(pause)


class _StaticWebhookQuery:
    def __init__(self, context: WebhookContext) -> None:
        self.context = context
        self.calls: list[dict[str, object]] = []

    def get_webhook_context(self, *, webhook_id: str, debug: bool) -> WebhookContext:
        self.calls.append({"webhook_id": webhook_id, "debug": debug})
        return self.context


class _RecordingDispatcher:
    def __init__(self) -> None:
        self.calls: list[tuple[TriggerActor, TriggerData]] = []

    def trigger_workflow_async(self, *, actor: TriggerActor, trigger_data: TriggerData) -> AsyncTriggerResponse:
        self.calls.append((actor, trigger_data))
        return AsyncTriggerResponse(
            workflow_trigger_log_id="log-1",
            task_id="task-1",
            status="queued",
            queue="workflow",
        )


class _StaticEndUserProvisioner:
    def __init__(self, actors: Mapping[str, TriggerActor] | None = None) -> None:
        self.actors = dict(actors or {})
        self.calls: list[dict[str, object]] = []

    def get_or_create_trigger_end_user(self, *, tenant_id: str, app_id: str) -> TriggerActor:
        self.calls.append({"tenant_id": tenant_id, "app_id": app_id})
        return self.actors[app_id]

    def create_trigger_end_users(
        self, *, tenant_id: str, app_ids: list[str], user_id: str
    ) -> Mapping[str, TriggerActor]:
        self.calls.append({"tenant_id": tenant_id, "app_ids": list(app_ids), "user_id": user_id})
        return {app_id: self.actors[app_id] for app_id in app_ids}


class _RecordingQuotaReserve:
    def __init__(self) -> None:
        self.calls: list[tuple[object, str]] = []

    def __call__(self, quota_type: object, tenant_id: str) -> QuotaCharge:
        self.calls.append((quota_type, tenant_id))
        return unlimited()


class _RecordingScheduleQuotaReserve:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, tenant_id: str) -> QuotaCharge:
        self.calls.append(tenant_id)
        return unlimited()


class _RecordingMarkRateLimited:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, tenant_id: str) -> None:
        self.calls.append(tenant_id)


class _StaticScheduleStore:
    def __init__(self, execution: ScheduleExecution) -> None:
        self.execution = execution
        self.calls: list[str] = []

    def claim_due(self, *, now: datetime, limit: int) -> AbstractContextManager[ClaimedSchedules]:
        del now, limit
        raise AssertionError("unexpected schedule claim")

    def get_for_execution(self, schedule_id: str) -> ScheduleExecution:
        self.calls.append(schedule_id)
        return self.execution


class _RecordingScheduleDispatch:
    def __init__(self) -> None:
        self.calls: list[dict[str, str]] = []

    def __call__(self, *, account_id: str, tenant_id: str, app_id: str, node_id: str) -> str:
        self.calls.append({"account_id": account_id, "tenant_id": tenant_id, "app_id": app_id, "node_id": node_id})
        return "log-1"


class _FailingWebhookPreparer:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def prepare(self, *, webhook_id: str, debug: bool) -> NoReturn:
        del webhook_id, debug
        raise self.error


@dataclass(frozen=True, slots=True)
class _TriggerWebhookServices:
    webhooks: _FailingWebhookPreparer


@dataclass(frozen=True, slots=True)
class _ControllerApplicationServices:
    triggers: _TriggerWebhookServices


class _StaticBindingQuery:
    def __init__(self, subscribers: tuple[TriggerSubscriber, ...]) -> None:
        self.subscribers = subscribers
        self.calls: list[dict[str, str]] = []

    def get_subscriber_triggers(
        self, *, tenant_id: str, subscription_id: str, event_name: str
    ) -> tuple[TriggerSubscriber, ...]:
        self.calls.append({"tenant_id": tenant_id, "subscription_id": subscription_id, "event_name": event_name})
        return self.subscribers


class _StaticTriggerWorkflowQuery:
    def __init__(self, workflows: Mapping[str, TriggerWorkflowSnapshot]) -> None:
        self.workflows = workflows
        self.calls: list[dict[str, object]] = []

    def get_trigger_workflow(self, *, tenant_id: str, app_id: str, workflow_id: str | None) -> TriggerWorkflowSnapshot:
        del tenant_id, app_id, workflow_id
        raise AssertionError("unexpected single workflow lookup")

    def get_published_trigger_workflows(
        self, *, tenant_id: str, app_ids: Sequence[str]
    ) -> Mapping[str, TriggerWorkflowSnapshot]:
        self.calls.append({"tenant_id": tenant_id, "app_ids": list(app_ids)})
        return {app_id: self.workflows[app_id] for app_id in app_ids if app_id in self.workflows}


class _UnusedExecutionLogs:
    def create_pending(self, *, actor: TriggerActor, trigger_data: TriggerData, workflow_id: str, queue: str) -> str:
        del actor, trigger_data, workflow_id, queue
        raise AssertionError("unexpected execution log creation")

    def mark_failed(
        self,
        *,
        tenant_id: str,
        app_id: str,
        log_id: str,
        status: WorkflowTriggerStatus,
        error: str,
    ) -> None:
        del tenant_id, app_id, log_id, status, error
        raise AssertionError("unexpected execution log failure mark")

    def mark_queued(self, *, tenant_id: str, app_id: str, log_id: str, task_id: str) -> None:
        del tenant_id, app_id, log_id, task_id
        raise AssertionError("unexpected execution log queue mark")

    def record_invocation_failure(
        self,
        *,
        workflow: TriggerWorkflowSnapshot,
        actor: TriggerActor,
        trigger_data: TriggerData,
        failure_inputs: Mapping[str, str],
        error: str,
        queue: str,
    ) -> None:
        del workflow, actor, trigger_data, failure_inputs, error, queue
        raise AssertionError("unexpected invocation failure record")


class _UnusedQueuePublisher:
    def get_queue(self, tenant_id: str) -> str:
        del tenant_id
        raise AssertionError("unexpected queue lookup")

    def publish(self, *, queue: str, trigger_log_id: str) -> str:
        del queue, trigger_log_id
        raise AssertionError("unexpected queue publication")


class _UnusedSubscriptionReader:
    def get_for_execution(self, *, tenant_id: str, subscription_id: str) -> TriggerSubscriptionRuntime | None:
        del tenant_id, subscription_id
        raise AssertionError("unexpected subscription read")


class _StaticEventRequestReader:
    def get_raw_request(self, request_id: str) -> bytes:
        del request_id
        return b""

    def get_payload(self, request_id: str) -> Mapping[str, object]:
        del request_id
        return {}


class _RecordingEventGateway:
    def __init__(self, definition: TriggerEventDefinition) -> None:
        self.definition = definition
        self.describe_calls: list[dict[str, object]] = []
        self.invoke_calls: list[dict[str, object]] = []

    def describe(self, *, tenant_id: str, provider_id: object, event_name: str) -> TriggerEventDefinition:
        self.describe_calls.append({"tenant_id": tenant_id, "provider_id": provider_id, "event_name": event_name})
        return self.definition

    def invoke(
        self, *, event: PreparedTriggerEvent, user_id: str, parameters: Mapping[str, object]
    ) -> TriggerInvokeEventResponse:
        self.invoke_calls.append({"event": event, "user_id": user_id, "parameters": parameters})
        return TriggerInvokeEventResponse(variables={"k": "v"}, cancelled=False)


class _RequestNamespace:
    def __init__(self, payload: mcp_controller_module.MCPRequestPayloadInput) -> None:
        self._payload = payload

    @property
    def payload(self) -> mcp_controller_module.MCPRequestPayloadInput | None:
        return self._payload


@dataclass(frozen=True, slots=True)
class _ParentNodeRef:
    run_context: dict[str, object]


@dataclass(frozen=True, slots=True)
class _ParentGraphRef:
    nodes: dict[str, _ParentNodeRef]


@dataclass(frozen=True, slots=True)
class _ParentFrameRef:
    graph: _ParentGraphRef


@dataclass(frozen=True, slots=True)
class _WorkflowToolSourceRef:
    app_id: str
    workflow_id: str
    graph_config: dict[str, object]


@dataclass(frozen=True, slots=True)
class _RunContextRef:
    tenant_id: str


@dataclass(frozen=True, slots=True)
class _RunStateRef:
    frame_id: str
    node_id: str
    invocation_id: str


class TestEnsureBuiltInNotSuspended:
    def test_noop_outside_enterprise(self, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture) -> None:
        apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
        get_client = mocker.patch.object(suspension_module, "_get_client")

        ensure_built_in_not_suspended(tenant_id="tenant-1", app_id="app-1")

        get_client.assert_not_called()

    def test_enterprise_not_suspended_allows(self, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture) -> None:
        apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
        client, requests = _make_mock_http_client(lambda _req: httpx.Response(200, json={"suspended": False}))
        mocker.patch.object(suspension_module, "_get_client", return_value=client)

        ensure_built_in_not_suspended(tenant_id="tenant-1", app_id="app/1")

        assert len(requests) == 1
        assert requests[0].method == "GET"
        assert b"/app-deploy/apps/app%2F1/built-in-suspension" in requests[0].url.raw_path
        assert dict(requests[0].url.params) == {"tenant_id": "tenant-1"}

    def test_enterprise_suspended_raises(self, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture) -> None:
        apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
        client, _ = _make_mock_http_client(lambda _req: httpx.Response(200, json={"suspended": True}))
        mocker.patch.object(suspension_module, "_get_client", return_value=client)

        with pytest.raises(AppDeploymentSuspendedError) as exc_info:
            ensure_built_in_not_suspended(tenant_id="tenant-1", app_id="app-1")

        assert exc_info.value.error_code == "deployment_suspended"
        assert str(exc_info.value) == "The app has been suspended."

    @pytest.mark.parametrize(
        "handler",
        [
            _raise_http_error(httpx.ConnectError("boom")),
            _raise_http_error(httpx.ReadTimeout("timeout")),
            lambda _req: httpx.Response(503, json={"error": "down"}),
            lambda _req: httpx.Response(200, content=b"not-json"),
            lambda _req: httpx.Response(200, json=["not", "an", "object"]),
            lambda _req: httpx.Response(200, json={}),
            lambda _req: httpx.Response(200, json={"suspended": "false"}),
        ],
    )
    def test_enterprise_fail_closed_on_errors(
        self,
        monkeypatch: pytest.MonkeyPatch,
        mocker: MockerFixture,
        handler: Callable[[httpx.Request], httpx.Response],
    ) -> None:
        apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
        client, _ = _make_mock_http_client(handler)
        mocker.patch.object(suspension_module, "_get_client", return_value=client)

        with pytest.raises(AppDeploymentSuspensionCheckError):
            ensure_built_in_not_suspended(tenant_id="tenant-1", app_id="app-1")


class TestCompleteAppDeletion:
    def test_noop_outside_enterprise(self, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture) -> None:
        apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
        get_client = mocker.patch.object(suspension_module, "_get_client")

        complete_app_deletion(tenant_id="tenant-1", app_id="app-1")

        get_client.assert_not_called()

    def test_enterprise_posts_cleanup_payload(self, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture) -> None:
        apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
        client, requests = _make_mock_http_client(lambda _req: httpx.Response(200, json={}))
        mocker.patch.object(suspension_module, "_get_client", return_value=client)

        complete_app_deletion(tenant_id="tenant-1", app_id="app-1")

        assert len(requests) == 1
        assert requests[0].method == "POST"
        assert requests[0].url.path.endswith("/app-deploy/lifecycle/app-deletion-complete")
        assert json.loads(requests[0].content) == {"tenant_id": "tenant-1", "app_id": "app-1"}

    def test_enterprise_propagates_non_2xx(self, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture) -> None:
        apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
        client, _ = _make_mock_http_client(lambda _req: httpx.Response(500, json={"message": "internal error"}))
        mocker.patch.object(suspension_module, "_get_client", return_value=client)

        with pytest.raises(EnterpriseAPIError):
            complete_app_deletion(tenant_id="tenant-1", app_id="app-1")


class TestAdmissionPoints:
    @pytest.mark.parametrize(
        "invoke_from",
        [
            InvokeFrom.SERVICE_API,
            InvokeFrom.OPENAPI,
            InvokeFrom.WEB_APP,
            InvokeFrom.EXPLORE,
            InvokeFrom.TRIGGER,
        ],
    )
    def test_app_generate_service_checks_served_invoke_sources(
        self,
        mocker: MockerFixture,
        invoke_from: InvokeFrom,
        sqlite_session: Session,
    ) -> None:
        check = mocker.patch.object(
            app_generate_module,
            "ensure_built_in_not_suspended",
            side_effect=AppDeploymentSuspendedError(),
        )
        run_guardrails = mocker.patch.object(app_generate_module.AppGenerateService, "_run_with_guardrails")
        app_model = App(id="app-1", tenant_id="tenant-1", mode=AppMode.CHAT)
        generator = app_generate_module.AppGenerateService(knowledge_retrieval=_UnusedKnowledgeRetriever())

        with pytest.raises(AppDeploymentSuspendedError):
            generator.generate(
                session=sqlite_session,
                app_model=app_model,
                user=EndUser(id="user-1"),
                args={},
                invoke_from=invoke_from,
                streaming=False,
            )

        check.assert_called_once_with(tenant_id="tenant-1", app_id="app-1")
        run_guardrails.assert_not_called()

    def test_app_generate_service_skips_debugger(self, mocker: MockerFixture, sqlite_session: Session) -> None:
        check = mocker.patch.object(app_generate_module, "ensure_built_in_not_suspended")
        run_guardrails = mocker.patch.object(
            app_generate_module.AppGenerateService, "_run_with_guardrails", return_value={"ok": True}
        )
        app_model = App(id="app-1", tenant_id="tenant-1", mode=AppMode.CHAT)
        generator = app_generate_module.AppGenerateService(knowledge_retrieval=_UnusedKnowledgeRetriever())

        result = generator.generate(
            session=sqlite_session,
            app_model=app_model,
            user=EndUser(id="user-1"),
            args={},
            invoke_from=InvokeFrom.DEBUGGER,
            streaming=False,
        )

        assert result == {"ok": True}
        check.assert_not_called()
        run_guardrails.assert_called_once()

    def test_more_like_this_generator_blocks_when_suspended(
        self, mocker: MockerFixture, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        check = mocker.patch.object(
            more_like_this_module,
            "ensure_built_in_not_suspended",
            side_effect=AppDeploymentSuspendedError(),
        )
        generator = more_like_this_module.MessageMoreLikeThisGenerator(
            session_factory=sqlite_session_factory, knowledge_retrieval=_UnusedKnowledgeRetriever()
        )
        source = MoreLikeThisSource(
            app_id="app-1",
            tenant_id="tenant-1",
            query="question",
            inputs={},
            files=(),
            current_feature_config=None,
            historical_model_config_id="cfg-1",
        )

        with pytest.raises(AppDeploymentSuspendedError):
            generator.generate(
                source=source,
                model_config={},
                actor=MessageAccount(account_id="user-1"),
                streaming=False,
            )

        check.assert_called_once_with(tenant_id="tenant-1", app_id="app-1")

    def test_webhook_prepare_checks_only_non_debug(self, mocker: MockerFixture) -> None:
        context = WebhookContext(
            tenant_id="tenant-1",
            app_id="app-1",
            webhook_id="wh-1",
            node_id="node-1",
            created_by="user-1",
            workflow_id="wf-1",
            node_config={"id": "node-1", "data": _StubNodeData(type=BuiltinNodeTypes.START, title="Webhook")},
            status=AppTriggerStatus.ENABLED,
        )
        reader = _StaticWebhookQuery(context)
        service = WebhookService(
            webhooks=reader,
            end_users=_StaticEndUserProvisioner(),
            dispatch=_RecordingDispatcher(),
            reserve_quota=_RecordingQuotaReserve(),
            mark_rate_limited=_RecordingMarkRateLimited(),
        )
        check = mocker.patch.object(
            webhook_service_module,
            "ensure_built_in_not_suspended",
            side_effect=AppDeploymentSuspendedError(),
        )

        # Debug mode bypasses Built-in suspension check.
        assert service.prepare(webhook_id="wh-1", debug=True) is context
        check.assert_not_called()

        # Non-debug mode enforces Built-in suspension check.
        with pytest.raises(AppDeploymentSuspendedError):
            service.prepare(webhook_id="wh-1", debug=False)
        check.assert_called_once_with(tenant_id="tenant-1", app_id="app-1")

    @pytest.mark.parametrize(
        ("exc", "expected_status", "expected_code"),
        [
            (AppDeploymentSuspendedError(), 403, "deployment_suspended"),
            (AppDeploymentSuspensionCheckError(), 503, "service_unavailable"),
        ],
    )
    def test_webhook_controller_translates_suspension_errors(
        self,
        mocker: MockerFixture,
        exc: Exception,
        expected_status: int,
        expected_code: str,
    ) -> None:
        app = Flask(__name__)
        services = _ControllerApplicationServices(
            triggers=_TriggerWebhookServices(webhooks=_FailingWebhookPreparer(exc))
        )
        mocker.patch.object(webhook_controller_module, "application_services", return_value=services)

        with app.test_request_context("/triggers/webhook/wh-1", method="POST"):
            resp, status = webhook_controller_module.handle_webhook("wh-1")  # type: ignore[misc]

        assert status == expected_status
        body = resp.get_json()
        assert body["code"] == expected_code
        assert body["status"] == expected_status

    @pytest.mark.parametrize("exc", [AppDeploymentSuspendedError(), AppDeploymentSuspensionCheckError()])
    def test_schedule_service_skips_before_quota_reserve(self, mocker: MockerFixture, exc: Exception) -> None:
        schedule = TriggerSchedule(
            id="sched-1",
            tenant_id="tenant-1",
            app_id="app-1",
            node_id="node-1",
            cron_expression="* * * * *",
            timezone="UTC",
            next_run_at=None,
        )
        store = _StaticScheduleStore(ScheduleExecution(schedule=schedule, account_id="account-1"))
        reserve = _RecordingScheduleQuotaReserve()
        dispatch = _RecordingScheduleDispatch()
        service = schedule_service_module.TriggerScheduleService(
            schedules=store,
            publish=_unexpected,
            dispatch=dispatch,
            reserve=reserve,
            mark_rate_limited=_unexpected,
            now=_unexpected,
            batch_size=10,
            max_dispatch_per_tick=10,
        )
        mocker.patch.object(schedule_service_module, "ensure_built_in_not_suspended", side_effect=exc)

        service.execute("sched-1")

        assert store.calls == ["sched-1"]
        assert reserve.calls == []
        assert dispatch.calls == []

    def test_plugin_trigger_dispatch_memoizes_and_skips_suspended_apps(self, mocker: MockerFixture) -> None:
        subscription = TriggerSubscriptionRuntime(
            id="sub-1",
            tenant_id="tenant-1",
            user_id="user-1",
            provider_id="prov-1",
            endpoint_id="ep-1",
            credential_type=CredentialType.API_KEY,
            credentials={},
            subscription=Subscription(expires_at=0, endpoint="https://example.com/trigger", properties={}),
        )
        subscribers = (
            TriggerSubscriber(id="pt-1", tenant_id="tenant-1", app_id="app-suspended", node_id="n1"),
            TriggerSubscriber(id="pt-2", tenant_id="tenant-1", app_id="app-suspended", node_id="n2"),
            TriggerSubscriber(id="pt-3", tenant_id="tenant-1", app_id="app-running", node_id="n3"),
        )
        bindings = _StaticBindingQuery(subscribers)
        node_graph = json.dumps(
            {
                "nodes": [
                    {
                        "id": "n3",
                        "data": {
                            "type": "trigger-plugin",
                            "title": "Trigger",
                            "plugin_id": "langgenius/github",
                            "provider_id": "prov-1",
                            "event_name": "evt",
                            "subscription_id": "sub-1",
                            "plugin_unique_identifier": "langgenius/github:0.1.0@abc",
                            "event_parameters": {},
                        },
                    }
                ]
            }
        )
        workflows = _StaticTriggerWorkflowQuery(
            {
                "app-suspended": TriggerWorkflowSnapshot(
                    id="wf-s",
                    tenant_id="tenant-1",
                    app_id="app-suspended",
                    type="workflow",
                    version="1",
                    graph=node_graph,
                ),
                "app-running": TriggerWorkflowSnapshot(
                    id="wf-r",
                    tenant_id="tenant-1",
                    app_id="app-running",
                    type="workflow",
                    version="1",
                    graph=node_graph,
                ),
            }
        )
        reserve = _RecordingQuotaReserve()
        end_users = _StaticEndUserProvisioner(
            {
                "app-running": TriggerActor(id="eu-1", role=CreatorUserRole.END_USER),
                "app-suspended": TriggerActor(id="eu-2", role=CreatorUserRole.END_USER),
            }
        )
        definition = TriggerEventDefinition(
            plugin_unique_identifier="langgenius/github:0.1.0@abc",
            provider_name="github",
            icon="icon.svg",
            icon_dark="icon-dark.svg",
            parameters={},
        )
        gateway = _RecordingEventGateway(definition)
        events = TriggerEventService(
            subscriptions=_UnusedSubscriptionReader(),
            plugins=gateway,
            requests=_StaticEventRequestReader(),
        )
        dispatch = _RecordingDispatcher()

        def fake_check(*, tenant_id: str, app_id: str) -> None:
            assert tenant_id == "tenant-1"
            if app_id == "app-suspended":
                raise AppDeploymentSuspendedError()

        check = mocker.patch.object(workflow_dispatch_module, "ensure_built_in_not_suspended", side_effect=fake_check)

        service = PluginTriggerWorkflowDispatchService(
            workflows=workflows,
            logs=_UnusedExecutionLogs(),
            queues=_UnusedQueuePublisher(),
            dispatch=dispatch,
            events=events,
            bindings=bindings,
            end_users=end_users,
            reserve_quota=reserve,
            mark_rate_limited=_RecordingMarkRateLimited(),
        )

        dispatched = service.dispatch_event(
            user_id="u-1",
            subscription=subscription,
            event_name="evt",
            request_id="req-1",
        )

        # Checked once per unique app_id (not twice for app-suspended).
        assert check.call_count == 2
        assert [c.kwargs["app_id"] for c in check.call_args_list] == ["app-suspended", "app-running"]
        # Only app-running reserved quota and dispatched.
        assert len(reserve.calls) == 1
        assert len(gateway.invoke_calls) == 1
        assert len(dispatch.calls) == 1
        assert dispatched == 1
        invoked_event = gateway.invoke_calls[0]["event"]
        assert isinstance(invoked_event, PreparedTriggerEvent)
        assert invoked_event.definition is definition

    def test_mcp_controller_rejects_suspended_and_check_error(
        self,
        mocker: MockerFixture,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        app = Flask(__name__)
        with sqlite_session_factory.begin() as session:
            session.add_all(
                [
                    make_tenant(tenant_id="tenant-1"),
                    make_app(app_id="app-1", tenant_id="tenant-1"),
                    AppMCPServer(
                        tenant_id="tenant-1",
                        app_id="app-1",
                        name="MCP",
                        description="MCP server",
                        server_code="code",
                        status=AppMCPServerStatus.ACTIVE,
                        parameters="{}",
                    ),
                ]
            )
        api = mcp_controller_module.MCPAppApi(
            request_namespace=_RequestNamespace({"jsonrpc": "2.0", "id": 7, "method": "tools/list"}),
            session_maker=sqlite_session_factory,
        )

        # 1) Suspended -> JSON-RPC -32000, HTTP 200
        mocker.patch.object(
            mcp_controller_module,
            "ensure_built_in_not_suspended",
            side_effect=AppDeploymentSuspendedError(),
        )
        with app.test_request_context("/mcp/server/code/mcp", method="POST"):
            resp = api.post("code")
        assert resp.status_code == 200
        assert resp.get_json()["error"]["code"] == -32000
        assert resp.get_json()["id"] == 7

        # 2) Check unavailable -> JSON-RPC INTERNAL_ERROR, HTTP 503
        mocker.patch.object(
            mcp_controller_module,
            "ensure_built_in_not_suspended",
            side_effect=AppDeploymentSuspensionCheckError(),
        )
        with app.test_request_context("/mcp/server/code/mcp", method="POST"):
            resp = api.post("code")
        assert resp.status_code == 503
        assert resp.get_json()["error"]["code"] == mcp_types.INTERNAL_ERROR

        # 3) Notification when suspended -> 202 empty body
        notification_api = mcp_controller_module.MCPAppApi(
            request_namespace=_RequestNamespace({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            session_maker=sqlite_session_factory,
        )
        mocker.patch.object(
            mcp_controller_module,
            "ensure_built_in_not_suspended",
            side_effect=AppDeploymentSuspendedError(),
        )
        with app.test_request_context("/mcp/server/code/mcp", method="POST"):
            resp = notification_api.post("code")
        assert resp.status_code == 202


class TestControllerTranslations:
    def test_openapi_translate_service_errors(self) -> None:
        with pytest.raises(ServiceApiSuspendedError) as exc_info:
            with openapi_app_run_module._translate_service_errors():
                raise AppDeploymentSuspendedError()
        assert exc_info.value.code == 403
        assert exc_info.value.error_code == "deployment_suspended"

        with pytest.raises(ServiceApiSuspensionUnavailableError) as exc_info2:
            with openapi_app_run_module._translate_service_errors():
                raise AppDeploymentSuspensionCheckError()
        assert exc_info2.value.code == 503
        assert exc_info2.value.error_code == "service_unavailable"

    def test_explore_message_errors_translator(self) -> None:
        @explore_message_module._message_errors
        def raise_suspended() -> None:
            raise AppDeploymentSuspendedError()

        @explore_message_module._message_errors
        def raise_unavailable() -> None:
            raise AppDeploymentSuspensionCheckError()

        with pytest.raises(WebSuspendedError) as exc_info:
            raise_suspended()
        assert exc_info.value.code == 403

        with pytest.raises(WebSuspensionUnavailableError) as exc_info2:
            raise_unavailable()
        assert exc_info2.value.code == 503


def test_cleanup_enterprise_suspension_task_calls_complete_app_deletion(
    monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture
) -> None:
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
    called: list[tuple[str, str]] = []
    mocker.patch.object(
        remove_app_task_module,
        "complete_app_deletion",
        side_effect=lambda *, tenant_id, app_id: called.append((tenant_id, app_id)),
    )

    remove_app_task_module.cleanup_enterprise_app_deploy_suspension_task.run("tenant-1", "app-1")

    assert called == [("tenant-1", "app-1")]


class _RecordingAppScopedEndUsers:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str | None]] = []

    def get_or_create_end_user(self, tenant_id: str, app_id: str, user_id: str | None = None) -> EndUser:
        self.calls.append((tenant_id, app_id, user_id))
        return EndUser(id="end-user")


def test_plugin_backwards_invocation_blocks_suspended_built_in_app(
    mocker: MockerFixture, sqlite_session_factory: sessionmaker[Session]
) -> None:
    app_model = make_app(app_id="app-1", tenant_id="tenant-1")
    mocker.patch.object(plugin_app_invocation_module.PluginAppInvocationService, "_get_app", return_value=app_model)
    mocker.patch.object(
        plugin_app_invocation_module,
        "ensure_built_in_not_suspended",
        side_effect=AppDeploymentSuspendedError("App is paused"),
    )
    end_users = _RecordingAppScopedEndUsers()
    invocation = plugin_app_invocation_module.PluginAppInvocationService(
        session_factory=sqlite_session_factory,
        execution_driver=_unexpected,
        end_users=end_users,
        knowledge_retrieval=_UnusedKnowledgeRetriever(),
    )

    with pytest.raises(AppDeploymentSuspendedError, match="App is paused"):
        invocation.invoke_app(
            app_id="app-1",
            user_id="",
            tenant_id="tenant-1",
            conversation_id=None,
            query="hello",
            stream=False,
            inputs={},
            files=[],
            session=sqlite_session_factory(),
        )

    assert end_users.calls == []


def test_workflow_tool_invoke_blocks_when_suspended(mocker: MockerFixture, sqlite_session: Session) -> None:
    import core.tools.workflow_as_tool.tool as workflow_tool_module
    from core.tools.__base.tool_runtime import ToolRuntime
    from core.tools.entities.common_entities import I18nObject
    from core.tools.entities.tool_entities import ToolEntity, ToolIdentity
    from core.tools.errors import ToolInvokeError
    from core.tools.workflow_as_tool.tool import WorkflowTool

    tool = WorkflowTool(
        workflow_app_id="app-1",
        workflow_id="wf-1",
        workflow_as_tool_id="tool-1",
        version="1",
        workflow_call_depth=1,
        entity=ToolEntity(
            identity=ToolIdentity(author="t", name="t", label=I18nObject(en_US="t"), provider="p"),
            parameters=[],
            description=None,
            has_runtime_parameters=False,
        ),
        runtime=ToolRuntime(tenant_id="tenant-1", invoke_from=InvokeFrom.SERVICE_API),
    )
    mocker.patch.object(tool, "_get_app", return_value=make_app(app_id="app-1", tenant_id="tenant-1"))
    get_workflow = mocker.patch.object(tool, "_get_workflow")
    check = mocker.patch.object(
        workflow_tool_module,
        "ensure_built_in_not_suspended",
        side_effect=AppDeploymentSuspendedError("App is paused"),
    )

    with pytest.raises(ToolInvokeError, match="App is paused"):
        list(tool.invoke(session=sqlite_session, user_id="user-1", tool_parameters={}))

    check.assert_called_once_with(tenant_id="tenant-1", app_id="app-1")
    get_workflow.assert_not_called()


def test_workflow_tool_container_handler_blocks_when_suspended(mocker: MockerFixture) -> None:
    import core.workflow.workflow_tool_container_handler as container_handler_module
    from core.workflow.workflow_tool_container_handler import (
        WorkflowToolContainerHandler,
        WorkflowToolContainerPayload,
    )

    parent_node = _ParentNodeRef(run_context={})
    parent_frame = _ParentFrameRef(graph=_ParentGraphRef(nodes={"node-1": parent_node}))
    source = _WorkflowToolSourceRef(app_id="child-app", workflow_id="child-wf", graph_config={})
    handler = WorkflowToolContainerHandler(
        frame_registry={"root": parent_frame},  # type: ignore[arg-type]
        sources={"child-wf": source},  # type: ignore[arg-type]
    )
    mocker.patch.object(
        container_handler_module,
        "resolve_dify_run_context",
        return_value=_RunContextRef(tenant_id="tenant-1"),
    )
    check = mocker.patch.object(
        container_handler_module,
        "ensure_built_in_not_suspended",
        side_effect=AppDeploymentSuspendedError("Child app paused"),
    )
    run_state = _RunStateRef(frame_id="root", node_id="node-1", invocation_id="inv-1")
    payload = WorkflowToolContainerPayload(
        source_app_id="child-app",
        source_workflow_id="child-wf",
        source_workflow_version="1",
        call_depth=1,
        inputs={},
        inputs_for_log={},
        files=[],
    )

    with pytest.raises(AppDeploymentSuspendedError, match="Child app paused"):
        handler._create_frame(
            run_state=run_state,  # type: ignore[arg-type]
            payload=payload,
            frame_id="frame-1",
        )

    check.assert_called_once_with(tenant_id="tenant-1", app_id="child-app")


def test_resume_app_execution_blocks_suspended_served_run_and_skips_debugger(
    mocker: MockerFixture,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    import tasks.app_generate.workflow_execute_task as execute_task_module

    app_model = make_app(app_id="app-1", tenant_id="tenant-1", mode=AppMode.WORKFLOW)
    workflow = make_workflow(workflow_id="wf-1", tenant_id="tenant-1", app_id="app-1")
    user = make_end_user(end_user_id="user-1", tenant_id="tenant-1", app_id="app-1")
    workflow_run = WorkflowRun(
        id="run-1",
        task_id="task-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="wf-1",
        type=WorkflowType.WORKFLOW,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version=workflow.version,
        graph="{}",
        inputs="{}",
        status=WorkflowExecutionStatus.RUNNING,
        created_by_role=CreatorUserRole.END_USER,
        created_by=user.id,
    )
    with sqlite_session_factory.begin() as session:
        session.add_all([make_tenant(tenant_id="tenant-1"), app_model, workflow, user, workflow_run])

    generate_entity = WorkflowAppGenerateEntity(
        task_id="task-1",
        inputs={},
        files=[],
        user_id="user-1",
        stream=False,
        invoke_from=InvokeFrom.SERVICE_API,
        user_from=UserFrom.END_USER,
        workflow_execution_id="exec-1",
    )

    @dataclass(frozen=True, slots=True)
    class _DbHolder:
        engine: Engine

    mocker.patch.object(execute_task_module, "db", _DbHolder(engine=sqlite_engine))
    topic = _RecordingPublisher()
    mocker.patch.object(execute_task_module.MessageBasedAppGenerator, "get_response_topic", return_value=topic)
    mocker.patch.object(
        execute_task_module.WorkflowResponseConverter,
        "workflow_run_result_to_finish_response",
        return_value=_FinishResponse(),
    )
    check = mocker.patch.object(
        execute_task_module,
        "ensure_built_in_not_suspended",
        side_effect=AppDeploymentSuspendedError("App is paused"),
    )

    pause_entity = _WorkflowPause(pause_id="pause-1", state=b"{}")
    mocker.patch.object(
        execute_task_module.WorkflowResumptionContext,
        "loads",
        return_value=_ResumptionContext(
            serialized_graph_runtime_state="{}",
            generate_entity=generate_entity,
        ),
    )
    mocker.patch.object(execute_task_module.RuntimeState, "from_snapshot", return_value=object())

    workflow_run_repo = _WorkflowRunRepository(pause=pause_entity, failed_run=workflow_run)
    mocker.patch.object(
        execute_task_module.WorkflowRepositoryFactory,
        "create_api_workflow_run_repository",
        return_value=workflow_run_repo,
    )

    execute_task_module._resume_app_execution(
        {"workflow_run_id": "run-1"},
        knowledge_retrieval=_UnusedKnowledgeRetriever(),
    )

    check.assert_called_once_with(tenant_id="tenant-1", app_id="app-1")
    assert workflow_run_repo.fail_calls == [
        {
            "tenant_id": "tenant-1",
            "app_id": "app-1",
            "workflow_run_id": "run-1",
            "pause_id": "pause-1",
            "error": "App is paused",
        }
    ]
    assert workflow_run_repo.delete_calls == [pause_entity]
    assert topic.published == [b"{}"]
