"""Contract tests for authenticated Agent tool invocation."""

from collections.abc import Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from http import HTTPStatus
from pathlib import Path
from unittest.mock import MagicMock, patch
from uuid import uuid4

import httpx
import pytest
from flask import Flask
from flask.testing import FlaskClient
from redis import Redis
from redis.exceptions import LockNotOwnedError, RedisError
from redis.lock import Lock
from sqlalchemy import Engine, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from adapters.agent_call_files import AgentCallFiles
from controllers.inner_api import bp as inner_api_bp
from controllers.inner_api.agent import tools as tools_module
from core.plugin.entities.plugin_daemon import CredentialType
from core.tools.__base.tool_runtime import ToolRuntime
from core.tools.entities.tool_entities import (
    ToolInvokeMessage,
    ToolProviderEntityWithPlugin,
)
from core.tools.plugin_tool.provider import PluginToolProviderController
from core.tools.tool_engine import ToolEngine
from core.tools.tool_file_manager import ToolFileManager
from core.tools.tool_manager import ToolManager
from enums import DeploymentEdition
from extensions.application_services.agent import build_agent_tool_inner_service
from extensions.application_services.tools import resolve_tool_credentials
from extensions.ext_application_services import build_application_services
from extensions.ext_redis import RedisClientWrapper
from extensions.ext_storage import storage
from extensions.storage.opendal_storage import OpenDALStorage
from models.model import App, AppMode
from models.tools import BuiltinToolProvider, ToolFile
from repositories.app_definition_query_repository import AppDefinitionQueryRepository
from repositories.credentials.query_repository import CredentialQueryRepository
from repositories.file.tool_file_repository import ToolFileRepository
from services.agent.tool_inner_service import AgentToolInnerService
from services.credentials.refresh import CredentialRefreshUnavailableError
from services.credentials.tool_runtime import (
    RefreshedToolCredential,
    ToolCredentialRefreshError,
)
from services.credentials.tool_runtime_adapters import ProviderToolCredentialRuntime
from services.entities.agent_tool_inner import AgentToolInvokeRequest
from services.errors.agent_inner import (
    AgentToolCredentialInvalidError,
    AgentToolDeclarationNotFoundError,
    AgentToolInvocationFailedError,
    AgentToolParametersInvalidError,
    AgentToolUnexpectedError,
)
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_app
from tests.unit_tests.controllers.inner_api.agent.test_calls import _Transport
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import (
    make_knowledge_retriever,
)

pytest_plugins = ("tests.unit_tests.controllers.inner_api.agent.test_calls",)

_ROUTE = "/inner/api/agent/tools/invoke"


@dataclass(frozen=True, slots=True)
class _ApplicationServicesStub:
    agent_tools: AgentToolInnerService
    agent_call_files: AgentCallFiles


def _headers(api_key: str | None = "inner-key") -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if api_key is not None:
        headers["X-Inner-Api-Key"] = api_key
    return headers


def _payload(*, provider_type: str = "plugin", credential_id: str | None = "credential-1") -> dict[str, object]:
    return {
        "caller": {
            "tenant_id": "tenant-1",
            "user_id": "user-1",
            "user_from": "account",
            "app_id": "app-1",
            "invoke_from": "service-api",
            "conversation_id": "conversation-1",
            "workflow_id": "workflow-1",
            "workflow_run_id": "workflow-run-1",
            "node_id": "node-1",
            "node_execution_id": "node-exec-1",
            "agent_id": "agent-1",
            "agent_config_version_id": "snapshot-1",
        },
        "tool": {
            "provider_type": provider_type,
            "provider_id": "langgenius/search/search",
            "tool_name": "search",
            "credential_id": credential_id,
            "tool_parameters": {"query": "dify"},
            "runtime_parameters": {"region": "us"},
        },
    }


@contextmanager
def _agent_inner_auth() -> Generator[None]:
    with (
        config_overrides_context(PLUGIN_DAEMON_KEY="plugin-daemon-key", INNER_API_KEY_FOR_PLUGIN="inner-key"),
    ):
        yield


class _ToolExecution:
    """Retain real messages and replace only the external tool execution capability."""

    def __init__(self, pool: QueuePool) -> None:
        self.pool = pool
        self.calls: list[AgentToolInvokeRequest] = []
        self.finished = 0
        self.error: Exception | None = None
        self.messages = [
            ToolInvokeMessage(
                type=ToolInvokeMessage.MessageType.TEXT,
                message=ToolInvokeMessage.TextMessage(text="ok"),
            )
        ]

    @contextmanager
    def invoke(self, request: AgentToolInvokeRequest) -> Generator[list[ToolInvokeMessage]]:
        """Record invocation with no App admission session held and yield real tool messages."""
        assert self.pool.checkedout() == 0
        self.calls.append(request)
        try:
            if self.error is not None:
                raise self.error
            yield self.messages
        finally:
            self.finished += 1


@dataclass(frozen=True)
class _Harness:
    client: FlaskClient
    execution: _ToolExecution


def _flask_app(
    *,
    sqlite_session_factory: sessionmaker[Session],
    redis: RedisClientWrapper,
    service: AgentToolInnerService,
) -> Flask:
    """Compose the application graph with the test's selected tool service and register its real route."""
    app = Flask(__name__)
    app.config.update(TESTING=True, RESTX_ERROR_404_HELP=False)
    app.extensions["application_services"] = replace(
        build_application_services(
            database_client=sqlite_session_factory,
            deployment_edition=DeploymentEdition.COMMUNITY,
            initialization_password="",
            redis=redis,
        ),
        agent_tools=service,
    )
    app.register_blueprint(inner_api_bp)
    return app


@pytest.fixture
def harness(sqlite_session_factory: sessionmaker[Session], sqlite_engine: Engine) -> Iterator[_Harness]:
    """Seed the request's App and compose real admission, repository, and message rendering boundaries."""
    with sqlite_session_factory.begin() as session:
        session.add(make_app(app_id="app-1", tenant_id="tenant-1", mode=AppMode.AGENT_CHAT))
    with Redis() as connection, _agent_inner_auth():
        redis = RedisClientWrapper()
        redis.initialize(connection)
        assert isinstance(sqlite_engine.pool, QueuePool)
        execution = _ToolExecution(sqlite_engine.pool)
        service = AgentToolInnerService(
            get_app_identity=AppDefinitionQueryRepository(session_factory=sqlite_session_factory).get_runtime_identity,
            execute_tool=execution.invoke,
            read_tool_files=ToolFileRepository(session_factory=sqlite_session_factory).read_metadata,
            render_messages=ToolEngine.tool_response_to_str,
        )
        app = _flask_app(sqlite_session_factory=sqlite_session_factory, redis=redis, service=service)
        yield _Harness(app.test_client(), execution)


def test_post_returns_service_response(harness: _Harness) -> None:
    payload = _payload()
    response = harness.client.post(_ROUTE, json=payload, headers=_headers())

    assert response.status_code == HTTPStatus.OK
    assert response.get_json() == {
        "messages": [message.model_dump(mode="json") for message in harness.execution.messages],
        "observation": "ok",
        "metadata": {
            "provider_type": "plugin",
            "provider_id": "langgenius/search/search",
            "tool_name": "search",
        },
    }
    assert harness.execution.calls == [AgentToolInvokeRequest.model_validate(payload)]
    assert harness.execution.finished == 1


def test_post_returns_400_for_invalid_body(harness: _Harness) -> None:
    response = harness.client.post(_ROUTE, json={"caller": {}}, headers=_headers())

    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert response.get_json()["code"] == "invalid_request"
    assert not harness.execution.calls


def test_post_requires_inner_auth(harness: _Harness) -> None:
    response = harness.client.post(_ROUTE, json=_payload(), headers=_headers(api_key=None))

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert not harness.execution.calls


@pytest.mark.parametrize(
    ("field", "value", "status", "code", "message"),
    [
        (
            "app_id",
            "missing-app",
            HTTPStatus.NOT_FOUND,
            "app_not_found",
            "App not found.",
        ),
        (
            "tenant_id",
            "foreign-tenant",
            HTTPStatus.FORBIDDEN,
            "app_tenant_mismatch",
            "App does not belong to the caller tenant.",
        ),
    ],
)
def test_post_preserves_service_error_status_code_and_description(
    harness: _Harness,
    field: str,
    value: str,
    status: HTTPStatus,
    code: str,
    message: str,
) -> None:
    payload = _payload()
    caller = payload["caller"]
    assert isinstance(caller, dict)
    caller[field] = value
    response = harness.client.post(_ROUTE, json=payload, headers=_headers())

    assert response.status_code == status
    assert response.get_json() == {"code": code, "message": message, "status": status}
    assert not harness.execution.calls


@pytest.mark.parametrize(
    ("error_type", "status", "code"),
    [
        (
            AgentToolDeclarationNotFoundError,
            HTTPStatus.NOT_FOUND,
            "agent_tool_declaration_not_found",
        ),
        (
            AgentToolCredentialInvalidError,
            HTTPStatus.UNPROCESSABLE_ENTITY,
            "agent_tool_credential_invalid",
        ),
        (
            AgentToolParametersInvalidError,
            HTTPStatus.UNPROCESSABLE_ENTITY,
            "tool_parameters_invalid",
        ),
        (
            AgentToolInvocationFailedError,
            HTTPStatus.UNPROCESSABLE_ENTITY,
            "agent_tool_invoke_failed",
        ),
        (
            AgentToolUnexpectedError,
            HTTPStatus.INTERNAL_SERVER_ERROR,
            "agent_tool_invoke_unexpected_error",
        ),
    ],
)
def test_post_maps_tool_domain_errors_to_existing_http_contract(
    harness: _Harness, error_type: type[Exception], status: HTTPStatus, code: str
) -> None:
    payload = _payload()
    harness.execution.error = error_type("Tool failure detail")

    response = harness.client.post(_ROUTE, json=payload, headers=_headers())

    assert response.status_code == status
    assert response.get_json() == {
        "code": code,
        "message": "Tool failure detail",
        "status": status,
    }
    assert harness.execution.calls == [AgentToolInvokeRequest.model_validate(payload)]
    assert harness.execution.finished == 1


def test_scoped_core_tool_records_verified_producer_and_protects_legacy_access(
    transport: _Transport,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    launch = transport.launch()
    native_run_id = str(uuid4())
    with sqlite_session_factory.begin() as session:
        session.add(
            make_app(
                app_id=launch.scope.app_id,
                tenant_id=launch.scope.tenant_id,
                mode=AppMode.AGENT,
            )
        )

    services = _ApplicationServicesStub(
        agent_tools=build_agent_tool_inner_service(
            apps=AppDefinitionQueryRepository(session_factory=sqlite_session_factory),
            database_client=sqlite_session_factory,
            knowledge_retrieval=make_knowledge_retriever(),
        ),
        agent_call_files=transport.services.agent_call_files,
    )
    monkeypatch.setattr(tools_module, "application_services", lambda: services)
    monkeypatch.setattr(
        storage,
        "storage_runner",
        OpenDALStorage(scheme="fs", root=str(tmp_path)),
        raising=False,
    )

    @dataclass
    class ResolvedTool:
        runtime: ToolRuntime

    provider_url = "https://files.example.test/chart.png?token=provider-only"

    def invoke_provider(**_: object) -> Generator[ToolInvokeMessage]:
        yield ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.BLOB,
            message=ToolInvokeMessage.BlobMessage(blob=b"provider bytes"),
            meta={"mime_type": "text/plain", "filename": "report.txt"},
        )
        yield ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.IMAGE,
            message=ToolInvokeMessage.TextMessage(text=provider_url),
        )

    def fetch_provider_file(method: str, url: str) -> httpx.Response:
        assert (method, url) == ("GET", provider_url)
        return httpx.Response(200, content=b"image bytes", request=httpx.Request(method, url))

    monkeypatch.setattr(
        ToolManager,
        "get_agent_tool_runtime",
        lambda **_: ResolvedTool(ToolRuntime(tenant_id=launch.scope.tenant_id)),
    )
    monkeypatch.setattr(ToolEngine, "generic_invoke", invoke_provider)
    monkeypatch.setattr("core.tools.tool_file_manager.remote_fetcher.make_request", fetch_provider_file)

    args = _payload()
    caller = args["caller"]
    assert isinstance(caller, dict)
    caller.update(
        {
            "tenant_id": launch.scope.tenant_id,
            "app_id": launch.scope.app_id,
            "user_id": launch.scope.principal_id,
            "agent_call_authority": {
                "run_id": native_run_id,
                "capability": launch.layer.config["capability"],
            },
        }
    )
    url = "/inner/api/agent/tools/invoke"
    headers = _headers("runtime-transport-key")
    rejected = transport.client.post(
        url,
        headers=headers,
        json={**args, "caller": {**caller, "user_id": str(uuid4())}},
    )
    assert rejected.status_code == 403
    assert rejected.get_json()["code"] == "file_permission_denied"
    with sqlite_session_factory() as session:
        assert session.scalar(select(ToolFile.id).where(ToolFile.tenant_id == launch.scope.tenant_id)) is None

    accepted = transport.client.post(url, headers=headers, json=args)
    assert accepted.status_code == 200
    body = accepted.get_json()
    assert "provider-only" not in accepted.get_data(as_text=True)
    assert "dify-file-ref:" in body["observation"]
    file_ids = [message["meta"]["tool_file_id"] for message in body["messages"]]
    with sqlite_session_factory() as session:
        blob, image = [session.get_one(ToolFile, file_id) for file_id in file_ids]
    assert blob.agent_run_id == image.agent_run_id == native_run_id
    assert blob.user_id == image.user_id == launch.scope.principal_id
    assert blob.original_url is None
    assert image.original_url == "https://files.example.test"
    assert storage.load_once(blob.file_key) == b"provider bytes"
    assert storage.load_once(image.file_key) == b"image bytes"
    manager = ToolFileManager()
    assert manager.get_file_binary(blob.id) is None
    assert manager.get_file_generator_by_tool_file_id(image.id) == (None, None)

    del caller["agent_call_authority"]
    ordinary = transport.client.post(url, headers=headers, json=args)
    assert ordinary.status_code == 200
    ordinary_file_ids = [message["meta"]["tool_file_id"] for message in ordinary.get_json()["messages"]]
    with sqlite_session_factory() as session:
        assert all(session.get_one(ToolFile, file_id).agent_run_id is None for file_id in ordinary_file_ids)
    assert manager.get_file_binary(ordinary_file_ids[0]) == (
        b"provider bytes",
        "text/plain",
    )


@pytest.mark.parametrize("credential_id", [None, "1a1db43c-e9d8-4ef2-af8f-38b25424a4ad"])
@pytest.mark.parametrize("failure", ["busy", "redis", "lost", "rejected", "persist"])
def test_post_preserves_refresh_error_classification_through_real_credential_resolution(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
    monkeypatch: pytest.MonkeyPatch,
    credential_id: str | None,
    failure: str,
) -> None:
    provider_id = "langgenius/search/search"
    credential = BuiltinToolProvider(
        tenant_id="tenant-1",
        user_id="user-1",
        provider=provider_id,
        name="Search",
        credential_type=CredentialType.OAUTH2,
        encrypted_credentials="{}",
        expires_at=1,
        is_default=True,
    )
    credential.id = "1a1db43c-e9d8-4ef2-af8f-38b25424a4ad"
    sqlite_session.add_all(
        [
            App(
                id="app-1",
                tenant_id="tenant-1",
                name="Agent",
                mode=AppMode.AGENT_CHAT,
                enable_site=False,
                enable_api=False,
                max_active_requests=None,
            ),
            credential,
        ]
    )
    sqlite_session.commit()
    controller = PluginToolProviderController(
        entity=ToolProviderEntityWithPlugin.model_validate(
            {
                "identity": {
                    "author": "langgenius",
                    "name": "search",
                    "description": {"en_US": "Search"},
                    "icon": "search.svg",
                    "label": {"en_US": "Search"},
                },
                "oauth_schema": {
                    "client_schema": [],
                    "credentials_schema": [
                        {
                            "name": "access_token",
                            "type": "secret-input",
                            "label": {"en_US": "Access token"},
                        }
                    ],
                },
                "tools": [
                    {
                        "identity": {
                            "author": "langgenius",
                            "name": "search",
                            "provider": "search",
                            "label": {"en_US": "Search"},
                        },
                        "description": {"human": {"en_US": "Search"}, "llm": "Search"},
                        "parameters": [],
                    }
                ],
            }
        ),
        plugin_id="langgenius/search",
        plugin_unique_identifier="langgenius/search:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        tenant_id="tenant-1",
    )
    redis, _ = redis_transport
    monkeypatch.setattr("extensions.application_services.tools.redis_client", redis)
    monkeypatch.setattr("core.helper.provider_cache.redis_client", redis)
    monkeypatch.setattr(ToolManager, "_credential_resolver", resolve_tool_credentials)
    service = build_agent_tool_inner_service(
        apps=AppDefinitionQueryRepository(session_factory=sqlite_session_factory),
        database_client=sqlite_session_factory,
        knowledge_retrieval=make_knowledge_retriever(),
    )
    app = _flask_app(sqlite_session_factory=sqlite_session_factory, redis=redis, service=service)
    rejected = ToolCredentialRefreshError("OAuth credential was rejected. Reauthorize the provider.")

    with (
        _agent_inner_auth(),
        patch.object(ToolManager, "get_builtin_provider", return_value=controller),
        patch("core.helper.credential_utils.check_credential_policy_compliance"),
        patch.object(
            Lock,
            "acquire",
            return_value=failure != "busy",
            side_effect=RedisError("unavailable") if failure == "redis" else None,
        ),
        patch.object(
            Lock,
            "reacquire",
            side_effect=LockNotOwnedError("expired") if failure == "lost" else None,
        ),
        patch.object(Lock, "release"),
        patch.object(
            ProviderToolCredentialRuntime,
            "refresh",
            return_value=RefreshedToolCredential({"access_token": "refreshed-token"}, expires_at=2_000_000_000),
            side_effect=rejected if failure == "rejected" else None,
        ) as refresh,
        patch.object(
            ProviderToolCredentialRuntime,
            "encrypt",
            return_value='{"access_token":"encrypted"}',
        ),
        patch.object(
            CredentialQueryRepository,
            "update_tool_credential_if_unchanged",
            side_effect=OperationalError(None, None, RuntimeError("database unavailable")),
        ) as persist,
    ):
        response = app.test_client().post(
            "/inner/api/agent/tools/invoke",
            json=_payload(provider_type="builtin", credential_id=credential_id),
            headers=_headers(),
        )

    expected_status = 422 if failure == "rejected" else 503
    assert response.status_code == expected_status
    assert response.get_json() == {
        "code": "agent_tool_credential_invalid" if failure == "rejected" else "service_unavailable",
        "message": str(rejected) if failure == "rejected" else str(CredentialRefreshUnavailableError()),
        "status": expected_status,
    }
    assert refresh.call_count == (1 if failure in {"rejected", "persist"} else 0)
    assert persist.call_count == (1 if failure == "persist" else 0)
    sqlite_session.refresh(credential)
    assert credential.encrypted_credentials == "{}"
    assert credential.expires_at == 1
