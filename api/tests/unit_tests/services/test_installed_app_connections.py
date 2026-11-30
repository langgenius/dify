"""Member-scoped selection, published requirements, and secret-free execution contracts."""

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Never, TypedDict
from unittest.mock import create_autospec
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, sessionmaker

from clients.plugin.auth import PluginCredentialAuthClient
from clients.plugin.errors import PluginNotImplementedError
from constants.end_user_connections import CredentialCheckStatus
from context.connection_execution import ConnectionExecutionContext, WorkspaceConnectionScope
from core.app.layers.pause_state_persist_layer import PauseStateLayerConfig
from core.plugin.entities.oauth import OAuthSchema
from core.plugin.entities.plugin_daemon import CredentialType
from core.tools.__base.tool import Tool
from core.tools.__base.tool_runtime import ToolRuntime
from core.tools.tool_manager import ToolManager
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin, TenantAccountRole, TenantStatus
from models.enums import ConversationFromSource, ConversationStatus, InvokeFrom, PermissionEnum
from models.installed_app_connection import InstalledAppConnectionConfiguration
from models.model import App, AppMode, Conversation, InstalledApp
from models.tools import BuiltinToolProvider
from models.workflow import Workflow, WorkflowType
from repositories.credentials.query_repository import CredentialQueryRepository
from repositories.installed_app_connection_repository import SQLAlchemyInstalledConnectionRepository
from repositories.installed_app_repository import SQLAlchemyInstalledAppRepository
from services.app_definition_query_service import AppDefinitionQueryService
from services.end_user_connections.errors import (
    ConnectionCheckUnavailableError,
    ConnectionConfigurationError,
    ConnectionError,
    ConnectionIdentityError,
    ConnectionInvalidCredentialsError,
    ConnectionNotFoundError,
    ConnectionRequiredError,
    ConnectionRevisionChangedError,
)
from services.end_user_connections.selections import SaveConnectionConfigurationInput
from services.errors.conversation import ConversationNotExistsError
from services.installed_app_access_service import InstalledAppAccessService
from services.installed_app_connections import InstalledAppConnectionService, InstalledConnectionConfiguration
from services.workflow_test_credential_adapters import WorkspaceTestCredentialGateway
from services.workflow_test_credentials import BuilderScope, ResolvedTestCredential
from services.workflow_test_credentials import TestCredentialCheck as CredentialCheck
from services.workflow_test_credentials import TestCredentialRequirement as CredentialRequirement
from services.workflow_test_credentials import TestCredentialStatus as CredentialStatus
from services.workflow_test_credentials import TestCredentialUnavailableError as Unavailable
from tests.helpers.end_user_api_key import PLUGIN_UNIQUE_IDENTIFIER, plugin_provider
from tests.helpers.workflow_test_credentials import tool_node


@dataclass(slots=True)
class _CredentialGateway:
    resolve_credential: Callable[[BuilderScope, CredentialRequirement], ResolvedTestCredential]

    def resolve(self, scope: BuilderScope, requirement: CredentialRequirement) -> ResolvedTestCredential:
        """Run the test-selected credential check for the supplied scope and requirement."""
        return self.resolve_credential(scope, requirement)


class _WorkflowGraph(TypedDict):
    nodes: list[dict[str, object]]
    edges: list[dict[str, object]]


type _CheckedService = tuple[InstalledAppConnectionService, CredentialType, dict[str, str]]


@dataclass(frozen=True, slots=True)
class _InstalledAppHarness:
    service: InstalledAppConnectionService
    store: SQLAlchemyInstalledConnectionRepository
    scope: WorkspaceConnectionScope
    app: App
    workflow: Workflow
    account: Account
    other: Account
    credential: BuiltinToolProvider
    hidden: BuiltinToolProvider
    elsewhere: BuiltinToolProvider
    graph: _WorkflowGraph
    revision: str
    sessions: sessionmaker[Session]
    definitions: AppDefinitionQueryService
    gateway: _CredentialGateway
    access: InstalledAppAccessService


@pytest.fixture
def harness(sqlite_session_factory: sessionmaker[Session]) -> _InstalledAppHarness:
    account = Account(name="Member", email="member@example.com")
    other = Account(name="Other", email="other@example.com")
    tenant = Tenant(name="Workspace")
    foreign = Tenant(name="Other workspace")
    app = App(tenant_id=tenant.id, name="App", mode=AppMode.ADVANCED_CHAT, enable_site=True, enable_api=True)
    graph: _WorkflowGraph = {
        "nodes": [
            tool_node("root", str(uuid4())),
            tool_node(
                "reuse",
                None,
                credential_source="reuse_node",
                reuse_node_id="root",
                end_user_auth=None,
            ),
        ],
        "edges": [],
    }
    workflow = Workflow(
        id=str(uuid4()),
        tenant_id=tenant.id,
        app_id=app.id,
        type=WorkflowType.CHAT,
        version="published",
        graph=json.dumps(graph),
        _features="{}",
        created_by=account.id,
    )
    app.workflow_id = workflow.id
    installation = InstalledApp(tenant_id=tenant.id, app_id=app.id, app_owner_tenant_id=tenant.id)
    credential = BuiltinToolProvider(
        tenant_id=tenant.id,
        user_id=account.id,
        provider="vendor/calendar/calendar",
        name="Team OAuth",
        credential_type=CredentialType.OAUTH2,
        encrypted_credentials='{"token":"encrypted"}',
    )
    hidden = BuiltinToolProvider(
        tenant_id=tenant.id,
        user_id=other.id,
        provider=credential.provider,
        name="Private OAuth",
        credential_type=CredentialType.OAUTH2,
        visibility=PermissionEnum.ONLY_ME,
    )
    elsewhere = BuiltinToolProvider(
        tenant_id=foreign.id,
        user_id=account.id,
        provider=credential.provider,
        name="Foreign OAuth",
        credential_type=CredentialType.OAUTH2,
    )
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                account,
                other,
                tenant,
                foreign,
                app,
                workflow,
                installation,
                credential,
                hidden,
                elsewhere,
                TenantAccountJoin(tenant_id=tenant.id, account_id=account.id, role=TenantAccountRole.NORMAL),
                TenantAccountJoin(tenant_id=tenant.id, account_id=other.id, role=TenantAccountRole.NORMAL),
            ]
        )
    scope = WorkspaceConnectionScope(installed_app_id=installation.id, tenant_id=tenant.id, account_id=account.id)
    store = SQLAlchemyInstalledConnectionRepository(session_factory=sqlite_session_factory)
    access = InstalledAppAccessService(
        installed_apps=SQLAlchemyInstalledAppRepository(session_factory=sqlite_session_factory),
        is_user_allowed=lambda **_: True,
        get_access_modes=lambda **_: {},
        get_user_permissions=lambda **_: {},
    )
    definitions = create_autospec(AppDefinitionQueryService, instance=True)
    revision = str(uuid4())
    definitions.get_web_parameters.return_value = {"connection_revision": revision}
    gateway = _CredentialGateway(
        resolve_credential=lambda *_: ResolvedTestCredential(
            credential.id,
            "oauth2",
            {"token": "runtime-secret"},
            CredentialCheck(status=CredentialCheckStatus.VALID, reason_code=None, retryable=False),
        )
    )
    service = InstalledAppConnectionService(
        store=store,
        access=access,
        definitions=definitions,
        credentials=gateway,
    )
    return _InstalledAppHarness(
        service=service,
        store=store,
        scope=scope,
        app=app,
        workflow=workflow,
        account=account,
        other=other,
        credential=credential,
        hidden=hidden,
        elsewhere=elsewhere,
        graph=graph,
        revision=revision,
        sessions=sqlite_session_factory,
        definitions=definitions,
        gateway=gateway,
        access=access,
    )


def command(
    harness: _InstalledAppHarness, selections: dict[str, str | None] | None = None, conversation_id: str | None = None
) -> SaveConnectionConfigurationInput:
    choices = {"root": harness.credential.id} if selections is None else selections
    return SaveConnectionConfigurationInput(
        connection_revision=harness.revision,
        connections={
            node_id: UUID(credential) if credential is not None else None for node_id, credential in choices.items()
        },
        conversation_id=conversation_id,
    )


def conversation(harness: _InstalledAppHarness, *, account_id: str | None = None) -> Conversation:
    row = Conversation(
        app_id=harness.app.id,
        mode=AppMode.ADVANCED_CHAT,
        from_account_id=account_id or harness.account.id,
        from_source=ConversationFromSource.CONSOLE,
        invoke_from=InvokeFrom.EXPLORE,
        name="Conversation",
        _inputs={},
        status=ConversationStatus.NORMAL,
    )
    with harness.sessions.begin() as session:
        session.add(row)
    return row


def test_lists_only_visible_workspace_credentials_without_secrets(harness: _InstalledAppHarness) -> None:
    page = harness.service.list_connections(harness.scope, provider=None, cursor=None, limit=1)
    assert [item.id for item in page.data] == [harness.credential.id]
    assert not page.has_more
    assert "encrypted" not in page.model_dump_json()
    assert "token" not in page.model_dump_json()
    assert page.data[0].last_active_at is None


@pytest.mark.parametrize("selection", ["hidden", "elsewhere", "missing"])
def test_saving_foreign_or_invisible_credentials_is_rejected(harness: _InstalledAppHarness, selection: str) -> None:
    identifier = {"hidden": harness.hidden.id, "elsewhere": harness.elsewhere.id, "missing": str(uuid4())}[selection]
    with pytest.raises(ConnectionNotFoundError):
        harness.service.save_configuration(harness.scope, command(harness, {"root": identifier}))


def test_configuration_is_per_member_and_explicit_empty_clears_it(harness: _InstalledAppHarness) -> None:
    assert harness.service.configuration(harness.scope, None).reauthorization_required
    result = harness.service.save_configuration(harness.scope, command(harness))
    connection = result.connections["root"]
    assert connection is not None
    assert connection.id == harness.credential.id
    assert not result.reauthorization_required
    other_scope = harness.scope.model_copy(update={"account_id": harness.other.id})
    assert harness.service.configuration(other_scope, None).connections == {}
    harness.service.save_configuration(harness.scope, command(harness, {}))
    assert harness.service.configuration(harness.scope, None).connections == {}


def test_preflight_and_run_never_use_test_credentials_or_workspace_defaults(harness: _InstalledAppHarness) -> None:
    result = harness.service.preflight(harness.scope, command(harness, {}))
    assert not result.ready
    assert result.connections[0].status == "disconnected"
    with pytest.raises(ConnectionRequiredError):
        harness.service.prepare(
            harness.scope,
            workflow_id=harness.workflow.id,
            args={"connection_revision": harness.revision, "connections": {}},
        )
    harness.service.save_configuration(harness.scope, command(harness))
    with pytest.raises(ConnectionRequiredError):
        harness.service.prepare(
            harness.scope, workflow_id=harness.workflow.id, args={"connection_revision": harness.revision}
        )


@pytest.mark.parametrize(
    ("status", "reason", "expected"),
    [
        ("valid", None, "connected"),
        ("unsupported", None, "connected"),
        ("invalid", "credential_invalid", "invalid"),
        ("invalid", "credential_revoked", "invalid"),
        ("temporarily_unavailable", "provider_timeout", None),
    ],
)
def test_preflight_uses_webapp_status_vocabulary(
    harness: _InstalledAppHarness, status: str, reason: str | None, expected: str | None
) -> None:
    harness.gateway.resolve_credential = lambda *_: ResolvedTestCredential(
        harness.credential.id,
        "oauth2",
        {"token": "secret"},
        CredentialCheck.model_validate({"status": status, "reason_code": reason, "retryable": False}),
    )
    result = harness.service.preflight(harness.scope, command(harness))
    assert result.connections[0].status == expected
    assert result.ready == (expected == "connected")
    assert "secret" not in result.model_dump_json()


@pytest.fixture(params=[CredentialType.API_KEY, CredentialType.OAUTH2])
def checked_service(
    harness: _InstalledAppHarness, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> _CheckedService:
    credential_type = request.param
    root_data = harness.graph["nodes"][0]["data"]
    assert isinstance(root_data, dict)
    auth = root_data["end_user_auth"]
    assert isinstance(auth, dict)
    auth.update(
        allowed_credential_types=[credential_type.value],
        oauth_client_type="default" if credential_type == CredentialType.OAUTH2 else None,
    )
    with harness.sessions.begin() as session:
        session.execute(
            update(BuiltinToolProvider)
            .where(BuiltinToolProvider.id == harness.credential.id)
            .values(credential_type=credential_type)
        )
        session.execute(
            update(Workflow).where(Workflow.id == harness.workflow.id).values(graph=json.dumps(harness.graph))
        )
    credentials = {"api_key" if credential_type == CredentialType.API_KEY else "access_token": "runtime-secret"}
    provider = plugin_provider(harness.scope.tenant_id)
    provider.entity.oauth_schema = OAuthSchema(
        client_schema=provider.entity.credentials_schema, credentials_schema=provider.entity.credentials_schema
    )

    def load_runtime(**kwargs: object) -> Tool:
        assert kwargs["credential_id"] == harness.credential.id
        assert kwargs["tenant_id"] == harness.scope.tenant_id
        assert kwargs["user_id"] == harness.scope.account_id
        return provider.get_tool("read").fork_tool_runtime(
            runtime=ToolRuntime(
                tenant_id=harness.scope.tenant_id,
                credential_id=harness.credential.id,
                credential_type=credential_type,
                credentials=credentials,
            )
        )

    monkeypatch.setattr(ToolManager, "get_builtin_provider", lambda *_: provider)
    monkeypatch.setattr(ToolManager, "get_tool_runtime", load_runtime)
    service = InstalledAppConnectionService(
        store=harness.store,
        access=harness.access,
        definitions=harness.definitions,
        credentials=WorkspaceTestCredentialGateway(
            queries=CredentialQueryRepository(session_factory=harness.sessions),
            auth=PluginCredentialAuthClient(),
        ),
    )
    return service, credential_type, credentials


@pytest.mark.parametrize(
    ("status", "reason", "retryable", "expected"),
    [
        ("valid", None, False, "connected"),
        ("unsupported", None, False, "connected"),
        ("invalid", "credential_invalid", False, "invalid"),
        ("invalid", "credential_expired", False, "invalid"),
        ("invalid", "credential_revoked", False, "invalid"),
        ("temporarily_unavailable", "provider_timeout", True, None),
    ],
)
def test_preflight_dispatches_runtime_credentials_to_provider(
    harness: _InstalledAppHarness,
    checked_service: _CheckedService,
    monkeypatch: pytest.MonkeyPatch,
    status: str,
    reason: str | None,
    retryable: bool,
    expected: str | None,
) -> None:
    service, credential_type, credentials = checked_service
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        payload = {"status": status, "reason_code": reason, "retryable": retryable}
        return httpx.Response(200, text=f"data: {json.dumps({'code': 0, 'message': '', 'data': payload})}\n\n")

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr("core.plugin.impl.base._httpx_client", client)
        result = service.preflight(harness.scope, command(harness))

    assert len(requests) == 1
    request = requests[0]
    assert request.method == "POST"
    assert request.url.path == f"/plugin/{harness.scope.tenant_id}/dispatch/tool/validate_credentials"
    assert request.headers["X-Plugin-Unique-Identifier"] == PLUGIN_UNIQUE_IDENTIFIER
    assert json.loads(request.content) == {
        "user_id": harness.scope.account_id,
        "data": {
            "provider": "calendar",
            "credentials": credentials,
            "credential_type": "api_key" if credential_type == CredentialType.API_KEY else "oauth2",
            "result_format": "detailed",
        },
    }
    state = result.connections[0]
    assert state.status == expected
    assert state.check is not None
    assert state.check.status == status
    assert state.check.reason_code == reason
    assert state.check.retryable == retryable
    assert result.ready == (status in {"valid", "unsupported"})
    assert "runtime-secret" not in result.model_dump_json()
    assert "encrypted" not in result.model_dump_json()


@pytest.mark.parametrize("failure", ["timeout", "malformed", "http_error", "unimplemented"])
def test_preflight_handles_provider_check_failures_like_end_user(
    harness: _InstalledAppHarness, checked_service: _CheckedService, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    service, _, _ = checked_service
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if failure == "timeout":
            raise httpx.ReadTimeout("Provider timed out")
        if failure == "unimplemented":
            error = json.dumps({"error_type": "NotImplementedError", "message": "Not implemented", "args": {}})
            message = json.dumps({"error_type": "PluginInvokeError", "message": error})
            payload = {"code": -500, "message": message, "data": None}
            return httpx.Response(200, text=f"data: {json.dumps(payload)}\n\n")
        return httpx.Response(503 if failure == "http_error" else 200, text="malformed-secret-response")

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr("core.plugin.impl.base._httpx_client", client)
        result = service.preflight(harness.scope, command(harness))

    assert len(requests) == 1
    state = result.connections[0]
    assert result.ready == (failure == "unimplemented")
    assert state.status == ("connected" if failure == "unimplemented" else None)
    assert state.check is not None
    assert state.check.status == ("unsupported" if failure == "unimplemented" else "temporarily_unavailable")
    assert state.check.reason_code == (None if failure == "unimplemented" else "provider_unavailable")
    assert state.check.retryable == (failure != "unimplemented")
    assert state.check.checked_at > 0
    assert "secret" not in result.model_dump_json()


@pytest.mark.parametrize(
    "status", [CredentialStatus.DISCONNECTED, CredentialStatus.INCOMPATIBLE, CredentialStatus.TEMPORARILY_UNAVAILABLE]
)
def test_preflight_preserves_gateway_failures(harness: _InstalledAppHarness, status: CredentialStatus) -> None:
    def fail(*_args: object) -> Never:
        raise Unavailable(status)

    harness.gateway.resolve_credential = fail
    result = harness.service.preflight(harness.scope, command(harness))
    assert not result.ready
    assert result.connections[0].status == {"incompatible": "invalid", "temporarily_unavailable": None}.get(
        status, status
    )
    if status == "temporarily_unavailable":
        assert result.connections[0].check is not None
        assert result.connections[0].check.status == "temporarily_unavailable"
        assert result.connections[0].check.reason_code == "provider_unavailable"
        assert result.connections[0].check.retryable
    else:
        assert result.connections[0].check is None


def test_unsupported_check_does_not_bypass_permission_revalidation(
    harness: _InstalledAppHarness, checked_service: _CheckedService, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _, _ = checked_service

    def respond(_request: httpx.Request) -> httpx.Response:
        with harness.sessions.begin() as session:
            session.execute(
                update(BuiltinToolProvider)
                .where(BuiltinToolProvider.id == harness.credential.id)
                .values(user_id=harness.other.id, visibility=PermissionEnum.ONLY_ME)
            )
        error = json.dumps({"error_type": "NotImplementedError", "message": "Not implemented", "args": {}})
        message = json.dumps({"error_type": "PluginInvokeError", "message": error})
        payload = {"code": -500, "message": message, "data": None}
        return httpx.Response(200, text=f"data: {json.dumps(payload)}\n\n")

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr("core.plugin.impl.base._httpx_client", client)
        result = service.preflight(harness.scope, command(harness))

    assert not result.ready
    assert result.connections[0].status == "disconnected"
    assert result.connections[0].connection_id is None
    assert result.connections[0].check is None


def test_unimplemented_runtime_resolution_is_not_an_unsupported_check(
    harness: _InstalledAppHarness, checked_service: _CheckedService, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _, _ = checked_service

    def fail_runtime(**_kwargs: object) -> Never:
        raise PluginNotImplementedError("Runtime resolution is not implemented")

    monkeypatch.setattr(ToolManager, "get_tool_runtime", fail_runtime)
    result = service.preflight(harness.scope, command(harness))

    assert not result.ready
    state = result.connections[0]
    assert state.status is None
    assert state.check is not None
    assert state.check.status == "temporarily_unavailable"
    assert state.check.reason_code == "provider_unavailable"


@pytest.mark.parametrize(
    ("status", "reason", "expected_error"),
    [
        ("temporarily_unavailable", "provider_timeout", ConnectionCheckUnavailableError),
        ("invalid", "credential_invalid", ConnectionInvalidCredentialsError),
        ("invalid", "credential_expired", ConnectionInvalidCredentialsError),
        ("invalid", "credential_revoked", ConnectionInvalidCredentialsError),
    ],
)
def test_run_and_runtime_reject_failed_provider_checks_like_end_user(
    harness: _InstalledAppHarness, status: str, reason: str, expected_error: type[ConnectionError]
) -> None:
    execution = harness.service.prepare(
        harness.scope,
        workflow_id=harness.workflow.id,
        args={"connection_revision": harness.revision, "connections": {"root": harness.credential.id}},
    )
    assert execution is not None
    harness.gateway.resolve_credential = lambda *_: ResolvedTestCredential(
        harness.credential.id,
        "oauth2",
        {"token": "secret"},
        CredentialCheck.model_validate({"status": status, "reason_code": reason, "retryable": False}),
    )
    with pytest.raises(expected_error):
        harness.service.prepare(
            harness.scope,
            workflow_id=harness.workflow.id,
            args={"connection_revision": harness.revision, "connections": {"root": harness.credential.id}},
        )
    with pytest.raises(expected_error):
        harness.service.resolve(execution, account_id=harness.account.id, node_id="root", graph=harness.graph)


@pytest.mark.parametrize("status", ["valid", "unsupported"])
def test_run_and_runtime_accept_provider_checks_like_end_user(harness: _InstalledAppHarness, status: str) -> None:
    harness.gateway.resolve_credential = lambda *_: ResolvedTestCredential(
        harness.credential.id,
        "oauth2",
        {"token": "secret"},
        CredentialCheck.model_validate({"status": status, "reason_code": None, "retryable": False}),
    )
    execution = harness.service.prepare(
        harness.scope,
        workflow_id=harness.workflow.id,
        args={"connection_revision": harness.revision, "connections": {"root": harness.credential.id}},
    )
    assert execution is not None
    resolved = harness.service.resolve(execution, account_id=harness.account.id, node_id="root", graph=harness.graph)
    assert resolved.check.status == status
    assert resolved.credentials == {"token": "secret"}


def test_revision_changes_require_confirmation_and_unknown_nodes_fail(harness: _InstalledAppHarness) -> None:
    with pytest.raises(ConnectionRevisionChangedError):
        harness.service.preflight(
            harness.scope, command(harness).model_copy(update={"connection_revision": str(uuid4())})
        )
    with pytest.raises(ConnectionConfigurationError):
        harness.service.preflight(harness.scope, command(harness, {"reuse": harness.credential.id}))


def test_execution_context_roundtrip_and_conversation_choices(harness: _InstalledAppHarness) -> None:
    execution = harness.service.prepare(
        harness.scope,
        workflow_id=harness.workflow.id,
        args={"connection_revision": harness.revision, "connections": {"root": harness.credential.id}},
    )
    assert execution is not None
    assert execution.workspace == harness.scope
    assert execution.end_user_id == ""
    serialized = execution.model_dump_json()
    assert "runtime-secret" not in serialized
    assert ConnectionExecutionContext.model_validate_json(serialized) == execution
    row = conversation(harness)
    with harness.sessions.begin() as session:
        SQLAlchemyInstalledConnectionRepository.initialize_conversation(
            session, execution, session.get_one(Conversation, row.id)
        )
    restored = harness.service.prepare(
        harness.scope,
        workflow_id=harness.workflow.id,
        args={"conversation_id": row.id, "connection_revision": harness.revision},
    )
    assert restored is not None
    assert restored.selections == execution.selections
    with pytest.raises(ConnectionRequiredError):
        harness.service.prepare(
            harness.scope,
            workflow_id=harness.workflow.id,
            args={"conversation_id": row.id, "connection_revision": harness.revision, "connections": None},
        )
    resolved = harness.service.resolve(restored, account_id=harness.account.id, node_id="reuse", graph=harness.graph)
    assert resolved.credential_id == harness.credential.id


def test_conversation_owner_cannot_be_spoofed_and_empty_does_not_inherit_defaults(
    harness: _InstalledAppHarness,
) -> None:
    row = conversation(harness, account_id=harness.other.id)
    with pytest.raises(ConversationNotExistsError):
        harness.service.configuration(harness.scope, row.id)
    harness.service.save_configuration(harness.scope, command(harness))
    own = conversation(harness)
    assert harness.service.configuration(harness.scope, own.id).connections == {}


@pytest.mark.parametrize("change", ["member", "account", "app", "installation", "publication", "workspace"])
def test_entry_and_worker_revalidate_owner_chain(harness: _InstalledAppHarness, change: str) -> None:
    execution = harness.service.prepare(
        harness.scope,
        workflow_id=harness.workflow.id,
        args={"connection_revision": harness.revision, "connections": {"root": harness.credential.id}},
    )
    assert execution is not None
    with harness.sessions.begin() as session:
        if change == "member":
            session.execute(delete(TenantAccountJoin).where(TenantAccountJoin.account_id == harness.account.id))
        elif change == "account":
            session.execute(update(Account).where(Account.id == harness.account.id).values(status=AccountStatus.BANNED))
        elif change == "app":
            session.execute(update(App).where(App.id == harness.app.id).values(tenant_id=str(uuid4())))
        elif change == "installation":
            session.execute(delete(InstalledApp).where(InstalledApp.id == harness.scope.installed_app_id))
        elif change == "publication":
            session.execute(update(Workflow).where(Workflow.id == harness.workflow.id).values(version="draft"))
        else:
            session.execute(
                update(Tenant).where(Tenant.id == harness.scope.tenant_id).values(status=TenantStatus.ARCHIVE)
            )
    with pytest.raises((ConnectionIdentityError, ConnectionConfigurationError, LookupError)):
        harness.service.resolve(execution, account_id=harness.account.id, node_id="root", graph=harness.graph)


def test_scope_and_credential_permissions_are_rechecked_after_external_io(harness: _InstalledAppHarness) -> None:
    def revoke(*_args: object) -> ResolvedTestCredential:
        with harness.sessions.begin() as session:
            session.execute(delete(TenantAccountJoin).where(TenantAccountJoin.account_id == harness.account.id))
        return ResolvedTestCredential(
            harness.credential.id,
            "oauth2",
            {},
            CredentialCheck(status=CredentialCheckStatus.VALID, reason_code=None, retryable=False),
        )

    harness.gateway.resolve_credential = revoke
    with pytest.raises(ConnectionIdentityError):
        harness.service.preflight(harness.scope, command(harness))


def test_saved_credentials_are_revalidated_and_revision_is_not_readiness(harness: _InstalledAppHarness) -> None:
    harness.service.save_configuration(harness.scope, command(harness))
    with harness.sessions.begin() as session:
        session.execute(
            update(BuiltinToolProvider)
            .where(BuiltinToolProvider.id == harness.credential.id)
            .values(user_id=harness.other.id, visibility=PermissionEnum.ONLY_ME)
        )
    result = harness.service.configuration(harness.scope, None)
    assert result.connections == {"root": None}
    assert not result.reauthorization_required
    with harness.sessions() as session:
        stored = session.scalars(select(InstalledAppConnectionConfiguration)).one()
        assert "token" not in stored.connections


def test_store_save_rejects_cross_provider_and_stale_graph(harness: _InstalledAppHarness) -> None:
    graph = harness.store.graph(harness.scope)
    with harness.sessions.begin() as session:
        session.execute(
            update(BuiltinToolProvider)
            .where(BuiltinToolProvider.id == harness.credential.id)
            .values(provider="vendor/other/other")
        )
    with pytest.raises(ConnectionConfigurationError):
        harness.store.save(
            harness.scope,
            graph,
            InstalledConnectionConfiguration(harness.revision, {"root": harness.credential.id}),
            None,
        )
    with pytest.raises(ConnectionRevisionChangedError):
        harness.store.save(
            harness.scope,
            replace(graph, workflow_id=str(uuid4())),
            InstalledConnectionConfiguration(harness.revision, {}),
            None,
        )


def test_worker_rejects_installed_end_user_run_without_execution_context(harness: _InstalledAppHarness) -> None:
    from core.app.entities.app_invoke_entities import InvokeFrom
    from tasks.app_generate.workflow_execute_task import AppExecutionParams, _AppRunner

    payload = AppExecutionParams.new(
        app_model=harness.app,
        workflow=harness.workflow,
        user=harness.account,
        args={"inputs": {}},
        invoke_from=InvokeFrom.EXPLORE,
    )
    runner = _AppRunner(harness.sessions, payload)
    pause_state = PauseStateLayerConfig(session_factory=harness.sessions, state_owner_user_id=harness.account.id)
    with harness.sessions() as session, pytest.raises(ConnectionRequiredError):
        runner._run_app(
            app=harness.app,
            workflow=harness.workflow,
            user=harness.account,
            pause_state_config=pause_state,
            session=session,
        )


def test_missing_connection_payload_is_configuration_error_not_login_failure(harness: _InstalledAppHarness) -> None:
    from services.end_user_connection_execution_adapters import prepare_installed_connection_execution

    with pytest.raises(ConnectionConfigurationError):
        prepare_installed_connection_execution(
            app=harness.app, user=harness.account, workflow=harness.workflow, args={"inputs": {}}
        )
