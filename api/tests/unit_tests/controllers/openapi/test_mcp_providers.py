import hashlib
import json
import uuid
from collections.abc import Callable, Iterator
from tempfile import TemporaryDirectory

import pytest
from flask import Flask
from pydantic import ValidationError
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import BadRequest

from constants.oauth_bearer import TokenType
from controllers.openapi import mcp_providers
from controllers.openapi._errors import ProviderNotFound
from controllers.openapi._models import McpProviderPayload, McpProviderResponse
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.data import AuthContext
from controllers.openapi.auth.subjects import AccountSubject
from controllers.openapi.mcp_providers import McpProviderApi, McpProviderRefreshApi, McpProvidersApi
from core.entities.mcp_provider import IdentityMode, MCPConfiguration
from core.helper import encrypter
from core.tools.entities.api_entities import ToolApiEntity, ToolProviderApiEntity
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import ToolProviderType
from extensions.ext_key_provider import key_provider_manager
from extensions.ext_storage import storage
from models.account import Account, Tenant
from models.engine import db
from models.tools import MCPToolProvider
from services.tools.mcp_tools_manage_service import MCPToolManageService, ReconnectResult
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_account, make_tenant

_PROVIDER_ID = "3f9a0b1e-1234-4a67-9abc-def012345678"


def _handler(view: Callable[..., object]) -> Callable[..., object]:
    handler = vars(view).get("__handler__")
    assert callable(handler)
    return handler


def _context(session: Session) -> Context:
    subject = AccountSubject(
        AuthContext(
            subject_email="caller@example.com",
            subject_issuer="dify:account",
            account_id=uuid.uuid4(),
            client_id="difyctl",
            token_id=uuid.uuid4(),
            token_type=TokenType.OAUTH_ACCOUNT,
            expires_at=None,
        )
    )
    ctx = Context(subject, session, {"workspace_id": "ws"}, grant_scopes=frozenset())
    ctx._workspace = make_tenant(tenant_id="ws")
    ctx._caller = make_account(interface_language="en-US")
    return ctx


def _payload() -> McpProviderPayload:
    return McpProviderPayload.model_validate(
        {
            "server_url": "https://mcp.example.com/sse",
            "name": "fetch",
            "icon": "\U0001f310",
            "icon_type": "emoji",
            "server_identifier": "fetch",
        }
    )


def _entity() -> ToolProviderApiEntity:
    return ToolProviderApiEntity(
        id=_PROVIDER_ID,
        author="caller",
        name="fetch",
        description=I18nObject(en_US="Fetch tools"),
        icon="\U0001f310",
        label=I18nObject(en_US="fetch"),
        type=ToolProviderType.MCP,
        tools=[
            ToolApiEntity(
                author="caller",
                name="fetch_url",
                label=I18nObject(en_US="fetch_url"),
                description=I18nObject(en_US="Fetch a URL"),
            )
        ],
        labels=[],
        server_url="https://mcp.example.com/*****",
        server_identifier="fetch",
        masked_headers={"Authorization": "****"},
        authentication=None,
        is_team_authorization=False,
        is_dynamic_registration=True,
        configuration=MCPConfiguration(),
        identity_mode="off",
        updated_at=1_700_000_000,
    )


def _provider() -> MCPToolProvider:
    return MCPToolProvider(
        name="fetch",
        server_identifier="fetch",
        server_url="https://mcp.example.com/sse",
        server_url_hash="hash",
        icon="\U0001f310",
        tenant_id="ws",
        user_id="caller",
        identity_mode="off",
    )


def _service(
    session: Session, monkeypatch: pytest.MonkeyPatch, **methods: Callable[..., object]
) -> MCPToolManageService:
    """A real MCPToolManageService with the named methods replaced, wired as the controller's service."""
    service = MCPToolManageService(session=session)
    for name, replacement in methods.items():
        monkeypatch.setattr(service, name, replacement)
    monkeypatch.setattr(mcp_providers, "_service", lambda _session: service)
    return service


def _patch_describe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        mcp_providers,
        "_describe",
        lambda *_a, **_k: McpProviderResponse.model_validate(
            {
                "id": _PROVIDER_ID,
                "name": "fetch",
                "icon": "\U0001f310",
                "server_url": "https://mcp.example.com/*****",
                "server_identifier": "fetch",
                "masked_headers": {"Authorization": "****"},
                "authentication": None,
                "is_team_authorization": False,
                "is_dynamic_registration": True,
                "configuration": MCPConfiguration(),
                "identity_mode": "off",
                "updated_at": 1_700_000_000,
                "tools": ["fetch_url"],
            }
        ),
    )


@pytest.fixture
def encrypted_tenant_app(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
) -> Iterator[Flask]:
    """Provision a real local RSA key pair for the test workspace on SQLite."""
    previous_storage = storage.__dict__.copy()
    previous_key_provider = key_provider_manager._provider
    with (
        TemporaryDirectory(prefix="openapi-mcp-provider-keys-") as storage_path,
        config_overrides_context(
            KEY_PROVIDER_TYPE="local",
            STORAGE_TYPE="local",
            STORAGE_LOCAL_PATH=storage_path,
        ),
    ):
        test_app = Flask(__name__)
        test_app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=str(sqlite_engine.url))
        db.init_app(test_app)
        storage.init_app(test_app)
        key_provider_manager.init_app(test_app)

        with sqlite_session_factory.begin() as session:
            tenant = Tenant(name="MCP Workspace")
            tenant.id = "ws"
            session.add(tenant)
            session.flush()
            tenant.encrypt_public_key = key_provider_manager.provider.generate_key_pair(tenant.id)

        try:
            with test_app.app_context():
                yield test_app
        finally:
            with test_app.app_context():
                db.session.remove()
                db.engine.dispose()
            storage.__dict__.clear()
            storage.__dict__.update(previous_storage)
            key_provider_manager._provider = previous_key_provider


_SAVED_URL = "https://mcp.example.com/s3cr3t/sse"
_SAVED_HEADER = "Bearer s3cr3t-token"


def _save_provider_with_secrets(session: Session) -> None:
    account = Account(name="caller", email="caller@example.com")
    session.add(account)
    session.flush()
    provider = MCPToolProvider(
        name="fetch",
        server_identifier="fetch",
        server_url=encrypter.encrypt_token("ws", _SAVED_URL),
        server_url_hash=hashlib.sha256(_SAVED_URL.encode()).hexdigest(),
        icon="\U0001f310",
        tenant_id="ws",
        user_id=account.id,
        encrypted_headers=json.dumps({"Authorization": encrypter.encrypt_token("ws", _SAVED_HEADER)}),
        tools=json.dumps([{"name": "fetch_url", "description": "Fetch a URL", "inputSchema": {"type": "object"}}]),
        identity_mode="off",
    )
    provider.id = _PROVIDER_ID
    session.add(provider)
    session.commit()


def test_describe_masks_secrets(
    encrypted_tenant_app: Flask,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _save_provider_with_secrets(sqlite_session)

    api = McpProviderApi(session_maker=sqlite_session_factory)
    with encrypted_tenant_app.test_request_context(f"/openapi/v1/workspaces/ws/mcp-providers/{_PROVIDER_ID}"):
        response = _handler(api.get)(api, _context(sqlite_session), "ws", _PROVIDER_ID)

    assert isinstance(response, McpProviderResponse)
    dumped = str(response.model_dump(mode="json"))
    assert "****" in dumped
    assert "s3cr3t" not in dumped
    assert response.masked_headers is not None
    assert "Authorization" in response.masked_headers
    assert "s3cr3t-token" not in response.masked_headers["Authorization"]
    assert response.tools == ["fetch_url"]


class _Connections:
    """Record what a changed URL is tested with instead of opening a connection."""

    def __init__(self) -> None:
        self.tried: list[tuple[str, dict[str, str]]] = []

    def reconnect(
        self, *, server_url: str, headers: dict[str, str], timeout: float | None, sse_read_timeout: float | None
    ) -> ReconnectResult:
        assert timeout
        assert sse_read_timeout
        self.tried.append((server_url, headers))
        return ReconnectResult(authed=True, tools="[]", encrypted_credentials="{}")


@pytest.fixture
def connections(monkeypatch: pytest.MonkeyPatch) -> _Connections:
    recorded = _Connections()
    monkeypatch.setattr(MCPToolManageService, "_reconnect_with_url", staticmethod(recorded.reconnect))
    return recorded


def _put(app: Flask, session: Session, sessions: sessionmaker[Session], *, url: str, headers: dict[str, str]) -> object:
    api = McpProviderApi(session_maker=sessions)
    body = _payload().model_copy(update={"server_url": url, "headers": headers})
    with app.test_request_context(f"/openapi/v1/workspaces/ws/mcp-providers/{_PROVIDER_ID}", method="PUT"):
        return _handler(api.put)(api, _context(session), "ws", _PROVIDER_ID, body=body)


def _stored(sessions: sessionmaker[Session]) -> tuple[str, dict[str, str]]:
    with sessions() as session:
        provider = session.get_one(MCPToolProvider, _PROVIDER_ID).to_entity()
        return provider.decrypt_server_url(), provider.decrypt_headers()


def _masked(sessions: sessionmaker[Session]) -> dict[str, str]:
    with sessions() as session:
        return session.get_one(MCPToolProvider, _PROVIDER_ID).to_entity().masked_headers()


NEW_URL = "https://other.example.com/sse"


def test_a_new_url_refuses_a_header_that_is_still_masked(
    encrypted_tenant_app: Flask,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    connections: _Connections,
) -> None:
    _save_provider_with_secrets(sqlite_session)
    headers = {**_masked(sqlite_session_factory), "X-Team": "blue"}

    with pytest.raises(BadRequest, match="enter these headers again: Authorization$"):
        _put(encrypted_tenant_app, sqlite_session, sqlite_session_factory, url=NEW_URL, headers=headers)

    assert connections.tried == []
    assert _stored(sqlite_session_factory) == (_SAVED_URL, {"Authorization": _SAVED_HEADER})


@pytest.mark.parametrize("headers", [{"Authorization": "Bearer new"}, {}])
def test_a_new_url_is_tested_and_saved_with_only_the_headers_that_came_with_it(
    encrypted_tenant_app: Flask,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    connections: _Connections,
    headers: dict[str, str],
) -> None:
    _save_provider_with_secrets(sqlite_session)

    _put(encrypted_tenant_app, sqlite_session, sqlite_session_factory, url=NEW_URL, headers=headers)

    assert connections.tried == [(NEW_URL, headers)]
    assert _stored(sqlite_session_factory) == (NEW_URL, headers)


@pytest.mark.parametrize("url", [_SAVED_URL, "[__HIDDEN__]"])
def test_a_masked_header_keeps_its_saved_value_while_the_url_stays(
    encrypted_tenant_app: Flask,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    connections: _Connections,
    url: str,
) -> None:
    _save_provider_with_secrets(sqlite_session)

    _put(encrypted_tenant_app, sqlite_session, sqlite_session_factory, url=url, headers=_masked(sqlite_session_factory))

    assert connections.tried == []
    assert _stored(sqlite_session_factory) == (_SAVED_URL, {"Authorization": _SAVED_HEADER})


def test_describe_answers_404_for_an_unknown_id(
    app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    _service(sqlite_session, monkeypatch, list_providers=lambda **_k: [])
    monkeypatch.setattr(mcp_providers, "_session", lambda: _NullSession(sqlite_session))

    api = McpProviderApi()
    with (
        app.test_request_context(f"/openapi/v1/workspaces/ws/mcp-providers/{_PROVIDER_ID}"),
        pytest.raises(ProviderNotFound),
    ):
        _handler(api.get)(api, _context(sqlite_session), "ws", _PROVIDER_ID)


def test_create_runs_the_short_transaction_then_reconnects(
    app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    created: dict[str, object] = {}
    _service(
        sqlite_session,
        monkeypatch,
        create_provider=lambda **kwargs: created.update(kwargs) or _entity(),
        get_provider_by_id=lambda **_k: _provider(),
    )
    reconnect = ReconnectResult(authed=True, tools='[{"name": "fetch_url"}]', encrypted_credentials="")
    monkeypatch.setattr(mcp_providers, "_session", lambda: _NullSession(sqlite_session))
    monkeypatch.setattr(MCPToolManageService, "reconnect_with_url", staticmethod(lambda **_k: reconnect))
    _patch_describe(monkeypatch)

    api = McpProvidersApi()
    with app.test_request_context("/openapi/v1/workspaces/ws/mcp-providers", method="POST"):
        created_result = _handler(api.post)(api, _context(sqlite_session), "ws", body=_payload())

    assert isinstance(created_result, tuple)
    response, status = created_result

    assert status == 201
    assert created["tenant_id"] == "ws"
    assert created["identity_mode"] == IdentityMode.OFF
    assert isinstance(response, McpProviderResponse)


def test_set_validates_the_url_outside_the_transaction(
    app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    order: list[str] = []
    _service(
        sqlite_session,
        monkeypatch,
        get_provider_for_url_validation=lambda **_k: order.append("validation_data") or "data",
        get_provider_by_id=lambda **_k: _provider(),
        update_provider=lambda **_k: order.append("update"),
        list_providers=lambda **_k: [_entity()],
    )

    class _OrderedSession:
        def __enter__(self) -> "_OrderedSession":
            order.append("session")
            return self

        def __exit__(self, *_a: object) -> None:
            return None

        def commit(self) -> None:
            return None

    monkeypatch.setattr(mcp_providers, "_session", _OrderedSession)
    monkeypatch.setattr(
        MCPToolManageService,
        "validate_server_url_standalone",
        staticmethod(lambda **_k: order.append("validate") or "result"),
    )
    _patch_describe(monkeypatch)

    api = McpProviderApi()
    with app.test_request_context(f"/openapi/v1/workspaces/ws/mcp-providers/{_PROVIDER_ID}", method="PUT"):
        response = _handler(api.put)(api, _context(sqlite_session), "ws", _PROVIDER_ID, body=_payload())

    assert isinstance(response, McpProviderResponse)
    # The URL validation ran between the two sessions, after the first one
    # fetched the stored provider and before the second wrote the update.
    assert order[:2] == ["session", "validate"] or order.index("session", 1) > order.index("validate") > -1
    assert order.index("update") > order.index("validate")


def test_delete_answers_404_for_an_unknown_id(
    app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    _service(sqlite_session, monkeypatch, list_providers=lambda **_k: [])
    monkeypatch.setattr(mcp_providers, "_session", lambda: _NullSession(sqlite_session))

    api = McpProviderApi()
    with (
        app.test_request_context(f"/openapi/v1/workspaces/ws/mcp-providers/{_PROVIDER_ID}", method="DELETE"),
        pytest.raises(ProviderNotFound),
    ):
        _handler(api.delete)(api, _context(sqlite_session), "ws", _PROVIDER_ID)


def test_refresh_refetches_tools(app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session) -> None:
    called: list[dict[str, object]] = []
    _service(
        sqlite_session,
        monkeypatch,
        list_providers=lambda **_k: [_entity()],
        list_provider_tools=lambda **kwargs: called.append(kwargs),
    )
    monkeypatch.setattr(mcp_providers, "_session", lambda: _NullSession(sqlite_session))
    _patch_describe(monkeypatch)

    api = McpProviderRefreshApi()
    with app.test_request_context(f"/openapi/v1/workspaces/ws/mcp-providers/{_PROVIDER_ID}:refresh", method="POST"):
        response = _handler(api.post)(api, _context(sqlite_session), "ws", _PROVIDER_ID)

    assert called == [{"tenant_id": "ws", "provider_id": _PROVIDER_ID}]
    assert isinstance(response, McpProviderResponse)


def test_a_payload_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        McpProviderPayload.model_validate(
            {
                "server_url": "https://mcp.example.com/sse",
                "name": "fetch",
                "icon": "\U0001f310",
                "icon_type": "emoji",
                "server_identifier": "fetch",
                "identity_mode": "idp_token",
            }
        )


class _NullSession:
    def __init__(self, session: Session) -> None:
        self._session = session

    def __enter__(self) -> Session:
        return self._session

    def __exit__(self, *_a: object) -> None:
        return None
