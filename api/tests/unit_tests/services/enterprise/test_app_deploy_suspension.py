"""Unit tests for Enterprise Built-in Environment suspension admission and cleanup."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from flask import Flask
from pytest_mock import MockerFixture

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
from core.app.entities.app_invoke_entities import InvokeFrom
from core.mcp import types as mcp_types
from enums import DeploymentEdition
from models.enums import AppTriggerStatus
from services.enterprise.app_deploy_suspension import (
    complete_app_deletion,
    ensure_built_in_not_suspended,
)
from services.errors.app import (
    AppDeploymentSuspendedError,
    AppDeploymentSuspensionCheckError,
)
from services.errors.enterprise import EnterpriseAPIError
from services.trigger.webhook_service import WebhookContext, WebhookService
from services.trigger.workflow_dispatch_service import PluginTriggerWorkflowDispatchService
from tests.helpers.unit.config_override import apply_config_overrides


class _FakeResponse:
    def __init__(
        self,
        status_code: int,
        payload: object = None,
        *,
        invalid_json: bool = False,
        reason_phrase: str = "OK",
    ) -> None:
        self.status_code = status_code
        self.reason_phrase = reason_phrase
        self._payload = payload
        self._invalid_json = invalid_json
        self.text = str(payload)

    @property
    def is_success(self) -> bool:
        return 200 <= self.status_code < 300

    def json(self) -> object:
        if self._invalid_json:
            raise ValueError("invalid json")
        return self._payload


class TestEnsureBuiltInNotSuspended:
    def test_noop_outside_enterprise(self, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture) -> None:
        apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
        get_client = mocker.patch.object(suspension_module, "_get_client")

        ensure_built_in_not_suspended(tenant_id="tenant-1", app_id="app-1")

        get_client.assert_not_called()

    def test_enterprise_not_suspended_allows(self, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture) -> None:
        apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
        client = MagicMock()
        client.request.return_value = _FakeResponse(200, {"suspended": False})
        mocker.patch.object(suspension_module, "_get_client", return_value=client)

        ensure_built_in_not_suspended(tenant_id="tenant-1", app_id="app/1")

        client.request.assert_called_once()
        method, url = client.request.call_args.args[:2]
        assert method == "GET"
        assert url.endswith("/app-deploy/apps/app%2F1/built-in-suspension")
        assert client.request.call_args.kwargs["params"] == {"tenant_id": "tenant-1"}

    def test_enterprise_suspended_raises(self, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture) -> None:
        apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
        client = MagicMock()
        client.request.return_value = _FakeResponse(200, {"suspended": True})
        mocker.patch.object(suspension_module, "_get_client", return_value=client)

        with pytest.raises(AppDeploymentSuspendedError) as exc_info:
            ensure_built_in_not_suspended(tenant_id="tenant-1", app_id="app-1")

        assert exc_info.value.error_code == "deployment_suspended"
        assert str(exc_info.value) == "The app has been suspended."

    @pytest.mark.parametrize(
        "response_or_exc",
        [
            httpx.ConnectError("boom"),
            httpx.ReadTimeout("timeout"),
            _FakeResponse(503, {"error": "down"}),
            _FakeResponse(200, invalid_json=True),
            _FakeResponse(200, ["not", "an", "object"]),
            _FakeResponse(200, {}),
            _FakeResponse(200, {"suspended": "false"}),
        ],
    )
    def test_enterprise_fail_closed_on_errors(
        self,
        monkeypatch: pytest.MonkeyPatch,
        mocker: MockerFixture,
        response_or_exc: object,
    ) -> None:
        apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
        client = MagicMock()
        if isinstance(response_or_exc, Exception):
            client.request.side_effect = response_or_exc
        else:
            client.request.return_value = response_or_exc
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
        client = MagicMock()
        client.request.return_value = _FakeResponse(200, {})
        mocker.patch.object(suspension_module, "_get_client", return_value=client)

        complete_app_deletion(tenant_id="tenant-1", app_id="app-1")

        method, url = client.request.call_args.args[:2]
        assert method == "POST"
        assert url.endswith("/app-deploy/lifecycle/app-deletion-complete")
        assert client.request.call_args.kwargs["json"] == {"tenant_id": "tenant-1", "app_id": "app-1"}

    def test_enterprise_propagates_non_2xx(self, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture) -> None:
        apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
        client = MagicMock()
        client.request.return_value = _FakeResponse(500, {"message": "internal error"})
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
        self, mocker: MockerFixture, invoke_from: InvokeFrom
    ) -> None:
        check = mocker.patch.object(
            app_generate_module,
            "ensure_built_in_not_suspended",
            side_effect=AppDeploymentSuspendedError(),
        )
        run_guardrails = mocker.patch.object(app_generate_module.AppGenerateService, "_run_with_guardrails")
        app_model = SimpleNamespace(tenant_id="tenant-1", id="app-1")
        generator = app_generate_module.AppGenerateService(knowledge_retrieval=MagicMock())

        with pytest.raises(AppDeploymentSuspendedError):
            generator.generate(
                session=MagicMock(),
                app_model=app_model,  # type: ignore[arg-type]
                user=MagicMock(),
                args={},
                invoke_from=invoke_from,
                streaming=False,
            )

        check.assert_called_once_with(tenant_id="tenant-1", app_id="app-1")
        run_guardrails.assert_not_called()

    def test_app_generate_service_skips_debugger(self, mocker: MockerFixture) -> None:
        check = mocker.patch.object(app_generate_module, "ensure_built_in_not_suspended")
        run_guardrails = mocker.patch.object(
            app_generate_module.AppGenerateService, "_run_with_guardrails", return_value={"ok": True}
        )
        app_model = SimpleNamespace(tenant_id="tenant-1", id="app-1", mode="chat")
        generator = app_generate_module.AppGenerateService(knowledge_retrieval=MagicMock())

        result = generator.generate(
            session=MagicMock(),
            app_model=app_model,  # type: ignore[arg-type]
            user=MagicMock(),
            args={},
            invoke_from=InvokeFrom.DEBUGGER,
            streaming=False,
        )

        assert result == {"ok": True}
        check.assert_not_called()
        run_guardrails.assert_called_once()

    def test_more_like_this_generator_blocks_when_suspended(self, mocker: MockerFixture) -> None:
        check = mocker.patch.object(
            more_like_this_module,
            "ensure_built_in_not_suspended",
            side_effect=AppDeploymentSuspendedError(),
        )
        generator = more_like_this_module.MessageMoreLikeThisGenerator(
            session_factory=MagicMock(), knowledge_retrieval=MagicMock()
        )
        source = SimpleNamespace(
            tenant_id="tenant-1",
            app_id="app-1",
            historical_model_config_id="cfg-1",
        )

        with pytest.raises(AppDeploymentSuspendedError):
            generator.generate(source=source, model_config=MagicMock(), actor=MagicMock(), streaming=False)  # type: ignore[arg-type]

        check.assert_called_once_with(tenant_id="tenant-1", app_id="app-1")

    def test_webhook_prepare_checks_only_non_debug(self, mocker: MockerFixture) -> None:
        context = WebhookContext(
            tenant_id="tenant-1",
            app_id="app-1",
            webhook_id="wh-1",
            node_id="node-1",
            created_by="user-1",
            workflow_id="wf-1",
            node_config={},
            status=AppTriggerStatus.ENABLED,
        )
        reader = MagicMock()
        reader.get_webhook_context.return_value = context
        service = WebhookService(
            webhooks=reader,
            end_users=MagicMock(),
            dispatch=MagicMock(),
            reserve_quota=MagicMock(),
            mark_rate_limited=MagicMock(),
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
        services = MagicMock()
        services.triggers.webhooks.prepare.side_effect = exc
        mocker.patch.object(webhook_controller_module, "application_services", return_value=services)

        with app.test_request_context("/triggers/webhook/wh-1", method="POST"):
            resp, status = webhook_controller_module.handle_webhook("wh-1")  # type: ignore[misc]

        assert status == expected_status
        body = resp.get_json()
        assert body["code"] == expected_code
        assert body["status"] == expected_status

    @pytest.mark.parametrize("exc", [AppDeploymentSuspendedError(), AppDeploymentSuspensionCheckError()])
    def test_schedule_service_skips_before_quota_reserve(self, mocker: MockerFixture, exc: Exception) -> None:
        schedule = SimpleNamespace(tenant_id="tenant-1", app_id="app-1", node_id="node-1")
        schedules = MagicMock()
        schedules.get_for_execution.return_value = SimpleNamespace(schedule=schedule)
        reserve = MagicMock()
        dispatch = MagicMock()
        service = schedule_service_module.TriggerScheduleService(
            schedules=schedules,
            publish=MagicMock(),
            dispatch=dispatch,
            reserve=reserve,
            mark_rate_limited=MagicMock(),
            now=MagicMock(),
            batch_size=10,
            max_dispatch_per_tick=10,
        )
        mocker.patch.object(schedule_service_module, "ensure_built_in_not_suspended", side_effect=exc)

        service.execute("sched-1")

        reserve.assert_not_called()
        dispatch.assert_not_called()

    def test_plugin_trigger_dispatch_memoizes_and_skips_suspended_apps(self, mocker: MockerFixture) -> None:
        import json

        subscription = SimpleNamespace(
            id="sub-1",
            tenant_id="tenant-1",
            provider_id="prov-1",
            credentials={},
            credential_type="api-key",
            endpoint_id="ep-1",
        )
        subscribers = [
            SimpleNamespace(id="pt-1", app_id="app-suspended", node_id="n1"),
            SimpleNamespace(id="pt-2", app_id="app-suspended", node_id="n2"),
            SimpleNamespace(id="pt-3", app_id="app-running", node_id="n3"),
        ]
        bindings = MagicMock()
        bindings.get_subscriber_triggers.return_value = subscribers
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
        workflows = MagicMock()
        workflows.get_published_trigger_workflows.return_value = {
            "app-suspended": SimpleNamespace(id="wf-s", graph=node_graph),
            "app-running": SimpleNamespace(id="wf-r", graph=node_graph),
        }
        reserve = MagicMock()
        end_users = MagicMock()
        end_users.create_trigger_end_users.return_value = {
            "app-running": SimpleNamespace(id="eu-1"),
            "app-suspended": SimpleNamespace(id="eu-2"),
        }
        events = MagicMock()
        events.prepare.return_value = SimpleNamespace(
            definition=SimpleNamespace(
                plugin_unique_identifier="langgenius/github:0.1.0@abc",
                icon="icon.svg",
                icon_dark="icon-dark.svg",
                provider_name="github",
            )
        )
        events.invoke.return_value = SimpleNamespace(variables={"k": "v"}, cancelled=False)
        dispatch = MagicMock()

        def fake_check(*, tenant_id: str, app_id: str) -> None:
            assert tenant_id == "tenant-1"
            if app_id == "app-suspended":
                raise AppDeploymentSuspendedError()

        check = mocker.patch.object(workflow_dispatch_module, "ensure_built_in_not_suspended", side_effect=fake_check)

        service = PluginTriggerWorkflowDispatchService(
            workflows=workflows,
            logs=MagicMock(),
            queues=MagicMock(),
            dispatch=dispatch,
            events=events,
            bindings=bindings,
            end_users=end_users,
            reserve_quota=reserve,
            mark_rate_limited=MagicMock(),
        )

        dispatched = service.dispatch_event(
            user_id="u-1",
            subscription=subscription,  # type: ignore[arg-type]
            event_name="evt",
            request_id="req-1",
        )

        # Checked once per unique app_id (not twice for app-suspended).
        assert check.call_count == 2
        assert [c.kwargs["app_id"] for c in check.call_args_list] == ["app-suspended", "app-running"]
        # Only app-running reserved quota and dispatched.
        assert reserve.call_count == 1
        assert events.invoke.call_count == 1
        assert dispatch.trigger_workflow_async.call_count == 1
        assert dispatched == 1

    def test_mcp_controller_rejects_suspended_and_check_error(self, mocker: MockerFixture) -> None:
        app = Flask(__name__)
        api = mcp_controller_module.MCPAppApi()
        fake_session = MagicMock()
        fake_cm = MagicMock()
        fake_cm.__enter__.return_value = fake_session
        fake_cm.__exit__.return_value = False
        sessions = MagicMock()
        sessions.begin.return_value = fake_cm
        mocker.patch.object(mcp_controller_module.session_factory, "get_session_maker", return_value=sessions)
        mocker.patch.object(
            api,
            "_get_mcp_server_and_app",
            return_value=(
                SimpleNamespace(id="srv-1", status="active"),
                SimpleNamespace(id="app-1", tenant_id="tenant-1"),
            ),
        )
        mocker.patch.object(api, "_validate_server_status")
        mocker.patch.object(
            api,
            "_request_namespace",
            SimpleNamespace(payload={"jsonrpc": "2.0", "id": 7, "method": "tools/list"}),
        )
        mocker.patch.object(
            api,
            "_parse_mcp_request",
            return_value=mcp_types.ClientRequest(mcp_types.ListToolsRequest(method="tools/list")),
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
        mocker.patch.object(
            api,
            "_parse_mcp_request",
            return_value=mcp_types.ClientNotification(
                mcp_types.InitializedNotification(method="notifications/initialized")
            ),
        )
        mocker.patch.object(
            mcp_controller_module,
            "ensure_built_in_not_suspended",
            side_effect=AppDeploymentSuspendedError(),
        )
        with app.test_request_context("/mcp/server/code/mcp", method="POST"):
            resp = api.post("code")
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


def test_plugin_backwards_invocation_blocks_suspended_built_in_app(mocker: MockerFixture) -> None:
    app = SimpleNamespace(id="app-1", tenant_id="tenant-1")
    mocker.patch.object(plugin_app_invocation_module.PluginAppInvocationService, "_get_app", return_value=app)
    mocker.patch.object(
        plugin_app_invocation_module,
        "ensure_built_in_not_suspended",
        side_effect=AppDeploymentSuspendedError("App is paused"),
    )
    end_users = MagicMock()
    invocation = plugin_app_invocation_module.PluginAppInvocationService(
        session_factory=MagicMock(), execution_driver=MagicMock(), end_users=end_users, knowledge_retrieval=MagicMock()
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
            session=MagicMock(),
        )

    end_users.get_or_create_end_user.assert_not_called()


def test_workflow_tool_invoke_blocks_when_suspended(mocker: MockerFixture) -> None:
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
    mocker.patch.object(tool, "_get_app", return_value=SimpleNamespace(id="app-1", tenant_id="tenant-1"))
    get_workflow = mocker.patch.object(tool, "_get_workflow")
    check = mocker.patch.object(
        workflow_tool_module,
        "ensure_built_in_not_suspended",
        side_effect=AppDeploymentSuspendedError("App is paused"),
    )

    with pytest.raises(ToolInvokeError, match="App is paused"):
        list(tool.invoke(session=MagicMock(), user_id="user-1", tool_parameters={}))

    check.assert_called_once_with(tenant_id="tenant-1", app_id="app-1")
    get_workflow.assert_not_called()


def test_workflow_tool_container_handler_blocks_when_suspended(mocker: MockerFixture) -> None:
    import core.workflow.workflow_tool_container_handler as container_handler_module
    from core.workflow.workflow_tool_container_handler import (
        WorkflowToolContainerHandler,
        WorkflowToolContainerPayload,
    )

    parent_node = SimpleNamespace(run_context={})
    parent_frame = SimpleNamespace(graph=SimpleNamespace(nodes={"node-1": parent_node}))
    source = SimpleNamespace(app_id="child-app", workflow_id="child-wf", graph_config={})
    handler = WorkflowToolContainerHandler(
        frame_registry={"root": parent_frame},  # type: ignore[arg-type]
        sources={"child-wf": source},  # type: ignore[arg-type]
        hidden_event_listener=MagicMock(),
        event_listener_factory=MagicMock(),
        execution_context_factory=MagicMock(),
    )
    mocker.patch.object(
        container_handler_module,
        "resolve_dify_run_context",
        return_value=SimpleNamespace(tenant_id="tenant-1"),
    )
    check = mocker.patch.object(
        container_handler_module,
        "ensure_built_in_not_suspended",
        side_effect=AppDeploymentSuspendedError("Child app paused"),
    )
    run_state = SimpleNamespace(frame_id="root", node_id="node-1", invocation_id="inv-1")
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


def test_resume_app_execution_blocks_suspended_served_run_and_skips_debugger(mocker: MockerFixture) -> None:
    import tasks.app_generate.workflow_execute_task as execute_task_module
    from core.app.entities.app_invoke_entities import WorkflowAppGenerateEntity

    workflow_run = SimpleNamespace(
        id="run-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="wf-1",
        created_by="user-1",
        connection_context=None,
        task_id="task-1",
    )
    workflow = SimpleNamespace(id="wf-1", graph_dict={})
    app_model = SimpleNamespace(id="app-1", tenant_id="tenant-1")
    user = SimpleNamespace(id="user-1")

    fake_session = MagicMock()
    fake_session.__enter__.return_value = fake_session
    fake_session.__exit__.return_value = False
    fake_session.get.side_effect = [workflow_run, workflow, app_model]

    mocker.patch.object(execute_task_module, "db", SimpleNamespace(engine=MagicMock()))
    mocker.patch.object(execute_task_module, "sessionmaker", return_value=MagicMock())
    mocker.patch.object(execute_task_module, "_reconcile_trigger_result", return_value=False)
    mocker.patch.object(execute_task_module, "Session", return_value=fake_session)
    mocker.patch.object(execute_task_module, "_resolve_user_for_run", return_value=user)
    topic = MagicMock()
    mocker.patch.object(execute_task_module.MessageBasedAppGenerator, "get_response_topic", return_value=topic)
    mocker.patch.object(
        execute_task_module.WorkflowResponseConverter,
        "workflow_run_result_to_finish_response",
        return_value=SimpleNamespace(model_dump_json=lambda: "{}"),
    )
    check = mocker.patch.object(
        execute_task_module,
        "ensure_built_in_not_suspended",
        side_effect=AppDeploymentSuspendedError("App is paused"),
    )

    pause_entity = SimpleNamespace(
        id="pause-1",
        get_state=lambda: b"{}",
    )
    generate_entity = MagicMock(spec=WorkflowAppGenerateEntity)
    generate_entity.invoke_from = InvokeFrom.SERVICE_API
    generate_entity.task_id = "task-1"
    generate_entity.connection_context = None
    mocker.patch.object(
        execute_task_module.WorkflowResumptionContext,
        "loads",
        return_value=SimpleNamespace(
            serialized_graph_runtime_state="{}",
            get_response_stream_filter=lambda: None,
            get_generate_entity=lambda: generate_entity,
        ),
    )
    mocker.patch.object(execute_task_module.RuntimeState, "from_snapshot", return_value=MagicMock())

    workflow_run_repo = MagicMock()
    workflow_run_repo.get_workflow_pause.return_value = pause_entity
    workflow_run_repo.fail_workflow_pause.return_value = workflow_run
    mocker.patch.object(
        execute_task_module.WorkflowRepositoryFactory,
        "create_api_workflow_run_repository",
        return_value=workflow_run_repo,
    )

    execute_task_module._resume_app_execution(
        {"workflow_run_id": "run-1"},
        knowledge_retrieval=MagicMock(),
    )

    check.assert_called_once_with(tenant_id="tenant-1", app_id="app-1")
    workflow_run_repo.fail_workflow_pause.assert_called_once_with(
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_run_id="run-1",
        pause_id="pause-1",
        error="App is paused",
    )
    workflow_run_repo.delete_workflow_pause.assert_called_once_with(pause_entity)
    topic.publish.assert_called_once_with(b"{}")
