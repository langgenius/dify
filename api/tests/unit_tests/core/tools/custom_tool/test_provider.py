"""Tests for custom API tool providers with persisted provider lookup state."""

from __future__ import annotations

import json
from uuid import uuid4

import pytest
from sqlalchemy import delete
from sqlalchemy.orm import Session, sessionmaker

from core.tools.custom_tool.tool import ApiTool
from core.tools.entities.tool_bundle import ApiToolBundle
from core.tools.entities.tool_entities import ApiProviderAuthType, ApiProviderSchemaType, ToolProviderType
from core.tools.errors import ToolProviderNotFoundError
from models.tools import ApiToolProvider
from repositories.tools.provider_repository import ToolProviderRepository
from services.tools.api.provider import ApiToolProviderController
from services.tools.tool_manager import ToolManager


def _tool_bundle() -> ApiToolBundle:
    return ApiToolBundle(
        server_url="https://api.example.com/items",
        method="GET",
        summary="List items",
        operation_id="list_items",
        parameters=[],
        author="author",
        openapi={"parameters": []},
    )


def _db_provider() -> ApiToolProvider:
    provider = ApiToolProvider(
        name="provider-a",
        icon="icon.svg",
        schema="{}",
        schema_type_str=ApiProviderSchemaType.OPENAPI,
        user_id="",
        tenant_id="tenant-1",
        description="desc",
        tools_str=json.dumps([_tool_bundle().model_dump(mode="json")]),
        credentials_str='{"auth_type":"none"}',
    )
    provider.id = "provider-id"
    return provider


def _persist_provider(session: Session, *, tenant_id: str, name: str = "provider-a") -> ApiToolProvider:
    bundle = _tool_bundle()
    provider = ApiToolProvider(
        name=name,
        icon="icon.svg",
        schema="{}",
        schema_type_str=ApiProviderSchemaType.OPENAPI,
        user_id=str(uuid4()),
        tenant_id=tenant_id,
        description="desc",
        tools_str=json.dumps([bundle.model_dump(mode="json")]),
        credentials_str='{"auth_type":"none"}',
    )
    session.add(provider)
    session.commit()
    return provider


def test_api_tool_provider_from_provider_and_parse_tool_bundle(sqlite_session: Session) -> None:
    controller = ApiToolProviderController.from_provider(
        _db_provider(), ApiProviderAuthType.API_KEY_HEADER, author="test"
    )
    assert controller.provider_type == ToolProviderType.API
    assert any(c.name == "api_key_value" for c in controller.entity.credentials_schema)

    tool = controller._parse_tool_bundle(_db_provider().tools[0])
    assert isinstance(tool, ApiTool)
    assert tool.entity.identity.provider == "provider-id"


def test_api_tool_provider_from_provider_query_auth_and_none_auth(sqlite_session: Session) -> None:
    query_controller = ApiToolProviderController.from_provider(
        _db_provider(), ApiProviderAuthType.API_KEY_QUERY, author="test"
    )
    assert any(c.name == "api_key_query_param" for c in query_controller.entity.credentials_schema)

    none_controller = ApiToolProviderController.from_provider(_db_provider(), ApiProviderAuthType.NONE, author="test")
    assert [c.name for c in none_controller.entity.credentials_schema] == ["auth_type"]


def test_api_tool_provider_load_get_tools_and_get_tool(sqlite_session: Session) -> None:
    controller = ApiToolProviderController.from_provider(_db_provider(), ApiProviderAuthType.NONE, author="test")
    loaded = controller.load_bundled_tools(_db_provider().tools)
    assert len(loaded) == 1

    assert isinstance(controller.get_tool("list_items"), ApiTool)

    with pytest.raises(ValueError, match="not found"):
        controller.get_tool("missing")

    # Return cached tools without querying database.
    cached = controller.get_tools("tenant-1")
    assert len(cached) == 1

    tenant_id = str(uuid4())
    provider = _persist_provider(sqlite_session, tenant_id=tenant_id)
    foreign_tenant = str(uuid4())
    _persist_provider(sqlite_session, tenant_id=foreign_tenant)
    providers = ToolProviderRepository(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False))
    controller, _ = ToolManager.get_api_provider_controller(tenant_id, provider.id, tool_providers=providers)
    assert [tool.entity.identity.provider for tool in controller.get_tools(tenant_id)] == [provider.id]
    with pytest.raises(ToolProviderNotFoundError):
        ToolManager.get_api_provider_controller(foreign_tenant, provider.id, tool_providers=providers)

    provider_id = provider.id
    sqlite_session.execute(delete(ApiToolProvider).where(ApiToolProvider.id == provider_id))
    sqlite_session.commit()
    with pytest.raises(ToolProviderNotFoundError):
        ToolManager.get_api_provider_controller(tenant_id, provider_id, tool_providers=providers)
