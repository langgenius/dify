from unittest.mock import Mock

import pytest

from services.tools.api_tools_manage_service import ApiToolManageService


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


def test_management_schema_parser_serializes_tool_parameters_and_credentials() -> None:
    import json

    from services.tools.management.api_tools_manage_service import ApiToolManageService as ManagementService

    schema = {
        "openapi": "3.0.0",
        "info": {"title": "Demo", "version": "1.0"},
        "servers": [{"url": "https://example.com"}],
        "paths": {
            "/items": {
                "get": {
                    "operationId": "listItems",
                    "summary": "List items",
                    "parameters": [{"name": "limit", "in": "query", "schema": {"type": "integer"}}],
                    "responses": {"200": {"description": "OK"}},
                }
            }
        },
    }

    result = ManagementService.parser_api_schema(json.dumps(schema))

    assert json.loads(json.dumps(result)) == result
    (bundle,) = result["parameters_schema"]
    assert bundle["operation_id"] == "listItems"
    assert bundle["parameters"][0]["name"] == "limit"
    auth, header, key = result["credentials_schema"]
    assert [auth["name"], header["name"], key["name"]] == ["auth_type", "api_key_header", "api_key_value"]
    assert auth["options"][1]["label"]["en_US"] == "Api Key"
