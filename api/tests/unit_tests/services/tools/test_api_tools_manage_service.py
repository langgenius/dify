import json
from unittest.mock import Mock

import pytest
from sqlalchemy.orm import Session, sessionmaker

from core.helper.provider_cache import NoOpProviderCredentialCache
from core.helper.provider_encryption import ProviderConfigEncrypter
from core.tools.entities.tool_entities import ApiProviderSchemaType
from models.account import Account
from models.tools import ApiToolProvider
from services.tools.api_tools_manage_service import ApiToolManageService
from services.tools.tools_transform_service import ToolTransformService


def _persist_api_provider(sqlite_session: Session, *, name: str = "demo-api") -> tuple[Account, ApiToolProvider]:
    user = Account(name="Test User", email=f"{name}@example.com")
    sqlite_session.add(user)
    sqlite_session.flush()
    provider = ApiToolProvider(
        name=name,
        icon=json.dumps({"background": "#000000", "content": "A"}),
        schema=json.dumps(
            {
                "openapi": "3.0.0",
                "info": {"title": "Demo API", "version": "1.0.0"},
                "servers": [{"url": "https://api.example.com"}],
                "paths": {},
            }
        ),
        schema_type_str=ApiProviderSchemaType.OPENAPI,
        user_id=user.id,
        tenant_id="tenant-1",
        description="Demo provider",
        tools_str=json.dumps(
            [
                {
                    "author": "Test User",
                    "name": "list_items",
                    "label": {"en_US": "list_items"},
                    "description": {"human": {"en_US": "List items"}, "llm": "List items"},
                    "parameters": [],
                    "operation_id": "list_items",
                    "server_url": "https://api.example.com",
                    "method": "get",
                    "summary": "List items",
                    "openapi": {"responses": {"200": {"description": "OK"}}},
                }
            ]
        ),
        credentials_str=json.dumps({"auth_type": "none"}),
    )
    sqlite_session.add(provider)
    sqlite_session.commit()
    return user, provider


def test_get_api_tool_provider_remote_schema_uses_ssrf_proxy_get(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    schema = """
    {
        "openapi": "3.0.0",
        "info": {"title": "Demo API", "version": "1.0.0"},
        "servers": [{"url": "https://api.example.com"}],
        "paths": {}
    }
    """
    url = "https://example.com/openapi.json"
    expected_headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko)"
        " Chrome/120.0.0.0 Safari/537.36 Edg/120.0.0.0",
        "Accept": "*/*",
    }
    mock_get = Mock(return_value=Mock(status_code=200, text=schema))
    mock_parser = Mock()

    monkeypatch.setattr("services.tools.api_tools_manage_service.ssrf_proxy.get", mock_get)
    monkeypatch.setattr(ApiToolManageService, "parser_api_schema", mock_parser)

    result = ApiToolManageService.get_api_tool_provider_remote_schema("user-1", "tenant-1", url)

    assert result == {"schema": schema}
    mock_get.assert_called_once_with(url, headers=expected_headers, timeout=10)
    mock_parser.assert_called_once_with(schema)


def test_list_api_tool_provider_tools_reads_with_injected_session(
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, _ = _persist_api_provider(sqlite_session, name="tools-provider")
    monkeypatch.setattr(
        "services.tools.api_tools_manage_service.ToolLabelManager.get_tool_labels",
        lambda _controller: ["utilities"],
    )

    tools = ApiToolManageService.list_api_tool_provider_tools(
        "user-1", "tenant-1", "tools-provider", session=sqlite_session
    )

    assert len(tools) == 1
    assert tools[0].name == "list_items"
    assert tools[0].labels == ["utilities"]


def test_list_api_tools_decrypts_outside_read_transaction(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user, _ = _persist_api_provider(sqlite_session, name="listed-provider")
    tx_states: list[bool] = []
    active_session: list[Session] = []

    class _RecordingCache:
        def __init__(self) -> None:
            self.cached: dict[str, object] | None = None

        def get(self) -> dict[str, object] | None:
            tx_states.append(active_session[0].in_transaction())
            return None

        def set(self, config: dict[str, object]) -> None:
            self.cached = config

        def delete(self) -> None:
            self.cached = None

    fake_encrypter = ProviderConfigEncrypter(
        tenant_id="tenant-1",
        config=[],
        provider_config_cache=_RecordingCache(),
    )

    monkeypatch.setattr(
        "services.tools.api_tools_manage_service.ToolLabelManager.get_tool_labels",
        lambda _controller: ["search"],
    )
    monkeypatch.setattr(
        "services.tools.api_tools_manage_service.create_tool_provider_encrypter",
        lambda **_kwargs: (fake_encrypter, NoOpProviderCredentialCache()),
    )
    monkeypatch.setattr(ToolTransformService, "repack_provider", lambda **_kwargs: None)

    with sqlite_session_factory() as read_session:
        active_session.append(read_session)
        entries = ApiToolManageService.load_api_tool_entries("tenant-1", session=read_session)
    providers = ApiToolManageService.hydrate_api_tool_entries("tenant-1", entries)

    assert tx_states == [False]
    assert len(providers) == 1
    assert providers[0].name == "listed-provider"
    assert providers[0].author == user.name
    assert providers[0].labels == ["search"]
    assert [t.name for t in providers[0].tools] == ["list_items"]


def test_delete_api_tool_provider_deletes_persisted_row_with_session_factory(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _, provider = _persist_api_provider(sqlite_session, name="delete-provider")
    provider_id = provider.id

    result = ApiToolManageService.delete_api_tool_provider(
        "user-1", "tenant-1", "delete-provider", session_factory=sqlite_session_factory
    )
    sqlite_session.expire_all()

    assert result == {"result": "success"}
    assert sqlite_session.get(ApiToolProvider, provider_id) is None
