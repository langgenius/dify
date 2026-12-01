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

        with pytest.raises(AppDeploymentSuspendedError):
            app_generate_module.AppGenerateService.generate(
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
        app_model = SimpleNamespace(tenant_id="tenant-1", id="app-1")

        result = app_generate_module.AppGenerateService.generate(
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
        generator = more_like_this_module.MessageMoreLikeThisGenerator(session_factory=MagicMock())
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
            mcp_controller_module,
            "mcp_ns",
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


def test_remove_app_task_schedules_enterprise_suspension_cleanup(
    monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture
) -> None:
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
    scheduled: list[dict[str, str]] = []
    mocker.patch.object(
        remove_app_task_module.cleanup_enterprise_app_deploy_suspension_task,
        "apply_async",
        side_effect=lambda *, kwargs: scheduled.append(kwargs),
    )
    mocker.patch.object(remove_app_task_module, "_schedule_app_network_access_group_binding_cleanup")
    mocker.patch.object(remove_app_task_module, "cleanup_app_storage")
    for fn_name in (
        "_delete_workflow_agent_node_bindings",
        "_delete_app_model_configs",
        "_delete_app_site",
        "_delete_app_api_tokens",
        "_delete_app_resource_access_token_relations",
        "_delete_installed_apps",
        "_delete_recommended_apps",
        "_delete_app_annotation_data",
        "_delete_app_dataset_joins",
        "_delete_app_workflows",
        "_delete_app_workflow_runs",
        "_delete_app_workflow_node_executions",
        "_delete_app_workflow_app_logs",
        "_delete_app_workflow_archive_logs",
        "_delete_app_conversations",
        "_delete_app_messages",
        "_delete_workflow_tool_providers",
        "_delete_trace_app_configs",
        "_delete_conversation_variables",
        "_delete_draft_variables",
        "_delete_end_users",
        "_delete_app_tag_bindings",
        "_delete_app_mcp_servers",
        "_delete_app_triggers",
        "_delete_workflow_plugin_triggers",
        "_delete_workflow_webhook_triggers",
        "_delete_workflow_schedule_plans",
        "_delete_workflow_trigger_logs",
        "_delete_app_stars",
    ):
        if hasattr(remove_app_task_module, fn_name):
            mocker.patch.object(remove_app_task_module, fn_name)
    mocker.patch.object(remove_app_task_module.ApiTokenCache, "delete_by_app_id", create=True)

    remove_app_task_module.remove_app_and_related_data_task.run("tenant-1", "app-1")

    assert scheduled == [{"tenant_id": "tenant-1", "app_id": "app-1"}]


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
    from core.plugin.backwards_invocation.app import PluginAppBackwardsInvocation

    app = SimpleNamespace(id="app-1", tenant_id="tenant-1")
    mocker.patch.object(PluginAppBackwardsInvocation, "_get_app", return_value=app)
    mocker.patch(
        "services.enterprise.app_deploy_suspension.ensure_built_in_not_suspended",
        side_effect=AppDeploymentSuspendedError("App is paused"),
    )
    end_users = MagicMock()

    with pytest.raises(AppDeploymentSuspendedError, match="App is paused"):
        PluginAppBackwardsInvocation.invoke_app(
            app_id="app-1",
            user_id="",
            tenant_id="tenant-1",
            conversation_id=None,
            query="hello",
            stream=False,
            inputs={},
            files=[],
            session=MagicMock(),
            execution_driver=MagicMock(),
            end_users=end_users,
        )

    end_users.get_or_create_end_user.assert_not_called()


def test_mcp_streamable_http_reraises_suspension_check_error(mocker: MockerFixture) -> None:
    from core.mcp import types as mcp_types
    from core.mcp.server import streamable_http

    mocker.patch.object(
        streamable_http,
        "handle_call_tool",
        side_effect=AppDeploymentSuspensionCheckError("enterprise down"),
    )
    call_req = mcp_types.ClientRequest(
        mcp_types.CallToolRequest(
            method="tools/call",
            params=mcp_types.CallToolRequestParams(name="demo", arguments={}),
        )
    )

    with pytest.raises(AppDeploymentSuspensionCheckError, match="enterprise down"):
        streamable_http.handle_mcp_request(
            app=SimpleNamespace(id="app-1", tenant_id="tenant-1"),
            request=call_req,
            user_input_form=[],
            mcp_server=SimpleNamespace(),
            end_user=SimpleNamespace(),
            session=MagicMock(),
            request_id=1,
        )
