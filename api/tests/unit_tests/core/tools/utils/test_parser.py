from json.decoder import JSONDecodeError
from typing import Any, NotRequired, TypedDict
from unittest.mock import patch

import httpx
import pytest
from flask import Flask
from yaml import YAMLError

from core.tools.entities.tool_entities import ApiProviderSchemaType, ToolParameter
from core.tools.errors import ToolApiSchemaError, ToolNotSupportedError, ToolProviderNotFoundError
from core.tools.utils.parser import ApiBasedToolSchemaParser


@pytest.fixture
def app() -> Flask:
    app = Flask(__name__)
    return app


def test_parse_openapi_to_tool_bundle_operation_id(app: Flask) -> None:
    openapi = {
        "openapi": "3.0.0",
        "info": {"title": "Simple API", "version": "1.0.0"},
        "servers": [{"url": "http://localhost:3000"}],
        "paths": {
            "/": {
                "get": {
                    "summary": "Root endpoint",
                    "responses": {
                        "200": {
                            "description": "Successful response",
                        }
                    },
                }
            },
            "/api/resources": {
                "get": {
                    "summary": "Non-root endpoint without an operationId",
                    "responses": {
                        "200": {
                            "description": "Successful response",
                        }
                    },
                },
                "post": {
                    "summary": "Non-root endpoint with an operationId",
                    "operationId": "createResource",
                    "responses": {
                        "201": {
                            "description": "Resource created",
                        }
                    },
                },
            },
        },
    }
    with app.test_request_context():
        tool_bundles = ApiBasedToolSchemaParser.parse_openapi_to_tool_bundle(openapi)

    assert len(tool_bundles) == 3
    assert tool_bundles[0].operation_id == "<root>_get"
    assert tool_bundles[1].operation_id == "apiresources_get"
    assert tool_bundles[2].operation_id == "createResource"


def test_parse_openapi_to_tool_bundle_properties_all_of(app: Flask) -> None:
    openapi = {
        "openapi": "3.0.0",
        "info": {"title": "Simple API", "version": "1.0.0"},
        "servers": [{"url": "http://localhost:3000"}],
        "paths": {
            "/api/resource": {
                "get": {
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "$ref": "#/components/schemas/Request",
                                },
                            },
                        },
                        "required": True,
                    },
                },
            },
        },
        "components": {
            "schemas": {
                "Request": {
                    "type": "object",
                    "properties": {
                        "prop1": {
                            "enum": ["option1"],
                            "description": "desc prop1",
                            "allOf": [
                                {"$ref": "#/components/schemas/AllOfItem"},
                                {
                                    "enum": ["option2"],
                                },
                            ],
                        },
                    },
                },
                "AllOfItem": {
                    "type": "string",
                    "enum": ["option3"],
                    "description": "desc allOf item",
                },
            }
        },
    }
    with app.test_request_context():
        tool_bundles = ApiBasedToolSchemaParser.parse_openapi_to_tool_bundle(openapi)

    parameters = tool_bundles[0].parameters
    assert parameters is not None
    assert parameters[0].type == "string"
    assert parameters[0].llm_description == "desc prop1"
    # TODO: support enum in OpenAPI
    # assert set(tool_bundles[0].parameters[0].options) == {"option1", "option2", "option3"}


def test_parse_openapi_to_tool_bundle_default_value_type_casting(app: Flask) -> None:
    """
    Test that default values are properly cast to match parameter types.
    This addresses the issue where array default values like [] cause validation errors
    when parameter type is inferred as string/number/boolean.
    """
    openapi: dict[str, Any] = {
        "openapi": "3.0.0",
        "info": {"title": "Test API", "version": "1.0.0"},
        "servers": [{"url": "https://example.com"}],
        "paths": {
            "/product/create": {
                "post": {
                    "operationId": "createProduct",
                    "summary": "Create a product",
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "categories": {
                                            "description": "List of category identifiers",
                                            "default": [],
                                            "type": "array",
                                            "items": {"type": "string"},
                                        },
                                        "name": {
                                            "description": "Product name",
                                            "default": "Default Product",
                                            "type": "string",
                                        },
                                        "price": {"description": "Product price", "default": 0.0, "type": "number"},
                                        "available": {
                                            "description": "Product availability",
                                            "default": True,
                                            "type": "boolean",
                                        },
                                    },
                                }
                            }
                        }
                    },
                    "responses": {"200": {"description": "Default Response"}},
                }
            }
        },
    }

    with app.test_request_context():
        tool_bundles = ApiBasedToolSchemaParser.parse_openapi_to_tool_bundle(openapi)

    assert len(tool_bundles) == 1
    bundle = tool_bundles[0]
    parameters = bundle.parameters
    assert parameters is not None
    assert len(parameters) == 4

    # Find parameters by name
    params_by_name = {param.name: param for param in parameters}

    # Check categories parameter (array type with [] default)
    categories_param = params_by_name["categories"]
    assert categories_param.type == "array"  # Will be detected by _get_tool_parameter_type
    assert categories_param.default is None  # Array default [] is converted to None

    # Check name parameter (string type with string default)
    name_param = params_by_name["name"]
    assert name_param.type == "string"
    assert name_param.default == "Default Product"

    # Check price parameter (number type with number default)
    price_param = params_by_name["price"]
    assert price_param.type == "number"
    assert price_param.default == 0.0

    # Check available parameter (boolean type with boolean default)
    available_param = params_by_name["available"]
    assert available_param.type == "boolean"
    assert available_param.default is True


def test_sanitize_default_value_and_type_detection() -> None:
    assert ApiBasedToolSchemaParser._sanitize_default_value([]) is None
    assert ApiBasedToolSchemaParser._sanitize_default_value({}) is None
    assert ApiBasedToolSchemaParser._sanitize_default_value("ok") == "ok"

    assert (
        ApiBasedToolSchemaParser._get_tool_parameter_type({"format": "binary"}) == ToolParameter.ToolParameterType.FILE
    )
    assert (
        ApiBasedToolSchemaParser._get_tool_parameter_type({"type": "integer"}) == ToolParameter.ToolParameterType.NUMBER
    )
    assert (
        ApiBasedToolSchemaParser._get_tool_parameter_type({"schema": {"type": "boolean"}})
        == ToolParameter.ToolParameterType.BOOLEAN
    )
    assert (
        ApiBasedToolSchemaParser._get_tool_parameter_type({"type": "array", "items": {"format": "binary"}})
        == ToolParameter.ToolParameterType.FILES
    )
    assert (
        ApiBasedToolSchemaParser._get_tool_parameter_type({"type": "array", "items": {"type": "string"}})
        == ToolParameter.ToolParameterType.ARRAY
    )
    assert ApiBasedToolSchemaParser._get_tool_parameter_type({"type": "object"}) is None


def test_parse_openapi_to_tool_bundle_server_env_and_refs(app: Flask) -> None:
    openapi = {
        "openapi": "3.0.0",
        "info": {"title": "API", "version": "1.0.0", "description": "API description"},
        "servers": [
            {"url": "https://dev.example.com", "env": "dev"},
            {"url": "https://prod.example.com", "env": "prod"},
        ],
        "paths": {
            "/items": {
                "post": {
                    "description": "Create item",
                    "parameters": [
                        {"$ref": "#/components/parameters/token"},
                        {"name": "token", "schema": {"type": "string"}},
                    ],
                    "requestBody": {
                        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/ItemRequest"}}}
                    },
                }
            }
        },
        "components": {
            "parameters": {
                "token": {"name": "token", "required": True, "schema": {"type": "string"}},
            },
            "schemas": {
                "ItemRequest": {
                    "type": "object",
                    "required": ["age"],
                    "properties": {"age": {"type": "integer", "description": "Age", "default": 18}},
                }
            },
        },
    }

    extra_info: dict[str, Any] = {}
    warning: dict[str, Any] = {}
    with app.test_request_context(headers={"X-Request-Env": "prod"}):
        bundles = ApiBasedToolSchemaParser.parse_openapi_to_tool_bundle(openapi, extra_info=extra_info, warning=warning)

    assert len(bundles) == 1
    assert bundles[0].server_url == "https://prod.example.com/items"
    assert warning["duplicated_parameter"].startswith("Parameter token")
    assert extra_info["description"] == "API description"


def test_parse_openapi_to_tool_bundle_no_server_raises(app: Flask) -> None:
    openapi: dict[str, Any] = {"info": {"title": "x"}, "servers": [], "paths": {}}
    with app.test_request_context():
        with pytest.raises(ToolProviderNotFoundError, match="No server found"):
            ApiBasedToolSchemaParser.parse_openapi_to_tool_bundle(openapi)


def test_parse_openapi_yaml_to_tool_bundle_invalid_yaml(app: Flask) -> None:
    with app.test_request_context():
        with pytest.raises(ToolApiSchemaError, match="Invalid openapi yaml"):
            ApiBasedToolSchemaParser.parse_openapi_yaml_to_tool_bundle("null")


def test_parse_swagger_to_openapi_branches() -> None:
    with pytest.raises(ToolApiSchemaError, match="No server found"):
        ApiBasedToolSchemaParser.parse_swagger_to_openapi({"info": {}, "paths": {}})

    with pytest.raises(ToolApiSchemaError, match="No paths found"):
        ApiBasedToolSchemaParser.parse_swagger_to_openapi({"servers": [{"url": "https://x"}], "paths": {}})

    with pytest.raises(ToolApiSchemaError, match="No operationId found"):
        ApiBasedToolSchemaParser.parse_swagger_to_openapi(
            {
                "servers": [{"url": "https://x"}],
                "paths": {"/a": {"get": {"summary": "x", "responses": {}}}},
            }
        )

    warning: dict[str, Any] = {"seed": True}
    converted = ApiBasedToolSchemaParser.parse_swagger_to_openapi(
        {
            "servers": [{"url": "https://x"}],
            "paths": {"/a": {"get": {"operationId": "getA", "responses": {}}}},
            "definitions": {"A": {"type": "object"}},
        },
        warning=warning,
    )
    assert converted["openapi"] == "3.0.0"
    assert converted["components"]["schemas"]["A"]["type"] == "object"
    assert warning["missing_summary"].startswith("No summary or description found")


def test_parse_swagger_to_openapi_skips_path_level_parameters() -> None:
    """Swagger path items may carry non-operation keys like path-level parameters."""
    converted = ApiBasedToolSchemaParser.parse_swagger_to_openapi(
        {
            "servers": [{"url": "https://x"}],
            "paths": {
                "/items": {
                    "parameters": [{"name": "limit", "in": "query", "type": "integer"}],
                    "get": {"operationId": "listItems", "summary": "List items", "responses": {}},
                }
            },
        }
    )

    assert converted["paths"]["/items"]["get"]["operationId"] == "listItems"
    assert "parameters" not in converted["paths"]["/items"]


def test_parse_swagger_to_openapi_null_summary_does_not_crash() -> None:
    converted = ApiBasedToolSchemaParser.parse_swagger_to_openapi(
        {
            "servers": [{"url": "https://x"}],
            "paths": {"/a": {"get": {"operationId": "getA", "summary": None, "responses": {}}}},
        }
    )

    assert converted["paths"]["/a"]["get"]["summary"] == ""


def test_parse_openai_plugin_json_branches(app: Flask) -> None:
    with app.test_request_context():
        with pytest.raises(ToolProviderNotFoundError, match="Invalid openai plugin json"):
            ApiBasedToolSchemaParser.parse_openai_plugin_json_to_tool_bundle("{bad")

        with pytest.raises(ToolNotSupportedError, match="Only openapi is supported"):
            ApiBasedToolSchemaParser.parse_openai_plugin_json_to_tool_bundle(
                '{"api": {"url": "https://x", "type": "graphql"}}'
            )


def test_parse_openai_plugin_json_http_branches(app: Flask) -> None:
    with app.test_request_context():
        response = httpx.Response(500, stream=httpx.ByteStream(b""))
        assert not response.is_closed
        with patch("core.tools.utils.parser.ssrf_proxy.get", return_value=response):
            with pytest.raises(ToolProviderNotFoundError, match="cannot get openapi yaml"):
                ApiBasedToolSchemaParser.parse_openai_plugin_json_to_tool_bundle(
                    '{"api": {"url": "https://x", "type": "openapi"}}'
                )
        assert response.is_closed

        success_response = httpx.Response(200, text="openapi: 3.0.0")
        with (
            patch("core.tools.utils.parser.ssrf_proxy.get", return_value=success_response),
            patch.object(success_response, "close", wraps=success_response.close) as close,
        ):
            with patch(
                "core.tools.utils.parser.ApiBasedToolSchemaParser.parse_openapi_yaml_to_tool_bundle",
                return_value=["bundle"],
            ) as mock_parse:
                bundles = ApiBasedToolSchemaParser.parse_openai_plugin_json_to_tool_bundle(
                    '{"api": {"url": "https://x", "type": "openapi"}}'
                )
        assert bundles == ["bundle"]
        mock_parse.assert_called_once()
        close.assert_called_once_with()
        assert success_response.is_closed


def test_auto_parse_json_yaml_failure() -> None:
    with patch("core.tools.utils.parser.json_loads", side_effect=JSONDecodeError("bad", "x", 0)):
        with patch("core.tools.utils.parser.safe_load", side_effect=YAMLError("bad yaml")):
            with pytest.raises(ToolApiSchemaError, match="Invalid api schema, schema is neither json nor yaml"):
                ApiBasedToolSchemaParser.auto_parse_to_tool_bundle(":::")


def test_auto_parse_openapi_success() -> None:
    openapi_content = '{"openapi": "3.0.0", "servers": [{"url": "https://x"}], "info": {"title": "x"}, "paths": {}}'
    with patch(
        "core.tools.utils.parser.ApiBasedToolSchemaParser.parse_openapi_to_tool_bundle",
        return_value=["openapi-bundle"],
    ):
        bundles, schema_type = ApiBasedToolSchemaParser.auto_parse_to_tool_bundle(openapi_content)

    assert bundles == ["openapi-bundle"]
    assert schema_type == ApiProviderSchemaType.OPENAPI


def test_auto_parse_openapi_then_swagger() -> None:
    openapi_content = '{"openapi": "3.0.0", "servers": [{"url": "https://x"}], "info": {"title": "x"}, "paths": {}}'
    loaded_content: dict[str, Any] = {
        "openapi": "3.0.0",
        "servers": [{"url": "https://x"}],
        "info": {"title": "x"},
        "paths": {},
    }
    converted_swagger: dict[str, Any] = {
        "openapi": "3.0.0",
        "servers": [{"url": "https://x"}],
        "info": {"title": "x"},
        "paths": {},
    }

    with patch(
        "core.tools.utils.parser.ApiBasedToolSchemaParser.parse_openapi_to_tool_bundle",
        side_effect=[ToolApiSchemaError("openapi error"), ["swagger-bundle"]],
    ) as mock_parse_openapi:
        with patch(
            "core.tools.utils.parser.ApiBasedToolSchemaParser.parse_swagger_to_openapi",
            return_value=converted_swagger,
        ) as mock_parse_swagger:
            bundles, schema_type = ApiBasedToolSchemaParser.auto_parse_to_tool_bundle(openapi_content)

    assert bundles == ["swagger-bundle"]
    assert schema_type == ApiProviderSchemaType.SWAGGER
    mock_parse_swagger.assert_called_once_with(loaded_content, extra_info={}, warning={})
    assert mock_parse_openapi.call_count == 2
    mock_parse_openapi.assert_any_call(loaded_content, extra_info={}, warning={})
    mock_parse_openapi.assert_any_call(converted_swagger, extra_info={}, warning={})


def test_auto_parse_openapi_swagger_then_plugin() -> None:
    openapi_content = '{"openapi": "3.0.0", "servers": [{"url": "https://x"}], "info": {"title": "x"}, "paths": {}}'
    with patch(
        "core.tools.utils.parser.ApiBasedToolSchemaParser.parse_openapi_to_tool_bundle",
        side_effect=ToolApiSchemaError("openapi error"),
    ):
        with patch(
            "core.tools.utils.parser.ApiBasedToolSchemaParser.parse_swagger_to_openapi",
            side_effect=ToolApiSchemaError("swagger error"),
        ):
            with patch(
                "core.tools.utils.parser.ApiBasedToolSchemaParser.parse_openai_plugin_json_to_tool_bundle",
                return_value=["plugin-bundle"],
            ):
                bundles, schema_type = ApiBasedToolSchemaParser.auto_parse_to_tool_bundle(openapi_content)

    assert bundles == ["plugin-bundle"]
    assert schema_type == ApiProviderSchemaType.OPENAI_PLUGIN


class _ServerVariable(TypedDict):
    default: str
    enum: NotRequired[list[str]]


class _Server(TypedDict):
    url: str
    env: NotRequired[str]
    variables: NotRequired[dict[str, _ServerVariable]]


def _minimal_openapi(servers: list[_Server], path: str) -> dict[str, Any]:
    return {
        "openapi": "3.0.0",
        "info": {"title": "Simple API", "version": "1.0.0"},
        "servers": servers,
        "paths": {
            path: {
                "get": {
                    "summary": "Root endpoint",
                    "responses": {"200": {"description": "Successful response"}},
                }
            }
        },
    }


@pytest.mark.parametrize(
    ("servers", "path", "headers", "expected_url"),
    [
        # A standard OpenAPI schema has no "env" key on its servers. When the
        # X-Request-Env header is present, parsing must fall back to the first
        # server URL instead of raising KeyError.
        pytest.param(
            [{"url": "http://localhost:3000"}],
            "/",
            {"X-Request-Env": "prod"},
            "http://localhost:3000/",
            id="request-env-without-env-key",
        ),
        pytest.param(
            [{"url": "http://localhost:3000", "env": "dev"}, {"url": "http://prod.example.com", "env": "prod"}],
            "/",
            {"X-Request-Env": "prod"},
            "http://prod.example.com/",
            id="request-env-matches-env-key",
        ),
        pytest.param(
            [{"url": "https://api.example.com/v1/"}],
            "/items",
            dict[str, str](),
            "https://api.example.com/v1/items",
            id="trailing-slash-is-not-doubled",
        ),
        pytest.param(
            [{"url": "https://api.example.com/v1"}],
            "/items",
            dict[str, str](),
            "https://api.example.com/v1/items",
            id="no-trailing-slash",
        ),
        pytest.param(
            [
                {
                    "url": "https://{region}.api.example.com/{version}",
                    "variables": {
                        "region": {"default": "eu"},
                        "version": {"default": "v2", "enum": ["v1", "v2"]},
                    },
                }
            ],
            "/",
            dict[str, str](),
            "https://eu.api.example.com/v2/",
            id="server-variables-use-defaults",
        ),
        pytest.param(
            [
                {"url": "http://localhost:3000", "env": "dev"},
                {
                    "url": "https://{tenant}.example.com",
                    "env": "prod",
                    "variables": {"tenant": {"default": "acme"}},
                },
            ],
            "/",
            {"X-Request-Env": "prod"},
            "https://acme.example.com/",
            id="variables-of-the-request-env-server",
        ),
    ],
)
def test_parse_openapi_to_tool_bundle_server_url(
    app: Flask, servers: list[_Server], path: str, headers: dict[str, str], expected_url: str
) -> None:
    with app.test_request_context(headers=headers):
        bundles = ApiBasedToolSchemaParser.parse_openapi_to_tool_bundle(_minimal_openapi(servers, path))

    assert [bundle.server_url for bundle in bundles] == [expected_url]


def test_openapi_31_nullable_union_parameter_type_is_parsed() -> None:
    parameter = {
        "name": "limit",
        "in": "query",
        "schema": {"type": ["integer", "null"]},
    }

    assert ApiBasedToolSchemaParser._get_tool_parameter_type(parameter) == ToolParameter.ToolParameterType.NUMBER


def test_openapi_31_union_with_only_null_returns_none() -> None:
    parameter = {"name": "value", "schema": {"type": ["null"]}}

    assert ApiBasedToolSchemaParser._get_tool_parameter_type(parameter) is None


def test_auto_parse_swagger_2_uses_host_base_path_and_schemes() -> None:
    """A Swagger 2.0 document declares its server with host, basePath and schemes."""
    swagger = """
swagger: "2.0"
info: {title: Petstore, version: "1.0"}
host: petstore.example.com
basePath: /v2
schemes: [https]
paths:
  /pet/{petId}:
    get:
      operationId: getPetById
      summary: Find pet by ID
      parameters:
        - {name: petId, in: path, required: true, type: integer}
      responses: {200: {description: ok}}
"""

    bundles, schema_type = ApiBasedToolSchemaParser.auto_parse_to_tool_bundle(swagger)

    assert schema_type == ApiProviderSchemaType.SWAGGER
    assert [bundle.server_url for bundle in bundles] == ["https://petstore.example.com/v2/pet/{petId}"]
    assert bundles[0].operation_id == "getPetById"


def test_parse_openapi_to_tool_bundle_inherits_path_level_parameters(app: Flask) -> None:
    openapi = {
        "openapi": "3.0.0",
        "info": {"title": "Users API", "version": "1.0.0"},
        "servers": [{"url": "https://api.example.com"}],
        "paths": {
            "/users/{user_id}": {
                "parameters": [
                    {
                        "name": "user_id",
                        "in": "path",
                        "required": True,
                        "description": "User identifier",
                        "schema": {"type": "string"},
                    }
                ],
                "get": {
                    "operationId": "getUser",
                    "summary": "Get user",
                    "responses": {"200": {"description": "OK"}},
                },
                "delete": {
                    "operationId": "deleteUser",
                    "summary": "Delete user",
                    "responses": {"204": {"description": "No Content"}},
                },
            }
        },
    }

    with app.test_request_context():
        bundles = ApiBasedToolSchemaParser.parse_openapi_to_tool_bundle(openapi)

    assert len(bundles) == 2
    get_bundle = next(b for b in bundles if b.operation_id == "getUser")
    delete_bundle = next(b for b in bundles if b.operation_id == "deleteUser")

    assert len(get_bundle.parameters) == 1
    assert get_bundle.parameters[0].name == "user_id"
    assert get_bundle.parameters[0].required is True
    assert get_bundle.parameters[0].type == "string"
    assert get_bundle.openapi["parameters"][0]["name"] == "user_id"

    assert len(delete_bundle.parameters) == 1
    assert delete_bundle.parameters[0].name == "user_id"
    assert delete_bundle.parameters[0].required is True
    assert delete_bundle.openapi["parameters"][0]["name"] == "user_id"


def test_parse_openapi_to_tool_bundle_operation_overrides_path_level_parameters(app: Flask) -> None:
    openapi = {
        "openapi": "3.0.0",
        "info": {"title": "Items API", "version": "1.0.0"},
        "servers": [{"url": "https://api.example.com"}],
        "paths": {
            "/items": {
                "parameters": [
                    {
                        "name": "limit",
                        "in": "query",
                        "description": "Default limit",
                        "schema": {"type": "integer", "default": 10},
                    },
                    {
                        "name": "tenant_id",
                        "in": "header",
                        "required": True,
                        "schema": {"type": "string"},
                    },
                ],
                "get": {
                    "operationId": "listItems",
                    "summary": "List items",
                    "parameters": [
                        {
                            "name": "limit",
                            "in": "query",
                            "description": "Overridden limit",
                            "schema": {"type": "integer", "default": 50},
                        }
                    ],
                    "responses": {"200": {"description": "OK"}},
                },
            }
        },
    }

    with app.test_request_context():
        bundles = ApiBasedToolSchemaParser.parse_openapi_to_tool_bundle(openapi)

    assert len(bundles) == 1
    bundle = bundles[0]
    param_map = {p.name: p for p in bundle.parameters}

    assert len(bundle.parameters) == 2
    assert "tenant_id" in param_map
    assert "limit" in param_map
    assert param_map["limit"].default == 50
    assert param_map["limit"].llm_description == "Overridden limit"


def test_parse_openapi_to_tool_bundle_resolves_path_level_parameter_refs(app: Flask) -> None:
    openapi = {
        "openapi": "3.0.0",
        "info": {"title": "Org API", "version": "1.0.0"},
        "servers": [{"url": "https://api.example.com"}],
        "paths": {
            "/orgs/{org_id}": {
                "parameters": [
                    {"$ref": "#/components/parameters/OrgId"},
                ],
                "get": {
                    "operationId": "getOrg",
                    "summary": "Get org",
                    "responses": {"200": {"description": "OK"}},
                },
            }
        },
        "components": {
            "parameters": {
                "OrgId": {
                    "name": "org_id",
                    "in": "path",
                    "required": True,
                    "schema": {"type": "string"},
                    "description": "Organization id",
                }
            }
        },
    }

    with app.test_request_context():
        bundles = ApiBasedToolSchemaParser.parse_openapi_to_tool_bundle(openapi)

    assert len(bundles) == 1
    assert len(bundles[0].parameters) == 1
    assert bundles[0].parameters[0].name == "org_id"
    assert bundles[0].parameters[0].required is True
    assert bundles[0].parameters[0].type == "string"


def test_parse_swagger_to_openapi_merges_path_level_parameters_into_operations():
    swagger = {
        "servers": [{"url": "https://api.example.com"}],
        "paths": {
            "/projects/{project_id}": {
                "parameters": [
                    {
                        "name": "project_id",
                        "in": "path",
                        "required": True,
                        "type": "string",
                        "description": "Project ID",
                    }
                ],
                "get": {
                    "operationId": "getProject",
                    "summary": "Get project",
                    "responses": {"200": {"description": "OK"}},
                },
            }
        },
    }

    converted = ApiBasedToolSchemaParser.parse_swagger_to_openapi(swagger)

    assert "parameters" not in converted["paths"]["/projects/{project_id}"]
    operation = converted["paths"]["/projects/{project_id}"]["get"]
    assert len(operation["parameters"]) == 1
    assert operation["parameters"][0]["name"] == "project_id"
    assert operation["parameters"][0]["in"] == "path"


def test_parse_openapi_to_tool_bundle_resolves_escaped_json_pointer_param_ref(app: Flask) -> None:
    openapi = {
        "openapi": "3.0.0",
        "info": {"title": "Escaped Ref API", "version": "1.0.0"},
        "servers": [{"url": "https://api.example.com"}],
        "paths": {
            "/users/{user_id}": {
                "get": {
                    "operationId": "getUser",
                    "summary": "Get user",
                    "parameters": [
                        {"$ref": "#/components/parameters/user~1id"},
                        {"$ref": "#/components/parameters/field~0name"},
                    ],
                    "responses": {"200": {"description": "OK"}},
                }
            }
        },
        "components": {
            "parameters": {
                "user/id": {
                    "name": "user_id",
                    "in": "path",
                    "required": True,
                    "schema": {"type": "string"},
                    "description": "User identifier with slash in key",
                },
                "field~name": {
                    "name": "field_name",
                    "in": "query",
                    "required": False,
                    "schema": {"type": "string"},
                    "description": "Field name with tilde in key",
                },
            }
        },
    }

    with app.test_request_context():
        bundles = ApiBasedToolSchemaParser.parse_openapi_to_tool_bundle(openapi)

    assert len(bundles) == 1
    assert len(bundles[0].parameters) == 2
    param_map = {p.name: p for p in bundles[0].parameters}
    assert "user_id" in param_map
    assert param_map["user_id"].llm_description == "User identifier with slash in key"
    assert "field_name" in param_map
    assert param_map["field_name"].llm_description == "Field name with tilde in key"


def test_parse_openapi_to_tool_bundle_operation_escaped_ref_overrides_path_level_parameter(app: Flask) -> None:
    openapi = {
        "openapi": "3.0.0",
        "info": {"title": "Override Ref API", "version": "1.0.0"},
        "servers": [{"url": "https://api.example.com"}],
        "paths": {
            "/users/{user_id}": {
                "parameters": [
                    {
                        "name": "user_id",
                        "in": "path",
                        "required": True,
                        "schema": {"type": "string"},
                        "description": "Path-level user ID",
                    }
                ],
                "get": {
                    "operationId": "getUser",
                    "summary": "Get user",
                    "parameters": [
                        {"$ref": "#/components/parameters/user~1id"},
                    ],
                    "responses": {"200": {"description": "OK"}},
                },
            }
        },
        "components": {
            "parameters": {
                "user/id": {
                    "name": "user_id",
                    "in": "path",
                    "required": True,
                    "schema": {"type": "string"},
                    "description": "Overridden user ID from component with slash",
                }
            }
        },
    }

    with app.test_request_context():
        bundles = ApiBasedToolSchemaParser.parse_openapi_to_tool_bundle(openapi)

    assert len(bundles) == 1
    # Ensure the path-level parameter was overridden and NOT kept as a duplicate
    assert len(bundles[0].parameters) == 1
    assert bundles[0].parameters[0].name == "user_id"
    assert bundles[0].parameters[0].llm_description == "Overridden user ID from component with slash"


def test_resolve_param_ref_rejects_non_local_or_invalid_ref() -> None:
    openapi = {"components": {"parameters": {"userId": {"name": "user_id", "in": "path"}}}}

    # Non-local refs should return unchanged
    external_ref = {"$ref": "https://example.com/schemas.yaml#/parameters/userId"}
    assert ApiBasedToolSchemaParser._resolve_param_ref(external_ref, openapi) == external_ref

    # Non-dict inputs should return unchanged
    assert ApiBasedToolSchemaParser._resolve_param_ref("not_a_dict", openapi) == "not_a_dict"

    # Missing pointer target should return current ref gracefully
    missing_ref = {"$ref": "#/components/parameters/nonExistent"}
    assert ApiBasedToolSchemaParser._resolve_param_ref(missing_ref, openapi) == missing_ref
