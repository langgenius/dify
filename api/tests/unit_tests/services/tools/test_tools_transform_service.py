import json
from collections.abc import Callable
from copy import deepcopy
from datetime import UTC, datetime
from unittest.mock import Mock, patch

import pytest
from pydantic import JsonValue
from pytest_mock import MockerFixture
from sqlalchemy.orm import Session

from core.mcp.types import Tool as MCPTool
from core.tools.entities.api_entities import ToolProviderApiEntity
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import (
    ApiProviderSchemaType,
    ToolParameter,
    ToolProviderEntity,
    ToolProviderIdentity,
    ToolProviderType,
)
from core.tools.workflow_as_tool.provider import WorkflowToolProviderController
from models.account import Account
from models.tools import ApiToolProvider, MCPToolProvider
from services.tools.tools_transform_service import ToolTransformService
from tests.tool_fixtures import make_runtime_tool

MODULE = "services.tools.tools_transform_service"
FORM = ToolParameter.ToolParameterForm.FORM
LLM = ToolParameter.ToolParameterForm.LLM


@pytest.fixture
def mcp_provider(sqlite_session: Session) -> MCPToolProvider:
    """Persist a fully configured MCP provider together with its owning account."""
    user = Account(name="Test User", email="user@example.com")
    sqlite_session.add(user)
    sqlite_session.flush()
    provider = MCPToolProvider(
        name="Test MCP Provider",
        server_identifier="server-identifier-456",
        server_url="https://example.com",
        server_url_hash="hash",
        icon="icon",
        tenant_id="tenant-id",
        user_id=user.id,
        authed=True,
        timeout=30,
        sse_read_timeout=300,
    )
    provider.id = "provider-id-123"
    provider.updated_at = datetime.fromtimestamp(1234567890, UTC)
    sqlite_session.add(provider)
    sqlite_session.commit()
    return provider


class TestMcpToolToUserTool:
    def test_uses_account_name_title_and_description(
        self, mcp_provider: MCPToolProvider, sqlite_session: Session
    ) -> None:
        """A null title (Exa's MCP server, langgenius/dify#42453) or an absent one falls back to the tool name."""
        no_parameters: dict[str, JsonValue] = {"type": "object", "properties": {}}
        tools = [
            MCPTool(name="tool1", description=None, inputSchema=no_parameters),
            MCPTool(name="search_web", title=None, description="Search the web", inputSchema=no_parameters),
            MCPTool(name="get_content", description="Fetch page content", inputSchema=no_parameters),
            MCPTool(name="find", title="Find Pages", description="Find a page", inputSchema=no_parameters),
        ]
        # name, author, English and Chinese label, English and Chinese description
        expected = [
            ("tool1", "Test User", "tool1", "tool1", "", ""),
            ("search_web", "Test User", "search_web", "search_web", "Search the web", "Search the web"),
            ("get_content", "Test User", "get_content", "get_content", "Fetch page content", "Fetch page content"),
            ("find", "Test User", "Find Pages", "Find Pages", "Find a page", "Find a page"),
        ]

        def convert(selected: list[MCPTool]) -> list[tuple[str, str, str, str | None, str, str | None]]:
            return [
                (
                    tool.name,
                    tool.author,
                    tool.label.en_US,
                    tool.label.zh_Hans,
                    tool.description.en_US,
                    tool.description.zh_Hans,
                )
                for tool in ToolTransformService.mcp_tool_to_user_tool(mcp_provider, selected, session=sqlite_session)
            ]

        assert convert(tools) == expected
        assert [convert([tool]) for tool in tools] == [[row] for row in expected]

    def test_missing_account_is_anonymous(self, mcp_provider: MCPToolProvider, sqlite_session: Session) -> None:
        mcp_provider.user_id = "00000000-0000-4000-8000-000000000099"
        sqlite_session.commit()
        tools = [MCPTool(name="tool1", description="Test tool", inputSchema={"type": "object", "properties": {}})]

        result = ToolTransformService.mcp_tool_to_user_tool(mcp_provider, tools, session=sqlite_session)

        assert [tool.author for tool in result] == ["Anonymous"]

    def test_converts_each_input_schema(self, mcp_provider: MCPToolProvider, sqlite_session: Session) -> None:
        options: dict[str, JsonValue] = {
            "type": "array",
            "items": {"type": "string"},
            "description": "List of options",
        }
        complex_tool = MCPTool(
            name="complex_tool",
            description="A tool with complex parameters",
            inputSchema={
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Input text"},
                    "count": {"type": "integer", "description": "Number of items", "minimum": 1, "maximum": 100},
                    "options": deepcopy(options),
                },
                "required": ["text"],
            },
        )
        simple_tool = MCPTool(
            name="tool2",
            description=None,
            inputSchema={"type": "object", "properties": {"param1": {"type": "string", "description": "A parameter"}}},
        )

        result = ToolTransformService.mcp_tool_to_user_tool(
            mcp_provider, [complex_tool, simple_tool], session=sqlite_session
        )

        parameters = [
            [(p.name, p.type.value, p.required, p.llm_description, p.input_schema) for p in tool.parameters or []]
            for tool in result
        ]
        assert parameters == [
            [
                ("text", "string", True, "Input text", None),
                ("count", "number", False, "Number of items", None),
                ("options", "array", False, "List of options", options),
            ],
            [("param1", "string", False, "A parameter", None)],
        ]


@pytest.mark.parametrize(
    ("optional_fields", "description", "configuration", "original_headers"),
    [
        pytest.param({}, None, None, None, id="minimal"),
        pytest.param(
            {
                "configuration": {"timeout": "12.5", "sse_read_timeout": "345"},
                "original_headers": {"Authorization": "Bearer secret-token"},
            },
            "Tool description",
            {"timeout": 12.5, "sse_read_timeout": 345},
            {"Authorization": "Bearer secret-token"},
            id="full",
        ),
    ],
)
def test_mcp_provider_to_user_provider(
    mcp_provider: MCPToolProvider,
    mocker: MockerFixture,
    sqlite_session: Session,
    optional_fields: dict[str, JsonValue],
    description: str | None,
    configuration: dict[str, float] | None,
    original_headers: dict[str, str] | None,
) -> None:
    mcp_provider.tools = json.dumps([{"name": "tool1", "description": description, "inputSchema": {}}])
    sqlite_session.commit()

    def to_api_response(*, user_name: str | None, include_sensitive: bool) -> dict[str, object]:
        response: dict[str, object] = {
            "name": "Test MCP Provider",
            "type": ToolProviderType.MCP,
            "is_team_authorization": True,
            "server_url": "https://*****.com/mcp",
            "provider_icon": "icon.png",
            "masked_headers": {"Authorization": "Bearer *****"},
            "updated_at": 1234567890,
            "labels": list[str](),
            "author": user_name or "Anonymous",
            "description": I18nObject(en_US="Test MCP Provider Description", zh_Hans="Test MCP Provider Description"),
            "icon": "icon.png",
            "label": I18nObject(en_US="Test MCP Provider", zh_Hans="Test MCP Provider"),
            "masked_credentials": dict[str, str](),
            **optional_fields,
        }
        if not include_sensitive:
            response.pop("original_headers", None)
        return response

    # Mock to_entity to isolate the API response shape without tenant key setup.
    mock_entity = Mock()
    mock_entity.to_api_response.side_effect = to_api_response
    mocker.patch.object(mcp_provider, "to_entity", return_value=mock_entity)

    result = ToolTransformService.mcp_provider_to_user_provider(mcp_provider, session=sqlite_session)

    assert result.id == "provider-id-123"
    assert result.name == "Test MCP Provider"
    assert result.author == "Test User"
    assert result.type == ToolProviderType.MCP
    assert result.is_team_authorization is True
    assert result.server_url == "https://*****.com/mcp"
    assert result.server_identifier == "server-identifier-456"
    assert (result.configuration.model_dump() if result.configuration else None) == configuration
    assert result.masked_headers == {"Authorization": "Bearer *****"}
    assert result.original_headers == original_headers
    tools = [(tool.name, tool.author, tool.description.en_US, tool.description.zh_Hans) for tool in result.tools]
    assert tools == [("tool1", "Test User", description or "", description or "")]

    without_secrets = ToolTransformService.mcp_provider_to_user_provider(
        mcp_provider, include_sensitive=False, session=sqlite_session
    )
    assert without_secrets.original_headers is None


class TestConvertMcpSchemaToParameter:
    def test_simple_object_schema(self) -> None:
        params = ToolTransformService.convert_mcp_schema_to_parameter(
            {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"},
                    "count": {"type": "integer", "description": "Result count"},
                    "undescribed": {"type": "string"},
                },
                "required": ["query"],
            }
        )

        assert [(p.name, p.type.value, p.required, p.llm_description) for p in params] == [
            ("query", "string", True, "Search query"),
            ("count", "number", False, "Result count"),
            ("undescribed", "string", False, ""),
        ]

    @pytest.mark.parametrize("schema", [{"type": "string"}, {"type": "object"}])
    def test_schema_without_object_properties_returns_empty(self, schema: dict[str, JsonValue]) -> None:
        assert ToolTransformService.convert_mcp_schema_to_parameter(schema) == []

    @pytest.mark.parametrize(
        ("prop", "expected_type", "keeps_schema"),
        [
            ({"type": "float"}, "number", False),
            ({"type": "null"}, "string", False),
            ({"type": ["null"]}, "string", False),
            ({"type": "array", "description": "Items", "items": {"type": "string"}}, "array", True),
            # Nullable and composed object schemas keep the object type and the raw schema.
            ({"anyOf": [{"type": "object"}, {"type": "null"}], "description": "检索模型配置"}, "object", True),
            ({"oneOf": [{"type": "object"}, {"type": "null"}], "description": "检索模型配置"}, "object", True),
            ({"allOf": [{"type": "object"}, {"properties": {"top_k": {"type": "integer"}}}]}, "object", True),
            (
                {
                    "allOf": [
                        {"type": "object", "properties": {"enabled": {"type": "boolean"}}, "required": ["enabled"]},
                        {
                            "type": "object",
                            "properties": {"priority": {"type": "integer", "minimum": 1, "maximum": 10}},
                            "required": ["priority"],
                        },
                    ],
                    "description": "Config must match all schemas (allOf)",
                },
                "object",
                True,
            ),
            # Unions of several types keep the raw schema; the first type wins.
            ({"anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]}, "string", True),
            ({"anyOf": [{"type": "array", "items": {"type": "string"}}, {"type": "string"}]}, "array", True),
            ({"oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]}, "string", True),
            ({"oneOf": [{"type": "array", "items": {"type": "string"}}, {"type": "string"}]}, "array", True),
            ({"type": ["string", "array"], "items": {"type": "string"}}, "string", True),
            ({"type": ["array", "string"], "items": {"type": "string"}}, "array", True),
            ({"type": ["string", "array", "null"]}, "string", True),
            # Unions that accept a single type do not.
            ({"type": ["string", "null"]}, "string", False),
            ({"anyOf": [{"type": "string"}, {"type": "null"}]}, "string", False),
            ({"oneOf": [{"type": "null"}, {"type": "string"}]}, "string", False),
            ({"oneOf": [{"type": "integer"}, {"type": "number"}]}, "number", False),
        ],
    )
    def test_property_type_and_input_schema(
        self, prop: dict[str, JsonValue], expected_type: str, keeps_schema: bool
    ) -> None:
        expected = [("value", expected_type, deepcopy(prop) if keeps_schema else None)]
        schemas: list[dict[str, JsonValue]] = [
            {"type": "object", "properties": {"value": prop}},
            {"type": "object", "properties": {"value": prop}, "required": []},
        ]

        for schema in schemas:
            params = ToolTransformService.convert_mcp_schema_to_parameter(schema)
            assert [(p.name, p.type.value, p.input_schema) for p in params] == expected

    def test_limits_recursive_schema_depth(self) -> None:
        """Self-referential composed schemas should stop resolving after the configured max depth."""
        recursive_property: dict[str, object] = {"description": "Recursive schema"}
        recursive_property["anyOf"] = [recursive_property]

        params = ToolTransformService.convert_mcp_schema_to_parameter(
            {"type": "object", "properties": {"recursive_config": recursive_property}}
        )

        assert [(p.name, p.type.value, p.input_schema) for p in params] == [("recursive_config", "string", None)]

    def test_local_refs_to_defs_are_inlined(self) -> None:
        """Pydantic-model arguments (MCP Python SDK, FastMCP) come as $defs + $ref and must keep their fields."""
        schema: dict[str, object] = {
            "type": "object",
            "properties": {"request": {"$ref": "#/$defs/SearchRequest"}},
            "required": ["request"],
            "$defs": {
                "DateRange": {
                    "type": "object",
                    "properties": {"start": {"type": "string"}, "end": {"type": "string"}},
                    "required": ["start", "end"],
                },
                "SearchRequest": {
                    "type": "object",
                    "properties": {
                        "customer_id": {"type": "string", "description": "Customer to search"},
                        "period": {"$ref": "#/$defs/DateRange", "description": "Order dates"},
                    },
                    "required": ["customer_id", "period"],
                },
            },
        }

        param = ToolTransformService.convert_mcp_schema_to_parameter(schema)[0]

        assert param.name == "request"
        assert param.required is True
        assert param.type == ToolParameter.ToolParameterType.OBJECT
        assert param.input_schema == {
            "type": "object",
            "properties": {
                "customer_id": {"type": "string", "description": "Customer to search"},
                "period": {
                    "type": "object",
                    "properties": {"start": {"type": "string"}, "end": {"type": "string"}},
                    "required": ["start", "end"],
                    "description": "Order dates",
                },
            },
            "required": ["customer_id", "period"],
        }

    def test_local_refs_to_definitions_and_inside_unions_are_inlined(self) -> None:
        schema: dict[str, object] = {
            "type": "object",
            "properties": {
                "tags": {"anyOf": [{"type": "array", "items": {"$ref": "#/definitions/Tag"}}, {"type": "null"}]}
            },
            "definitions": {"Tag": {"type": "string", "enum": ["a", "b"]}},
        }

        param = ToolTransformService.convert_mcp_schema_to_parameter(schema)[0]

        assert param.type == ToolParameter.ToolParameterType.ARRAY
        assert param.input_schema == {
            "anyOf": [{"type": "array", "items": {"type": "string", "enum": ["a", "b"]}}, {"type": "null"}]
        }

    def test_recursive_and_unknown_refs_are_dropped(self) -> None:
        schema: dict[str, object] = {
            "type": "object",
            "properties": {"tree": {"$ref": "#/$defs/Node"}, "other": {"$ref": "#/$defs/Missing"}},
            "$defs": {
                "Node": {
                    "type": "object",
                    "properties": {"children": {"type": "array", "items": {"$ref": "#/$defs/Node"}}},
                }
            },
        }

        tree, other = ToolTransformService.convert_mcp_schema_to_parameter(schema)

        assert tree.type == ToolParameter.ToolParameterType.OBJECT
        assert tree.input_schema == {
            "type": "object",
            "properties": {"children": {"type": "array", "items": {}}},
        }
        assert other.type == ToolParameter.ToolParameterType.STRING
        assert other.input_schema is None

    def test_ref_pointing_inside_a_definition_is_resolved(self) -> None:
        schema: dict[str, object] = {
            "type": "object",
            "properties": {
                "shipping": {"$ref": "#/$defs/Order/properties/address"},
                "billing": {"$ref": "#/definitions/Order/properties/address"},
            },
            "$defs": {
                "Order": {
                    "type": "object",
                    "properties": {
                        "address": {
                            "type": "object",
                            "properties": {"city": {"type": "string"}},
                            "required": ["city"],
                        }
                    },
                }
            },
            "definitions": {"Order": {"type": "object", "properties": {"address": {"type": "integer"}}}},
        }

        shipping, billing = ToolTransformService.convert_mcp_schema_to_parameter(schema)

        assert shipping.type == ToolParameter.ToolParameterType.OBJECT
        assert shipping.input_schema == {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        }
        assert billing.type == ToolParameter.ToolParameterType.NUMBER

    def test_ref_to_a_non_defs_local_pointer_is_resolved(self) -> None:
        schema: dict[str, object] = {
            "type": "object",
            "properties": {
                "a": {"type": "array", "items": {"type": "integer"}},
                "b": {"$ref": "#/properties/a"},
            },
        }

        _, b = ToolTransformService.convert_mcp_schema_to_parameter(schema)

        assert b.type == ToolParameter.ToolParameterType.ARRAY
        assert b.input_schema == {"type": "array", "items": {"type": "integer"}}

    def test_ref_with_json_pointer_escapes_is_resolved(self) -> None:
        schema: dict[str, object] = {
            "type": "object",
            "properties": {
                "slash": {"$ref": "#/$defs/a~1b"},
                "tilde": {"$ref": "#/$defs/c~0d"},
                "nested": {"$ref": "#/$defs/a~1b/properties/x~1y"},
            },
            "$defs": {
                "a/b": {"type": "object", "properties": {"x/y": {"type": "boolean"}}},
                "c~d": {"type": "integer"},
            },
        }

        slash, tilde, nested = ToolTransformService.convert_mcp_schema_to_parameter(schema)

        assert slash.input_schema == {"type": "object", "properties": {"x/y": {"type": "boolean"}}}
        assert tilde.type == ToolParameter.ToolParameterType.NUMBER
        assert nested.type == ToolParameter.ToolParameterType.BOOLEAN

    def test_ref_siblings_are_merged_with_the_target(self) -> None:
        schema: dict[str, object] = {
            "type": "object",
            "properties": {
                "item": {
                    "$ref": "#/$defs/Base",
                    "description": "sibling wins",
                    "properties": {"extra": {"type": "string"}},
                    "required": ["extra"],
                }
            },
            "$defs": {
                "Base": {
                    "type": "object",
                    "description": "base description",
                    "properties": {"id": {"type": "integer"}},
                    "required": ["id"],
                }
            },
        }

        (item,) = ToolTransformService.convert_mcp_schema_to_parameter(schema)

        assert item.type == ToolParameter.ToolParameterType.OBJECT
        assert item.llm_description == "sibling wins"
        assert item.input_schema is not None
        assert item.input_schema["type"] == "object"
        assert item.input_schema["description"] == "sibling wins"
        assert item.input_schema["properties"] == {"id": {"type": "integer"}, "extra": {"type": "string"}}
        assert sorted(item.input_schema["required"]) == ["extra", "id"]

    def test_ref_sibling_pointing_at_the_same_definition_is_inlined(self) -> None:
        schema: dict[str, object] = {
            "type": "object",
            "properties": {
                "office": {"$ref": "#/$defs/Address"},
                "shipping": {
                    "$ref": "#/$defs/Address",
                    "properties": {"billing": {"$ref": "#/$defs/Address"}},
                },
            },
            "$defs": {
                "Address": {
                    "type": "object",
                    "properties": {"city": {"type": "string"}},
                    "required": ["city"],
                }
            },
        }
        address = {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}

        office, shipping = ToolTransformService.convert_mcp_schema_to_parameter(schema)

        assert office.input_schema == address
        assert shipping.input_schema == {
            "type": "object",
            "properties": {"city": {"type": "string"}, "billing": address},
            "required": ["city"],
        }

    def test_arguments_named_defs_or_definitions_are_kept(self) -> None:
        schema: dict[str, object] = {
            "type": "object",
            "properties": {
                "$defs": {"type": "string", "description": "a real argument"},
                "definitions": {"type": "array", "items": {"type": "integer"}},
                "ref": {"$ref": "#/$defs/Name"},
            },
            "required": ["$defs"],
            "$defs": {"Name": {"type": "string"}},
            "definitions": {"Other": {"type": "integer"}},
        }

        params = ToolTransformService.convert_mcp_schema_to_parameter(schema)

        assert [(p.name, p.type.value, p.required, p.input_schema) for p in params] == [
            ("$defs", "string", True, None),
            ("definitions", "array", False, {"type": "array", "items": {"type": "integer"}}),
            ("ref", "string", False, None),
        ]


def _parameter(name: str, label: str, form: ToolParameter.ToolParameterForm) -> ToolParameter:
    return ToolParameter(
        name=name,
        label=I18nObject(en_US=label),
        human_description=I18nObject(en_US=label),
        type=ToolParameter.ToolParameterType.STRING,
        form=form,
    )


@pytest.mark.parametrize(
    ("base_names", "runtime_forms", "expected"),
    [
        pytest.param(
            ["param1", "param2"],
            {"param1": FORM},
            [("param1", "Runtime param1"), ("param2", "Base param2")],
            id="override",
        ),
        pytest.param(
            ["param1"],
            {"param1": FORM, "runtime_only": FORM},
            [("param1", "Runtime param1"), ("runtime_only", "Runtime runtime_only")],
            id="additional_form",
        ),
        pytest.param(
            ["param1"], {"param1": FORM, "llm_param": LLM}, [("param1", "Runtime param1")], id="additional_llm"
        ),
        pytest.param(["param1"], {"param1": LLM}, [("param1", "Base param1")], id="same_name_other_form"),
        pytest.param([], {}, [], id="empty"),
        pytest.param(None, {}, [], id="none"),
        pytest.param(
            ["param3", "param1", "param4"],
            {"param1": FORM, "param2": FORM},
            [
                ("param3", "Base param3"),
                ("param1", "Runtime param1"),
                ("param4", "Base param4"),
                ("param2", "Runtime param2"),
            ],
            id="order",
        ),
    ],
)
def test_convert_tool_merges_runtime_parameters(
    base_names: list[str] | None,
    runtime_forms: dict[str, ToolParameter.ToolParameterForm],
    expected: list[tuple[str, str]],
) -> None:
    tool = make_runtime_tool(
        base_params=None if base_names is None else [_parameter(name, f"Base {name}", FORM) for name in base_names],
        runtime_params=[_parameter(name, f"Runtime {name}", form) for name, form in runtime_forms.items()],
    )

    result = ToolTransformService.convert_tool_entity_to_api_entity(tool, "test_tenant", None)

    assert result.author == "test_author"
    assert result.name == "test_tool"
    assert result.parameters is not None
    assert [(p.name, p.label.en_US) for p in result.parameters] == expected


class TestWorkflowProviderToUserProvider:
    @staticmethod
    def _controller(provider_id: str, prefix: str, icon_dark: dict[str, str] | None) -> WorkflowToolProviderController:
        return WorkflowToolProviderController(
            provider_id=provider_id,
            entity=ToolProviderEntity(
                # Retain legacy emoji mappings accepted by the API transformation.
                identity=ToolProviderIdentity.model_construct(
                    author=f"{prefix}_author",
                    name=f"{prefix}_workflow_tool",
                    description=I18nObject(en_US=f"{prefix} description"),
                    icon={"type": "emoji", "content": "⚙️"},  # pyrefly: ignore[bad-argument-type]
                    icon_dark=icon_dark,  # pyrefly: ignore[bad-argument-type]
                    label=I18nObject(en_US=f"{prefix} Workflow Tool"),
                ),
            ),
        )

    def test_preserves_all_fields(self) -> None:
        result = ToolTransformService.workflow_provider_to_user_provider(
            provider_controller=self._controller("provider_456", "another", {"type": "emoji", "content": "🔧"}),
            labels=["automation", "workflow"],
            workflow_app_id="app_456",
        )

        assert result.id == "provider_456"
        assert result.author == "another_author"
        assert result.name == "another_workflow_tool"
        assert result.description.en_US == "another description"
        assert result.description.zh_Hans == "another description"
        assert result.icon == {"type": "emoji", "content": "⚙️"}
        assert result.icon_dark == {"type": "emoji", "content": "🔧"}
        assert result.label.en_US == "another Workflow Tool"
        assert result.label.zh_Hans == "another Workflow Tool"
        assert result.type == ToolProviderType.WORKFLOW
        assert result.workflow_app_id == "app_456"
        assert result.labels == ["automation", "workflow"]
        assert result.masked_credentials == {}
        assert result.is_team_authorization is True
        assert result.allow_delete is True
        assert result.plugin_id is None
        assert result.plugin_unique_identifier is None
        assert result.tools == []

    def test_optional_arguments(self) -> None:
        controller = self._controller("provider_123", "test", None)
        convert = ToolTransformService.workflow_provider_to_user_provider

        results = [
            convert(provider_controller=controller, labels=["label1", "label2"], workflow_app_id="app_123"),
            convert(provider_controller=controller, labels=["label1"]),
            convert(provider_controller=controller, labels=None, workflow_app_id=None),
        ]

        assert [(result.workflow_app_id, result.labels) for result in results] == [
            ("app_123", ["label1", "label2"]),
            (None, ["label1"]),
            (None, []),
        ]
        for result in results:
            assert (result.id, result.author, result.name) == ("provider_123", "test_author", "test_workflow_tool")
            assert result.icon_dark == ""


class TestGetToolProviderIconUrl:
    @pytest.mark.parametrize(
        ("console_api_url", "provider_name", "expected"),
        [
            (
                "https://app.dify.ai",
                "google",
                "https://app.dify.ai/console/api/workspaces/current/tool-provider/builtin/google/icon",
            ),
            (None, "slack", "/console/api/workspaces/current/tool-provider/builtin/slack/icon"),
        ],
    )
    def test_builtin_provider_returns_console_url(
        self,
        config_overrides: Callable[..., None],
        console_api_url: str | None,
        provider_name: str,
        expected: str,
    ) -> None:
        config_overrides(CONSOLE_API_URL=console_api_url)

        assert ToolTransformService.get_tool_provider_icon_url("builtin", provider_name, "icon.png") == expected

    @pytest.mark.parametrize(
        ("provider_type", "icon", "expected"),
        [
            ("api", '{"background": "#fff", "content": "A"}', {"background": "#fff", "content": "A"}),
            ("api", {"background": "#000", "content": "B"}, {"background": "#000", "content": "B"}),
            ("api", "not-json", {"background": "#252525", "content": "\ud83d\ude01"}),
            ("workflow", {"background": "#123", "content": "W"}, {"background": "#123", "content": "W"}),
            ("mcp", "icon-value", "icon-value"),
            ("unknown", "i", ""),
        ],
        ids=["api_json", "api_mapping", "api_invalid", "workflow", "mcp", "unknown"],
    )
    def test_other_provider_icons(
        self, provider_type: str, icon: str | dict[str, str], expected: str | dict[str, str]
    ) -> None:
        assert ToolTransformService.get_tool_provider_icon_url(provider_type, "provider", icon) == expected


class TestRepackProvider:
    def test_repacks_dict_provider_icon(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(CONSOLE_API_URL="https://app.dify.ai")
        builtin: dict[str, JsonValue] = {"type": "builtin", "name": "google", "icon": "old"}
        api: dict[str, JsonValue] = {
            "type": "api",
            "name": "weather",
            "icon": '{"background": "#fff", "content": "A"}',
        }

        ToolTransformService.repack_provider("t1", builtin)
        ToolTransformService.repack_provider("t1", api)

        assert builtin == {
            "type": "builtin",
            "name": "google",
            "icon": "https://app.dify.ai/console/api/workspaces/current/tool-provider/builtin/google/icon",
        }
        assert api == {"type": "api", "name": "weather", "icon": {"background": "#fff", "content": "A"}}

    @pytest.mark.parametrize(
        ("provider_type", "icon", "icon_dark", "expected", "expected_dark"),
        [
            (
                ToolProviderType.BUILT_IN,
                "icon.svg",
                "dark.svg",
                "/console/api/workspaces/current/tool-provider/builtin/slack/icon",
                "/console/api/workspaces/current/tool-provider/builtin/slack/icon",
            ),
            (
                ToolProviderType.API,
                '{"background": "#fff", "content": "A"}',
                '{"background": "#000", "content": "B"}',
                {"background": "#fff", "content": "A"},
                {"background": "#000", "content": "B"},
            ),
        ],
        ids=["builtin", "api"],
    )
    def test_repacks_tool_provider_api_entity_without_plugin(
        self,
        config_overrides: Callable[..., None],
        provider_type: ToolProviderType,
        icon: str,
        icon_dark: str,
        expected: str | dict[str, str],
        expected_dark: str | dict[str, str],
    ) -> None:
        config_overrides(CONSOLE_API_URL=None)
        entity = ToolProviderApiEntity(
            id="slack-id",
            author="test_author",
            name="slack",
            description=I18nObject(en_US="Slack"),
            label=I18nObject(en_US="Slack"),
            type=provider_type,
            plugin_id=None,
            icon=icon,
            icon_dark=icon_dark,
        )

        ToolTransformService.repack_provider("t1", entity)

        assert entity.icon == expected
        assert entity.icon_dark == expected_dark


@pytest.mark.parametrize(
    ("auth_type", "credential_names"),
    [
        ("api_key_header", ["auth_type", "api_key_header", "api_key_value", "api_key_header_prefix"]),
        ("api_key_query", ["auth_type", "api_key_query_param", "api_key_value"]),
        # Stored by older versions; still means the header.
        ("api_key", ["auth_type", "api_key_header", "api_key_value", "api_key_header_prefix"]),
        ("something_else", ["auth_type"]),
    ],
)
def test_api_provider_to_controller_maps_auth_type(
    sqlite_session: Session, auth_type: str, credential_names: list[str]
) -> None:
    user = Account(name="Test User", email="user@example.com")
    sqlite_session.add(user)
    sqlite_session.flush()
    db_provider = ApiToolProvider(
        name="Test API Provider",
        icon='{"background": "#000", "content": "A"}',
        schema="{}",
        schema_type_str=ApiProviderSchemaType.OPENAPI,
        user_id=user.id,
        tenant_id="00000000-0000-0000-0000-000000000002",
        description="Test API tool provider",
        tools_str="[]",
        credentials_str=json.dumps({"auth_type": auth_type}),
    )
    sqlite_session.add(db_provider)
    sqlite_session.commit()

    with patch(f"{MODULE}.db.session", return_value=sqlite_session):
        controller = ToolTransformService.api_provider_to_controller(db_provider)

    assert controller.entity.identity.author == "Test User"
    assert [c.name for c in controller.entity.credentials_schema] == credential_names
