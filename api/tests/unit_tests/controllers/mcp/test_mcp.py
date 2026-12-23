"""Unit tests for controllers.mcp.mcp endpoints."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from inspect import unwrap
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from flask import Flask, Response
from flask.testing import FlaskClient
from pydantic import ValidationError
from pytest_mock import MockerFixture
from sqlalchemy import inspect, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

import controllers.mcp.mcp as module
from controllers import mcp as mcp_controller
from enums import DeploymentEdition
from models.engine import db
from models.enums import AppStatus, EndUserType
from models.model import App, AppMCPServer, AppModelConfig, EndUser, IconType
from models.workflow import Workflow, WorkflowType
from tests.helpers.unit.model_factories import make_end_user


@pytest.fixture
def app(sqlite_engine: Engine) -> Iterator[Flask]:
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=str(sqlite_engine.url))
    db.init_app(app)

    with app.app_context():
        yield app
        db.session.remove()
        db.engine.dispose()


class FakeMCPRequestNamespace:
    def __init__(self) -> None:
        self.payload: module.MCPRequestPayloadInput | None = None


_fake_mcp_namespace = FakeMCPRequestNamespace()


@pytest.fixture(autouse=True)
def reset_fake_mcp_namespace() -> None:
    _fake_mcp_namespace.payload = None


@pytest.fixture
def flask_req_ctx(app: Flask) -> Iterator[None]:
    with app.test_request_context("/"):
        yield


def fake_payload(data: module.MCPRequestPayloadInput) -> None:
    _fake_mcp_namespace.payload = data


_TENANT_ID = str(uuid4())
_APP_ID = str(uuid4())
_SERVER_ID = str(uuid4())


def _server(status: module.AppMCPServerStatus | str) -> AppMCPServer:
    server = AppMCPServer(
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        name="Test server",
        description="Test server",
        server_code="server-1",
        status=status,
        parameters="{}",
    )
    server.id = _SERVER_ID
    return server


def _app(
    mode: module.AppMode,
    *,
    workflow_variables: list[dict[str, object]] | None = None,
    with_model_config: bool = False,
) -> App:
    app = App(
        id=_APP_ID,
        tenant_id=_TENANT_ID,
        name="test_app",
        description="",
        mode=mode,
        icon_type=IconType.EMOJI,
        icon="robot",
        icon_background="#ffffff",
        enable_site=False,
        enable_api=False,
        api_rpm=0,
        api_rph=0,
        is_demo=False,
        is_public=False,
        is_universal=False,
        max_active_requests=None,
        use_icon_as_answer_icon=False,
    )
    if workflow_variables is not None:
        workflow = Workflow.new(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            type=WorkflowType.WORKFLOW,
            version=Workflow.VERSION_DRAFT,
            graph=json.dumps({"nodes": [{"id": "start", "data": {"type": "start", "variables": workflow_variables}}]}),
            features="{}",
            created_by="user-1",
            environment_variables=[],
            conversation_variables=[],
            rag_pipeline_variables=[],
        )
        db.session.add(workflow)
        db.session.commit()
        app.workflow_id = workflow.id
    if with_model_config:
        config = AppModelConfig(app_id=_APP_ID)
        config.user_input_form = "[]"
        db.session.add(config)
        db.session.commit()
        app.app_model_config_id = config.id
    return app


def _end_user() -> EndUser:
    return make_end_user(
        end_user_id=str(uuid4()),
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        end_user_type=EndUserType.MCP,
        session_id=_SERVER_ID,
    )


def _no_response_handler(
    _session: Session,
    _app: App,
    _request: module.mcp_types.ClientRequest,
    _user_input_form: list[module.VariableEntity],
    _mcp_server: AppMCPServer,
    _end_user: EndUser | None,
    _request_id: int | str,
    _protocol_version: str,
) -> None:
    return None


def _tracking_request_handler(seen_versions: list[str]) -> module.MCPRequestHandler:
    def handler(
        session: Session,
        app: App,
        request: module.mcp_types.ClientRequest,
        user_input_form: list[module.VariableEntity],
        mcp_server: AppMCPServer,
        end_user: EndUser | None,
        request_id: int | str,
        protocol_version: str,
    ) -> module.mcp_types.JSONRPCResponse | module.mcp_types.JSONRPCError:
        seen_versions.append(protocol_version)
        return module.handle_mcp_request(
            session, app, request, user_input_form, mcp_server, end_user, request_id, protocol_version
        )

    return handler


@pytest.mark.usefixtures("flask_req_ctx")
class TestMCPAppApi:
    def test_success_request(self) -> None:
        fake_payload(
            {
                "jsonrpc": "2.0",
                "method": "initialize",
                "id": 1,
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "test-client", "version": "1.0"},
                },
            }
        )

        server = _server(module.AppMCPServerStatus.ACTIVE)
        app = _app(module.AppMode.ADVANCED_CHAT, workflow_variables=[])
        db.session.add_all([server, app])
        db.session.commit()

        api = module.MCPAppApi(
            request_namespace=_fake_mcp_namespace,
            request_handler=module.handle_mcp_request,
        )
        post_fn = unwrap(api.post)
        response = post_fn("server-1")

        assert isinstance(response, Response)
        assert response.status_code == 200
        response_payload = module.MCPJSONRPCResponse.model_validate(response.get_json()).root
        assert isinstance(response_payload, module.mcp_types.JSONRPCResponse)
        initialize_result = module.mcp_types.InitializeResult.model_validate(response_payload.result)
        assert initialize_result.protocolVersion == "2024-11-05"

    def test_notification_initialized(self) -> None:
        fake_payload(
            {
                "jsonrpc": "2.0",
                "method": "notifications/initialized",
                "params": {},
            }
        )

        server = _server(module.AppMCPServerStatus.ACTIVE)
        app = _app(module.AppMode.ADVANCED_CHAT, workflow_variables=[])
        db.session.add_all([server, app])
        db.session.commit()

        api = module.MCPAppApi(request_namespace=_fake_mcp_namespace)

        post_fn = unwrap(api.post)
        response = post_fn("server-1")

        assert response.status_code == 202

    def test_invalid_notification_method(self) -> None:
        fake_payload(
            {
                "jsonrpc": "2.0",
                "method": "notifications/invalid",
                "params": {},
            }
        )

        server = _server(module.AppMCPServerStatus.ACTIVE)
        app = _app(module.AppMode.ADVANCED_CHAT, workflow_variables=[])
        db.session.add_all([server, app])
        db.session.commit()

        api = module.MCPAppApi(request_namespace=_fake_mcp_namespace)

        post_fn = unwrap(api.post)

        response = post_fn("server-1")
        assert response.status_code == 202
        assert response.data == b""

    def test_inactive_server(self) -> None:
        fake_payload(
            {
                "jsonrpc": "2.0",
                "method": "ping",
                "id": 1,
                "params": {},
            }
        )

        server = _server("inactive")
        app = _app(module.AppMode.ADVANCED_CHAT, workflow_variables=[])
        db.session.add_all([server, app])
        db.session.commit()

        api = module.MCPAppApi(request_namespace=_fake_mcp_namespace)

        post_fn = unwrap(api.post)

        response = post_fn("server-1")
        assert response.status_code == 404
        assert response.get_json()["error"]["message"] == "Server Not Found"

    def test_invalid_payload(self) -> None:
        fake_payload({})

        server = _server(module.AppMCPServerStatus.ACTIVE)
        app = _app(module.AppMode.WORKFLOW)
        db.session.add_all([server, app])
        db.session.commit()

        api = module.MCPAppApi(
            request_namespace=_fake_mcp_namespace,
            session_maker=sessionmaker(bind=db.engine),
        )
        post_fn = unwrap(api.post)

        with pytest.raises(ValidationError):
            post_fn("server-1")

    def test_unknown_method_without_request_id_is_ignored(self) -> None:
        fake_payload(
            {
                "jsonrpc": "2.0",
                "method": "test",
                "params": {},
            }
        )

        server = _server(module.AppMCPServerStatus.ACTIVE)
        app = _app(module.AppMode.WORKFLOW, workflow_variables=[])
        db.session.add_all([server, app])
        db.session.commit()

        api = module.MCPAppApi(
            request_namespace=_fake_mcp_namespace,
            session_maker=sessionmaker(bind=db.engine),
        )
        post_fn = unwrap(api.post)

        response = post_fn("server-1")
        assert response.status_code == 202
        assert response.data == b""

    def test_server_not_found(self, mocker: MockerFixture) -> None:
        """Test when MCP server doesn't exist"""
        fake_payload(
            {
                "jsonrpc": "2.0",
                "method": "initialize",
                "id": 1,
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "test-client", "version": "1.0"},
                },
            }
        )

        api = module.MCPAppApi(request_namespace=_fake_mcp_namespace)
        mocker.patch.object(api, "_get_mcp_server_and_app", side_effect=module.MCPServerNotFoundError())

        post_fn = unwrap(api.post)

        response = post_fn("server-1")
        assert response.status_code == 404
        assert response.get_json()["error"]["message"] == "Server Not Found"

    def test_app_not_found(self, mocker: MockerFixture) -> None:
        """Test when app associated with server doesn't exist"""
        fake_payload(
            {
                "jsonrpc": "2.0",
                "method": "initialize",
                "id": 1,
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "test-client", "version": "1.0"},
                },
            }
        )

        api = module.MCPAppApi(request_namespace=_fake_mcp_namespace)
        mocker.patch.object(api, "_get_mcp_server_and_app", side_effect=module.MCPServerNotFoundError())

        post_fn = unwrap(api.post)

        response = post_fn("server-1")
        assert response.status_code == 404
        assert response.get_json()["error"]["message"] == "Server Not Found"

    def test_app_unavailable_no_workflow(self) -> None:
        """Test when app has no workflow (ADVANCED_CHAT mode)"""
        fake_payload(
            {
                "jsonrpc": "2.0",
                "method": "initialize",
                "id": 1,
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "test-client", "version": "1.0"},
                },
            }
        )

        server = _server(module.AppMCPServerStatus.ACTIVE)
        app = _app(module.AppMode.ADVANCED_CHAT)

        api = module.MCPAppApi(request_namespace=_fake_mcp_namespace)
        api._get_mcp_server_and_app = MagicMock(return_value=(server, app))  # pyrefly: ignore[method-assign] - test double.

        post_fn = unwrap(api.post)

        with pytest.raises(module.MCPRequestError) as exc_info:
            post_fn("server-1")
        assert "App is unavailable" in str(exc_info.value)

    def test_app_unavailable_no_model_config(self) -> None:
        """Test when app has no model config (chat mode)"""
        fake_payload(
            {
                "jsonrpc": "2.0",
                "method": "initialize",
                "id": 1,
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "test-client", "version": "1.0"},
                },
            }
        )

        server = _server(module.AppMCPServerStatus.ACTIVE)
        app = _app(module.AppMode.CHAT)

        api = module.MCPAppApi(request_namespace=_fake_mcp_namespace)
        api._get_mcp_server_and_app = MagicMock(return_value=(server, app))  # pyrefly: ignore[method-assign] - test double.

        post_fn = unwrap(api.post)

        with pytest.raises(module.MCPRequestError) as exc_info:
            post_fn("server-1")
        assert "App is unavailable" in str(exc_info.value)

    def test_mcp_request_no_response(self) -> None:
        """Test when handle_mcp_request returns None"""
        fake_payload(
            {
                "jsonrpc": "2.0",
                "method": "initialize",
                "id": 1,
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "test-client", "version": "1.0"},
                },
            }
        )

        server = _server(module.AppMCPServerStatus.ACTIVE)
        app = _app(module.AppMode.ADVANCED_CHAT, workflow_variables=[])

        api = module.MCPAppApi(
            request_namespace=_fake_mcp_namespace,
            request_handler=_no_response_handler,
        )
        api._get_mcp_server_and_app = MagicMock(return_value=(server, app))  # pyrefly: ignore[method-assign] - test double.

        post_fn = unwrap(api.post)

        with pytest.raises(module.MCPRequestError) as exc_info:
            post_fn("server-1")
        assert "No response generated" in str(exc_info.value)

    def test_workflow_mode_with_user_input_form(self) -> None:
        """Test WORKFLOW mode app with user input form"""
        fake_payload(
            {
                "jsonrpc": "2.0",
                "method": "initialize",
                "id": 1,
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "test-client", "version": "1.0"},
                },
            }
        )

        server = _server(module.AppMCPServerStatus.ACTIVE)
        app = _app(
            module.AppMode.WORKFLOW,
            workflow_variables=[{"type": "text-input", "variable": "test_var", "label": "Test", "required": False}],
        )

        api = module.MCPAppApi(request_namespace=_fake_mcp_namespace)
        api._get_mcp_server_and_app = MagicMock(return_value=(server, app))  # pyrefly: ignore[method-assign] - test double.

        post_fn = unwrap(api.post)
        response = post_fn("server-1")
        assert isinstance(response, Response)

    def test_chat_mode_with_model_config(self) -> None:
        """Test CHAT mode app with model config"""
        fake_payload(
            {
                "jsonrpc": "2.0",
                "method": "initialize",
                "id": 1,
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "test-client", "version": "1.0"},
                },
            }
        )

        server = _server(module.AppMCPServerStatus.ACTIVE)
        app = _app(module.AppMode.CHAT, with_model_config=True)

        api = module.MCPAppApi(request_namespace=_fake_mcp_namespace)
        api._get_mcp_server_and_app = MagicMock(return_value=(server, app))  # pyrefly: ignore[method-assign] - test double.

        post_fn = unwrap(api.post)
        response = post_fn("server-1")
        assert isinstance(response, Response)

    def test_invalid_mcp_request_format(self) -> None:
        """Test invalid MCP request that doesn't match any type"""
        fake_payload(
            {
                "jsonrpc": "2.0",
                "method": "invalid_method_xyz",
                "id": 1,
                "params": {},
            }
        )

        server = _server(module.AppMCPServerStatus.ACTIVE)
        app = _app(module.AppMode.ADVANCED_CHAT, workflow_variables=[])

        api = module.MCPAppApi(request_namespace=_fake_mcp_namespace)
        api._get_mcp_server_and_app = MagicMock(return_value=(server, app))  # pyrefly: ignore[method-assign] - test double.

        post_fn = unwrap(api.post)

        response = post_fn("server-1")
        assert response.status_code == 400
        assert response.get_json() == {
            "jsonrpc": "2.0",
            "id": 1,
            "error": {"code": module.mcp_types.METHOD_NOT_FOUND, "message": "Method not found"},
        }

    def test_validate_server_status_active(self) -> None:
        """Test successful server status validation"""
        api = module.MCPAppApi(request_namespace=_fake_mcp_namespace)
        server = _server(module.AppMCPServerStatus.ACTIVE)

        # Should not raise an exception
        api._validate_server_status(server)

    def test_convert_user_input_form_empty(self) -> None:
        """Test converting empty user input form"""
        api = module.MCPAppApi(request_namespace=_fake_mcp_namespace)
        result = api._convert_user_input_form([])
        assert result == []

    def test_invalid_user_input_form_validation(self) -> None:
        """Test invalid user input form that fails validation"""
        fake_payload(
            {
                "jsonrpc": "2.0",
                "method": "initialize",
                "id": 1,
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "test-client", "version": "1.0"},
                },
            }
        )

        server = _server(module.AppMCPServerStatus.ACTIVE)
        app = _app(
            module.AppMode.WORKFLOW,
            workflow_variables=[{"type": "invalid-type", "variable": "test_var"}],
        )

        api = module.MCPAppApi(request_namespace=_fake_mcp_namespace)
        api._get_mcp_server_and_app = MagicMock(return_value=(server, app))  # pyrefly: ignore[method-assign] - test double.

        post_fn = unwrap(api.post)

        with pytest.raises(module.MCPRequestError) as exc_info:
            post_fn("server-1")
        assert "Invalid user_input_form" in str(exc_info.value)


_UNSUPPORTED_VERSION = "1999-01-01"


def _initialize_payload(protocol_version: str = "2024-11-05") -> module.MCPRequestPayloadInput:
    return {
        "jsonrpc": "2.0",
        "method": "initialize",
        "id": 1,
        "params": {
            "protocolVersion": protocol_version,
            "capabilities": {},
            "clientInfo": {"name": "test-client", "version": "1.0"},
        },
    }


def _tools_list_payload(request_id: int | None = 1) -> module.MCPRequestPayloadInput:
    payload: module.MCPRequestPayloadInput = {"jsonrpc": "2.0", "method": "tools/list", "params": {}}
    if request_id is not None:
        payload["id"] = request_id
    return payload


def _tools_call_payload() -> module.MCPRequestPayloadInput:
    return {
        "jsonrpc": "2.0",
        "method": "tools/call",
        "id": 1,
        "params": {"name": "test_app", "arguments": {"query": "test question"}},
    }


def test_execution_reloads_attached_orm_objects_after_identity_preflight(
    app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_model = _app(module.AppMode.CHAT, with_model_config=True)
    server = _server(module.AppMCPServerStatus.ACTIVE)
    db.session.add_all([app_model, server])
    db.session.commit()
    api = module.MCPAppApi(request_namespace=_fake_mcp_namespace)
    lookup = api._get_mcp_server_and_app
    snapshots: list[tuple[module.AppMCPServer, module.App]] = []

    def observe_lookup(code: str, session: Session) -> tuple[module.AppMCPServer, module.App]:
        pair = lookup(code, session)
        snapshots.append(pair)
        return pair

    def process(
        _mcp_request: module.mcp_types.ClientRequest | module.mcp_types.ClientNotification,
        _request_id: int | str | None,
        fresh_app: module.App,
        fresh_server: module.AppMCPServer,
        _form: list[module.VariableEntity],
        session: Session,
        _protocol: str,
    ) -> Response:
        old_server, old_app = snapshots[0]
        assert inspect(old_server).detached
        assert inspect(old_app).detached
        assert fresh_server is not old_server
        assert fresh_app is not old_app
        assert inspect(fresh_server).session is session
        assert inspect(fresh_app).session is session
        return Response("ok")

    monkeypatch.setattr(api, "_get_mcp_server_and_app", observe_lookup)
    monkeypatch.setattr(api, "_process_mcp_message", process)
    fake_payload({"jsonrpc": "2.0", "method": "ping", "id": 1})
    with app.test_request_context("/"):
        response = api.post("server-1")
    assert response.status_code == 200
    assert len(snapshots) == 2


@pytest.mark.parametrize("phase", ["preflight", "dispatch", "generation"])
def test_disabled_app_is_indistinguishable_from_missing_before_mcp_dispatch(
    app: Flask, monkeypatch: pytest.MonkeyPatch, phase: str
) -> None:
    target = _app(module.AppMode.CHAT, with_model_config=True)
    target.status = AppStatus.DISABLED if phase == "preflight" else AppStatus.NORMAL
    db.session.add_all([target, _server(module.AppMCPServerStatus.ACTIVE)])
    db.session.commit()
    api = module.MCPAppApi(request_namespace=_fake_mcp_namespace)
    parse = api._parse_mcp_request

    def parse_and_disable(
        payload: dict[str, object],
    ) -> module.mcp_types.ClientRequest | module.mcp_types.ClientNotification:
        target.status = AppStatus.DISABLED
        db.session.commit()
        return parse(payload)

    if phase == "dispatch":
        monkeypatch.setattr(api, "_parse_mcp_request", parse_and_disable)
    if phase == "generation":

        def reject_generation(*_args: object) -> None:
            raise module.AppExecutionUnavailableError("App unavailable")

        monkeypatch.setattr(module, "handle_call_tool", reject_generation)
    else:
        monkeypatch.setattr(api, "_process_mcp_message", lambda *_: pytest.fail("Disabled app reached MCP dispatch"))
    payload = _tools_call_payload()
    fake_payload(payload)
    with app.test_request_context("/", method="POST", json=payload):
        missing = api.post("unknown-server")
    with app.test_request_context("/", method="POST", json=payload):
        denied = api.post("server-1")
        assert denied.status_code == missing.status_code == 404
        assert denied.get_json() == missing.get_json()


@pytest.mark.usefixtures("app")
def test_identity_query_does_not_accept_a_server_bound_to_another_tenants_app() -> None:
    app_model = _app(module.AppMode.CHAT)
    server = _server(module.AppMCPServerStatus.ACTIVE)
    server.tenant_id = str(uuid4())
    db.session.add_all([app_model, server])
    db.session.commit()
    with sessionmaker(db.engine).begin() as session:
        with pytest.raises(module.MCPServerNotFoundError):
            module.MCPAppApi(request_namespace=_fake_mcp_namespace)._get_mcp_server_and_app("server-1", session)


class TestMCPProtocolVersionNegotiationApi:
    """MCP protocol version negotiation exercised through the HTTP controller layer.

    Covers the MCP-Protocol-Version header contract (resolution, rejection, threading)
    and the serialized JSON responses seen by modern (2025-06-18) vs legacy (2024-11-05)
    clients, including the back-compat guarantee that legacy responses carry none of the
    structured-output fields.
    """

    def _make_api(self, request_handler: module.MCPRequestHandler | None = None) -> module.MCPAppApi:
        server = _server(module.AppMCPServerStatus.ACTIVE)
        app = _app(module.AppMode.CHAT, with_model_config=True)
        api = module.MCPAppApi(
            request_namespace=_fake_mcp_namespace,
            request_handler=request_handler,
        )
        api._get_mcp_server_and_app = MagicMock(return_value=(server, app))  # pyrefly: ignore[method-assign] - test double.
        api._retrieve_end_user = MagicMock(return_value=_end_user())  # pyrefly: ignore[method-assign] - test double.
        return api

    def _post(
        self,
        flask_app: Flask,
        api: module.MCPAppApi,
        payload: module.MCPRequestPayloadInput,
        headers: dict[str, str] | None = None,
    ) -> Response:
        fake_payload(payload)
        post_fn = unwrap(api.post)
        with flask_app.test_request_context(headers=headers):
            return post_fn("server-1")

    @pytest.mark.parametrize("version", sorted(module.mcp_types.SERVER_SUPPORTED_PROTOCOL_VERSIONS))
    def test_initialize_echoes_supported_body_version(self, app: Flask, version: str) -> None:
        """Initialize echoes every supported client-requested version back unchanged."""
        api = self._make_api()

        response = self._post(app, api, _initialize_payload(version))

        body = response.get_json()
        assert body["result"]["protocolVersion"] == version

    def test_initialize_falls_back_for_unsupported_body_version(self, app: Flask) -> None:
        """An unsupported requested version falls back to the server latest."""
        api = self._make_api()

        response = self._post(app, api, _initialize_payload(_UNSUPPORTED_VERSION))

        body = response.get_json()
        assert body["result"]["protocolVersion"] == module.mcp_types.SERVER_LATEST_PROTOCOL_VERSION

    def test_initialize_ignores_unsupported_header(self, app: Flask) -> None:
        """Initialize negotiates via the request body, so its header is never rejected."""
        api = self._make_api()

        response = self._post(
            app,
            api,
            _initialize_payload("2024-11-05"),
            headers={"MCP-Protocol-Version": _UNSUPPORTED_VERSION},
        )

        body = response.get_json()
        assert "error" not in body
        assert body["result"]["protocolVersion"] == "2024-11-05"

    @pytest.mark.parametrize("request_id", [5, None])
    def test_unsupported_header_returns_invalid_request_error(self, app: Flask, request_id: int | None) -> None:
        """An unsupported header gets a JSON-RPC error echoing the request id (missing id -> null)."""
        seen_versions: list[str] = []
        api = self._make_api(request_handler=_tracking_request_handler(seen_versions))

        response = self._post(
            app,
            api,
            _tools_list_payload(request_id=request_id),
            headers={"MCP-Protocol-Version": _UNSUPPORTED_VERSION},
        )

        body = response.get_json()
        assert response.status_code == 200
        assert body["jsonrpc"] == "2.0"
        assert body["id"] == request_id
        assert body["error"]["code"] == module.mcp_types.INVALID_REQUEST
        assert _UNSUPPORTED_VERSION in body["error"]["message"]
        assert seen_versions == []

    def test_notification_with_unsupported_header_is_accepted(self, app: Flask) -> None:
        """A notification is accepted (202, no body) even with an unsupported header."""
        api = self._make_api()

        response = self._post(
            app,
            api,
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
            headers={"MCP-Protocol-Version": _UNSUPPORTED_VERSION},
        )

        assert response.status_code == 202

    @pytest.mark.parametrize("version", sorted(module.mcp_types.SERVER_SUPPORTED_PROTOCOL_VERSIONS))
    def test_supported_header_is_threaded_to_handler(self, app: Flask, version: str) -> None:
        """Every supported header value is passed through to handle_mcp_request."""
        seen_versions: list[str] = []
        api = self._make_api(request_handler=_tracking_request_handler(seen_versions))

        self._post(
            app,
            api,
            _tools_list_payload(),
            headers={"MCP-Protocol-Version": version},
        )

        assert seen_versions == [version]

    def test_absent_header_defaults_to_back_compat_version(self, app: Flask) -> None:
        """An absent header resolves to the spec's default version (2025-03-26)."""
        seen_versions: list[str] = []
        api = self._make_api(request_handler=_tracking_request_handler(seen_versions))

        self._post(app, api, _tools_list_payload())

        assert seen_versions == [module.mcp_types.DEFAULT_NEGOTIATED_VERSION]

    def test_tools_list_json_advertises_structured_output_for_modern_client(self, app: Flask) -> None:
        """A 2025-06-18 client sees outputSchema and title in the serialized tool JSON."""
        api = self._make_api()

        response = self._post(
            app,
            api,
            _tools_list_payload(),
            headers={"MCP-Protocol-Version": "2025-06-18"},
        )

        tool = response.get_json()["result"]["tools"][0]
        assert tool["outputSchema"] == {"type": "object"}
        assert tool["title"] == "test_app"

    def test_tools_list_json_unchanged_for_legacy_client(self, app: Flask) -> None:
        """A 2024-11-05 client sees exactly the pre-upgrade tool JSON keys."""
        api = self._make_api()

        response = self._post(
            app,
            api,
            _tools_list_payload(),
            headers={"MCP-Protocol-Version": "2024-11-05"},
        )

        tool = response.get_json()["result"]["tools"][0]
        assert set(tool) == {"name", "description", "inputSchema"}

    @patch("extensions.ext_application_services.application_services")
    def test_tools_call_json_includes_structured_content_for_modern_client(
        self, application_services: MagicMock, app: Flask
    ) -> None:
        """A 2025-06-18 client receives structuredContent alongside the text content."""
        api = self._make_api()
        application_services.return_value.app_generation.generate.return_value = {"answer": "test answer"}

        response = self._post(
            app,
            api,
            _tools_call_payload(),
            headers={"MCP-Protocol-Version": "2025-06-18"},
        )

        result = response.get_json()["result"]
        assert result["structuredContent"] == {"answer": "test answer"}
        assert result["content"][0]["text"] == "test answer"

    @patch("extensions.ext_application_services.application_services")
    def test_tools_call_json_omits_structured_content_for_legacy_client(
        self, application_services: MagicMock, app: Flask
    ) -> None:
        """A 2024-11-05 client receives the pre-upgrade tools/call JSON without structuredContent."""
        api = self._make_api()
        application_services.return_value.app_generation.generate.return_value = {"answer": "test answer"}

        response = self._post(
            app,
            api,
            _tools_call_payload(),
            headers={"MCP-Protocol-Version": "2024-11-05"},
        )

        result = response.get_json()["result"]
        assert "structuredContent" not in result
        assert result["content"][0]["text"] == "test answer"


class TestForwardedMCPIdentity:
    @pytest.fixture
    def client(self, app: Flask, monkeypatch: pytest.MonkeyPatch) -> FlaskClient:
        db.session.add_all(
            [_app(module.AppMode.CHAT, with_model_config=True), _server(module.AppMCPServerStatus.ACTIVE)]
        )
        db.session.commit()
        monkeypatch.setattr(module, "mcp_ns", mcp_controller.mcp_ns)
        app.register_blueprint(mcp_controller.bp)
        return app.test_client()

    @pytest.fixture(autouse=True)
    def enterprise_edition(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)

    @pytest.fixture
    def headers(self) -> dict[str, str]:
        return {module.FORWARDED_IDENTITY_HEADER: "id.token.jwt"}

    @patch("extensions.ext_application_services.application_services")
    def test_runs_as_verified_user(
        self, application_services: MagicMock, client: FlaskClient, headers: dict[str, str]
    ) -> None:
        run_as: list[str] = []

        def generate(**kwargs: object) -> dict[str, str]:
            run_as.append(kwargs["user"].id)  # pyrefly: ignore[missing-attribute] - generated app user.
            return {"answer": "ok"}

        application_services.return_value.app_generation.generate.side_effect = generate
        with patch.object(
            module.EnterpriseService, "verify_mcp_identity_token", return_value="alice@example.com"
        ) as verify:
            for _ in range(2):
                response = client.post("/mcp/server/server-1/mcp", json=_tools_call_payload(), headers=headers)
                assert response.get_json()["result"]["content"][0]["text"] == "ok"

        verify.assert_called_with("id.token.jwt", _APP_ID)
        users = db.session.scalars(select(EndUser)).all()
        assert len(users) == 1
        user = users[0]
        assert run_as == [user.id, user.id]
        assert (user.tenant_id, user.app_id, user.type) == (_TENANT_ID, _APP_ID, EndUserType.MCP)
        assert user.session_id == user.name == "alice@example.com"

    @patch("extensions.ext_application_services.application_services")
    def test_rejected_identity_does_not_run_tool(
        self, application_services: MagicMock, client: FlaskClient, headers: dict[str, str]
    ) -> None:
        payload = _tools_call_payload()
        with patch.object(
            module.EnterpriseService,
            "verify_mcp_identity_token",
            side_effect=module.MCPTokenError("forwarded identity token is invalid or expired"),
        ):
            response = client.post("/mcp/server/server-1/mcp", json=payload, headers=headers)

        body = response.get_json()
        assert body["id"] == payload["id"]
        assert body["error"]["code"] == module.mcp_types.INVALID_REQUEST
        assert "forwarded identity token is invalid or expired" in body["error"]["message"]
        application_services.return_value.app_generation.generate.assert_not_called()
        assert db.session.scalars(select(EndUser)).all() == []

    @pytest.mark.parametrize("headers", [{}, {module.FORWARDED_IDENTITY_HEADER: ""}])
    @patch("extensions.ext_application_services.application_services")
    def test_absent_or_empty_identity_uses_shared_end_user(
        self, application_services: MagicMock, client: FlaskClient, headers: dict[str, str]
    ) -> None:
        url = "/mcp/server/server-1/mcp"
        client.post(url, json=_initialize_payload())
        application_services.return_value.app_generation.generate.side_effect = lambda **kwargs: {
            "answer": kwargs["user"].session_id
        }

        with patch.object(module.EnterpriseService, "verify_mcp_identity_token") as verify:
            response = client.post(url, json=_tools_call_payload(), headers=headers)

        assert response.get_json()["result"]["content"][0]["text"] == _SERVER_ID
        verify.assert_not_called()

    def test_only_tool_calls_verify_identity(self, client: FlaskClient, headers: dict[str, str]) -> None:
        with patch.object(module.EnterpriseService, "verify_mcp_identity_token") as verify:
            for payload in (_initialize_payload(), _tools_list_payload()):
                response = client.post("/mcp/server/server-1/mcp", json=payload, headers=headers)
                assert "result" in response.get_json()
        verify.assert_not_called()

    @patch("extensions.ext_application_services.application_services")
    def test_community_edition_ignores_forwarded_identity(
        self,
        application_services: MagicMock,
        client: FlaskClient,
        headers: dict[str, str],
        config_overrides: Callable[..., None],
    ) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
        run_as: list[str] = []

        def generate(**kwargs: object) -> dict[str, str]:
            run_as.append(kwargs["user"].session_id)  # pyrefly: ignore[missing-attribute] - generated app user.
            return {"answer": "ok"}

        application_services.return_value.app_generation.generate.side_effect = generate
        with patch.object(module.EnterpriseService, "verify_mcp_identity_token") as verify:
            client.post("/mcp/server/server-1/mcp", json=_initialize_payload(), headers=headers)
            response = client.post("/mcp/server/server-1/mcp", json=_tools_call_payload(), headers=headers)

        assert response.get_json()["result"]["content"][0]["text"] == "ok"
        verify.assert_not_called()
        assert run_as == [_SERVER_ID]
