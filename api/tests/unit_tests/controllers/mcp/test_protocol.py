import json
from collections.abc import Generator
from datetime import timedelta
from unittest.mock import Mock, patch

import jsonschema
import pytest

from controllers.mcp.mcp import (
    build_parameter_schema,
    convert_input_form_to_parameters,
    extract_answer_from_response,
    extract_structured_output,
    handle_call_tool,
    handle_initialize,
    handle_list_tools,
    handle_mcp_request,
    handle_ping,
    negotiate_protocol_version,
    prepare_tool_arguments,
    process_mapping_response,
)
from core.app.features.rate_limiting import rate_limit as rate_limit_module
from core.app.features.rate_limiting.rate_limit import RateLimit, RateLimitGenerator
from core.mcp import types
from graphon.variables.input_entities import VariableEntity, VariableEntityType
from models.model import App, AppMCPServer, AppMode, EndUser
from services.errors.app import TriggerWorkflowServiceModeUnavailableError


class TestHandleMCPRequest:
    """Test handle_mcp_request function"""

    def setup_method(self) -> None:
        """Setup test fixtures"""
        self.app = App()
        self.app.name = "test_app"
        self.app.mode = AppMode.CHAT

        self.mcp_server = AppMCPServer(
            tenant_id="tenant-id",
            app_id="app-id",
            name="Test Server",
            description="",
            server_code="test-server",
            status="active",
            parameters="{}",
        )
        self.mcp_server.description = "Test server"

        self.end_user = EndUser()
        self.user_input_form = []

        self.request = types.ClientRequest(root=types.PingRequest())

    def test_handle_ping_request(self) -> None:
        """Test handling ping request"""
        # Setup ping request
        self.request.root = types.PingRequest()

        result = handle_mcp_request(
            Mock(), self.app, self.request, self.user_input_form, self.mcp_server, self.end_user, 123
        )

        assert isinstance(result, types.JSONRPCResponse)
        assert result.jsonrpc == "2.0"
        assert result.id == 123

    def test_handle_initialize_request(self) -> None:
        """Test handling initialize request"""
        # Setup initialize request
        self.request.root = types.InitializeRequest(
            params=types.InitializeRequestParams(
                protocolVersion="2025-06-18",
                capabilities=types.ClientCapabilities(),
                clientInfo=types.Implementation(name="test-client", version="1.0"),
            )
        )

        result = handle_mcp_request(
            Mock(), self.app, self.request, self.user_input_form, self.mcp_server, self.end_user, 123
        )

        assert isinstance(result, types.JSONRPCResponse)
        assert result.jsonrpc == "2.0"
        assert result.id == 123

    def test_handle_list_tools_request(self) -> None:
        """Test handling list tools request"""
        # Setup list tools request
        self.request.root = types.ListToolsRequest()

        result = handle_mcp_request(
            Mock(), self.app, self.request, self.user_input_form, self.mcp_server, self.end_user, 123
        )

        assert isinstance(result, types.JSONRPCResponse)
        assert result.jsonrpc == "2.0"
        assert result.id == 123

    def test_handle_list_tools_request_threads_protocol_version(self) -> None:
        """The negotiated version reaches handle_list_tools through the dispatcher."""
        self.request.root = types.ListToolsRequest()

        result = handle_mcp_request(
            Mock(), self.app, self.request, self.user_input_form, self.mcp_server, self.end_user, 123, "2025-06-18"
        )

        assert isinstance(result, types.JSONRPCResponse)
        tool = result.result["tools"][0]
        assert tool["outputSchema"] == {"type": "object"}
        assert tool["title"] == "test_app"

    def test_handle_list_tools_request_legacy_serialization_unchanged(self) -> None:
        """A 2024-11-05 tools/list response serializes without any 2025-06-18 fields."""
        self.request.root = types.ListToolsRequest()

        result = handle_mcp_request(
            Mock(), self.app, self.request, self.user_input_form, self.mcp_server, self.end_user, 123, "2024-11-05"
        )

        assert isinstance(result, types.JSONRPCResponse)
        tool = result.result["tools"][0]
        assert set(tool) == {"name", "description", "inputSchema"}

    @patch("extensions.ext_application_services.application_services")
    def test_handle_call_tool_request(self, application_services: Mock) -> None:
        """Test handling call tool request"""
        # Setup call tool request
        call_request = types.CallToolRequest(
            params=types.CallToolRequestParams(name="test_app", arguments={"query": "test question"})
        )

        self.request.root = call_request

        # Mock app generate service response
        mock_response = {"answer": "test answer"}
        app_generation = application_services.return_value.app_generation
        app_generation.generate.return_value = mock_response

        result = handle_mcp_request(
            Mock(), self.app, self.request, self.user_input_form, self.mcp_server, self.end_user, 123
        )

        assert isinstance(result, types.JSONRPCResponse)
        assert result.jsonrpc == "2.0"
        assert result.id == 123

        # Verify AppGenerateService was called
        app_generation.generate.assert_called_once()

    @patch("extensions.ext_application_services.application_services")
    def test_handle_call_tool_returns_trigger_workflow_business_error(self, application_services: Mock) -> None:
        call_request = types.CallToolRequest(
            params=types.CallToolRequestParams(name="test_app", arguments={"query": "test question"})
        )
        self.request.root = call_request
        application_services.return_value.app_generation.generate.side_effect = (
            TriggerWorkflowServiceModeUnavailableError()
        )

        result = handle_mcp_request(
            Mock(),
            self.app,
            self.request,
            self.user_input_form,
            self.mcp_server,
            self.end_user,
            123,
        )

        assert isinstance(result, types.JSONRPCError)
        assert result.error.code == types.INVALID_REQUEST
        assert result.error.data == {"code": "trigger_workflow_service_mode_unavailable"}

    @patch("extensions.ext_application_services.application_services")
    def test_handle_call_tool_request_threads_protocol_version(self, application_services: Mock) -> None:
        """The negotiated version reaches handle_call_tool through the dispatcher."""
        call_request = types.CallToolRequest(
            params=types.CallToolRequestParams(name="test_app", arguments={"query": "test question"})
        )
        self.request.root = call_request

        application_services.return_value.app_generation.generate.return_value = {"answer": "test answer"}

        result = handle_mcp_request(
            Mock(), self.app, self.request, self.user_input_form, self.mcp_server, self.end_user, 123, "2025-06-18"
        )

        assert isinstance(result, types.JSONRPCResponse)
        assert result.result["structuredContent"] == {"answer": "test answer"}

    @patch("extensions.ext_application_services.application_services")
    def test_handle_call_tool_request_legacy_serialization_unchanged(self, application_services: Mock) -> None:
        """A 2024-11-05 tools/call response serializes without structuredContent."""
        call_request = types.CallToolRequest(
            params=types.CallToolRequestParams(name="test_app", arguments={"query": "test question"})
        )
        self.request.root = call_request

        application_services.return_value.app_generation.generate.return_value = {"answer": "test answer"}

        result = handle_mcp_request(
            Mock(), self.app, self.request, self.user_input_form, self.mcp_server, self.end_user, 123, "2024-11-05"
        )

        assert isinstance(result, types.JSONRPCResponse)
        assert "structuredContent" not in result.result
        assert result.result["content"][0]["text"] == "test answer"

    def test_handle_unknown_request_type(self) -> None:
        """Test handling unknown request type"""

        # A valid request type with no application-side handler.
        self.request.root = types.ListResourcesRequest()

        result = handle_mcp_request(
            Mock(), self.app, self.request, self.user_input_form, self.mcp_server, self.end_user, 123
        )

        assert isinstance(result, types.JSONRPCError)
        assert result.jsonrpc == "2.0"
        assert result.id == 123
        assert result.error.code == types.METHOD_NOT_FOUND

    def test_handle_value_error(self) -> None:
        """Test handling ValueError"""
        # Setup request that will cause ValueError
        self.request.root = types.CallToolRequest(params=types.CallToolRequestParams(name="test_app", arguments={}))

        # Don't provide end_user to cause ValueError
        result = handle_mcp_request(Mock(), self.app, self.request, self.user_input_form, self.mcp_server, None, 123)

        assert isinstance(result, types.JSONRPCError)
        assert result.error.code == types.INVALID_PARAMS

    def test_handle_generic_exception(self) -> None:
        """Test handling generic exception"""
        # Setup request that will cause generic exception
        self.request.root = types.PingRequest()

        # Inject the handler failure while preserving normal request dispatch.
        with patch("controllers.mcp.mcp.handle_ping", side_effect=Exception("Test error")):
            result = handle_mcp_request(
                Mock(), self.app, self.request, self.user_input_form, self.mcp_server, self.end_user, 123
            )

        assert isinstance(result, types.JSONRPCError)
        assert result.error.code == types.INTERNAL_ERROR


class TestIndividualHandlers:
    """Test individual handler functions"""

    def test_handle_ping(self) -> None:
        """Test ping handler"""
        result = handle_ping()
        assert isinstance(result, types.EmptyResult)

    def test_handle_initialize_echoes_supported_version(self) -> None:
        """A supported requested version is echoed back unchanged."""
        result = handle_initialize("Test server", "2024-11-05")

        assert isinstance(result, types.InitializeResult)
        assert result.protocolVersion == "2024-11-05"
        assert result.instructions == "Test server"

    def test_handle_initialize_echoes_intermediate_version(self) -> None:
        """The intermediate supported version (2025-03-26) is echoed back."""
        result = handle_initialize("Test server", "2025-03-26")

        assert result.protocolVersion == "2025-03-26"

    def test_handle_initialize_negotiates_latest_for_modern_client(self) -> None:
        """A 2025-06-18 client gets 2025-06-18 back."""
        result = handle_initialize("Test server", "2025-06-18")

        assert result.protocolVersion == "2025-06-18"

    def test_handle_initialize_falls_back_for_unknown_version(self) -> None:
        """An unsupported requested version falls back to the server latest."""
        result = handle_initialize("Test server", "1999-01-01")

        assert result.protocolVersion == types.SERVER_LATEST_PROTOCOL_VERSION
        assert result.protocolVersion == "2025-06-18"

    def test_handle_initialize_non_string_version_falls_back(self) -> None:
        """A malformed (non-string) requested version falls back to the server latest."""
        result = handle_initialize("Test server", 20250618)

        assert result.protocolVersion == types.SERVER_LATEST_PROTOCOL_VERSION

    def test_handle_list_tools(self) -> None:
        """Test list tools handler"""
        app_name = "test_app"
        app_mode = AppMode.CHAT
        description = "Test server"
        parameters_dict: dict[str, str] = {}
        user_input_form: list[VariableEntity] = []

        result = handle_list_tools(app_name, app_mode, user_input_form, description, parameters_dict)

        assert isinstance(result, types.ListToolsResult)
        assert len(result.tools) == 1
        assert result.tools[0].name == "test_app"
        assert result.tools[0].description == "Test server"

    def test_handle_list_tools_adds_structured_output_for_modern_client(self) -> None:
        """Tool advertises outputSchema and title when negotiated >= 2025-06-18."""
        result = handle_list_tools("test_app", AppMode.CHAT, [], "Test server", {}, "2025-06-18")

        tool = result.tools[0]
        assert tool.outputSchema == {"type": "object"}
        assert tool.title == "test_app"

    def test_handle_list_tools_omits_structured_output_for_legacy_client(self) -> None:
        """Tool stays unchanged (no outputSchema/title) for 2024-11-05 clients."""
        result = handle_list_tools("test_app", AppMode.CHAT, [], "Test server", {}, "2024-11-05")

        tool = result.tools[0]
        assert tool.outputSchema is None
        assert tool.title is None

    def test_handle_list_tools_omits_structured_output_for_intermediate_client(self) -> None:
        """The 2025-03-26 negotiated version is below the structured-output threshold."""
        result = handle_list_tools("test_app", AppMode.CHAT, [], "Test server", {}, "2025-03-26")

        tool = result.tools[0]
        assert tool.outputSchema is None
        assert tool.title is None

    @patch("extensions.ext_application_services.application_services")
    def test_handle_call_tool(self, application_services: Mock) -> None:
        """Test call tool handler"""
        app = App(
            mode=AppMode.CHAT,
        )

        call_request = types.CallToolRequest(
            params=types.CallToolRequestParams(name="test_app", arguments={"query": "test question"})
        )
        request = types.ClientRequest(root=call_request)

        user_input_form: list[VariableEntity] = []
        end_user = EndUser()

        # Mock app generate service response
        mock_response = {"answer": "test answer"}
        application_services.return_value.app_generation.generate.return_value = mock_response

        result = handle_call_tool(Mock(), app, request, user_input_form, end_user)

        assert isinstance(result, types.CallToolResult)
        assert len(result.content) == 1
        # Type assertion needed due to union type
        text_content = result.content[0]
        assert hasattr(text_content, "text")
        assert text_content.text == "test answer"

    @patch("extensions.ext_application_services.application_services")
    def test_handle_call_tool_structured_output_modern_client(self, application_services: Mock) -> None:
        """structuredContent is attached alongside TextContent for >= 2025-06-18."""
        app = App(
            mode=AppMode.CHAT,
        )

        call_request = types.CallToolRequest(
            params=types.CallToolRequestParams(name="test_app", arguments={"query": "test question"})
        )
        request = types.ClientRequest(root=call_request)

        application_services.return_value.app_generation.generate.return_value = {"answer": "test answer"}

        result = handle_call_tool(Mock(), app, request, [], EndUser(), "2025-06-18")

        assert result.structuredContent == {"answer": "test answer"}
        text_content = result.content[0]
        assert isinstance(text_content, types.TextContent)
        assert text_content.text == "test answer"

    @patch("extensions.ext_application_services.application_services")
    def test_handle_call_tool_no_structured_output_legacy_client(self, application_services: Mock) -> None:
        """structuredContent is omitted for 2024-11-05 clients."""
        app = App(
            mode=AppMode.CHAT,
        )

        call_request = types.CallToolRequest(
            params=types.CallToolRequestParams(name="test_app", arguments={"query": "test question"})
        )
        request = types.ClientRequest(root=call_request)

        application_services.return_value.app_generation.generate.return_value = {"answer": "test answer"}

        result = handle_call_tool(Mock(), app, request, [], EndUser(), "2024-11-05")

        assert result.structuredContent is None
        text_content = result.content[0]
        assert isinstance(text_content, types.TextContent)
        assert text_content.text == "test answer"

    def test_handle_call_tool_no_end_user(self) -> None:
        """Test call tool handler without end user"""
        app = App()
        request = types.ClientRequest(root=types.CallToolRequest(params=types.CallToolRequestParams(name="test_app")))
        user_input_form: list[VariableEntity] = []

        with pytest.raises(ValueError, match="End user not found"):
            handle_call_tool(Mock(), app, request, user_input_form, None)


class _FakeRedis:
    """In-memory key-scoped Redis fake for rate-limit tests."""

    def __init__(self) -> None:
        self.values: dict[str, int] = {}
        self.hashes: dict[str, dict[str, str]] = {}
        self.hdel_calls: list[tuple[str, str]] = []
        self.hdel_error: ConnectionError | None = None

    def setex(self, key: str, _ttl: timedelta, value: int) -> None:
        self.values[key] = value

    def exists(self, key: str) -> bool:
        return key in self.values or bool(self.hashes.get(key))

    def hlen(self, key: str) -> int:
        return len(self.hashes.get(key, {}))

    def hset(self, key: str, field: str, value: str) -> None:
        self.hashes.setdefault(key, {})[field] = value

    def hdel(self, key: str, field: str) -> int:
        self.hdel_calls.append((key, field))
        if self.hdel_error is not None:
            raise self.hdel_error
        return 1 if self.hashes.get(key, {}).pop(field, None) is not None else 0


def _agent_events() -> Generator[str]:
    yield 'data: {"event": "agent_message", "answer": "thinking..."}'
    yield 'data: {"event": "agent_message", "answer": "more thinking"}'
    yield 'data: {"event": "other", "content": "ignore this"}'
    yield "data: {invalid json"
    yield "not data format"


class TestUtilityFunctions:
    """Test utility functions"""

    def test_build_parameter_schema_chat_mode(self) -> None:
        """Test building parameter schema for chat mode"""
        app_mode = AppMode.CHAT
        parameters_dict: dict[str, str] = {"name": "Enter your name"}

        user_input_form = [
            VariableEntity(
                type=VariableEntityType.TEXT_INPUT,
                variable="name",
                description="User name",
                label="Name",
                required=True,
            )
        ]

        schema = build_parameter_schema(app_mode, user_input_form, parameters_dict)

        assert schema["type"] == "object"
        assert "query" in schema["properties"]
        assert "name" in schema["properties"]
        assert "query" in schema["required"]
        assert "name" in schema["required"]

    def test_build_parameter_schema_workflow_mode(self) -> None:
        """Test building parameter schema for workflow mode"""
        app_mode = AppMode.WORKFLOW
        parameters_dict: dict[str, str] = {"input_text": "Enter text"}

        user_input_form = [
            VariableEntity(
                type=VariableEntityType.TEXT_INPUT,
                variable="input_text",
                description="Input text",
                label="Input",
                required=True,
            )
        ]

        schema = build_parameter_schema(app_mode, user_input_form, parameters_dict)

        assert schema["type"] == "object"
        assert "query" not in schema["properties"]
        assert "input_text" in schema["properties"]
        assert "input_text" in schema["required"]

    def test_prepare_tool_arguments_chat_mode(self) -> None:
        """Test preparing tool arguments for chat mode"""
        app = App(
            mode=AppMode.CHAT,
        )

        arguments = {"query": "test question", "name": "John"}

        result = prepare_tool_arguments(app, arguments)

        assert result["query"] == "test question"
        assert result["inputs"]["name"] == "John"
        # Original arguments should not be modified
        assert arguments["query"] == "test question"

    def test_prepare_tool_arguments_workflow_mode(self) -> None:
        """Test preparing tool arguments for workflow mode"""
        app = App(
            mode=AppMode.WORKFLOW,
        )

        arguments = {"input_text": "test input"}

        result = prepare_tool_arguments(app, arguments)

        assert "inputs" in result
        assert result["inputs"]["input_text"] == "test input"

    def test_prepare_tool_arguments_completion_mode(self) -> None:
        """Test preparing tool arguments for completion mode"""
        app = App(
            mode=AppMode.COMPLETION,
        )

        arguments = {"name": "John"}

        result = prepare_tool_arguments(app, arguments)

        assert result["query"] == ""
        assert result["inputs"]["name"] == "John"

    def test_extract_answer_from_mapping_response_chat(self) -> None:
        """Test extracting answer from mapping response for chat mode"""
        app = App(
            mode=AppMode.CHAT,
        )

        response = {"answer": "test answer", "other": "data"}

        result = extract_answer_from_response(app, response)

        assert result == "test answer"

    def test_extract_answer_from_mapping_response_workflow(self) -> None:
        """Test extracting answer from mapping response for workflow mode"""
        app = App(
            mode=AppMode.WORKFLOW,
        )

        response = {"data": {"outputs": {"result": "test result"}}}

        result = extract_answer_from_response(app, response)

        expected = json.dumps({"result": "test result"}, ensure_ascii=False)
        assert result == expected

    @pytest.fixture
    def stream_limit(self, monkeypatch: pytest.MonkeyPatch) -> tuple[RateLimit, _FakeRedis]:
        redis = _FakeRedis()
        monkeypatch.setattr(rate_limit_module, "redis_client", redis)
        monkeypatch.setattr(RateLimit, "_instance_dict", {})
        return RateLimit(client_id="mcp-stream-fixture", max_active_requests=1), redis

    def test_extract_answer_from_streaming_response(self, stream_limit: tuple[RateLimit, _FakeRedis]) -> None:
        limit, redis = stream_limit
        app = App(mode=AppMode.AGENT_CHAT)
        expected_hdel_calls: list[tuple[str, str]] = []
        for _ in range(2):
            response = RateLimitGenerator(limit, _agent_events(), limit.enter())
            assert set(redis.hashes[limit.active_requests_key]) == {response.request_id}
            assert extract_answer_from_response(app, response) == "thinking...more thinking"
            expected_hdel_calls.append((limit.active_requests_key, response.request_id))
            assert response.closed
            assert not redis.hashes[limit.active_requests_key]
        assert redis.hdel_calls == expected_hdel_calls

    def test_redis_failure_preserves_complete_answer(self, stream_limit: tuple[RateLimit, _FakeRedis]) -> None:
        limit, redis = stream_limit
        redis.hdel_error = ConnectionError("redis://internal-host:6379")
        response = RateLimitGenerator(limit, _agent_events(), limit.enter())

        assert extract_answer_from_response(App(mode=AppMode.AGENT_CHAT), response) == "thinking...more thinking"
        assert response.closed
        assert redis.hdel_calls == [(limit.active_requests_key, response.request_id)]

    @pytest.mark.parametrize("failure", [RuntimeError, TypeError])
    def test_stream_failure_releases_slot(
        self, stream_limit: tuple[RateLimit, _FakeRedis], failure: type[Exception]
    ) -> None:
        def events() -> Generator[str]:
            yield 'data: {"event": "agent_message", "answer": "partial"}'
            if failure is RuntimeError:
                raise RuntimeError("stream failed")
            yield 'data: {"event": "agent_message", "answer": null}'

        limit, redis = stream_limit
        response = RateLimitGenerator(limit, events(), limit.enter())
        with pytest.raises(failure):
            extract_answer_from_response(App(mode=AppMode.AGENT_CHAT), response)
        assert response.closed
        assert not redis.hashes[limit.active_requests_key]
        assert redis.hdel_calls == [(limit.active_requests_key, response.request_id)]

    def test_extract_structured_output_workflow(self) -> None:
        """Workflow mode exposes the raw outputs mapping as structured content."""
        app = App(
            mode=AppMode.WORKFLOW,
        )

        response = {"data": {"outputs": {"result": "test result"}}}

        assert extract_structured_output(app, response, "ignored") == {"result": "test result"}

    def test_extract_structured_output_chat(self) -> None:
        """Chat mode wraps the answer string under an 'answer' key."""
        app = App(
            mode=AppMode.CHAT,
        )

        assert extract_structured_output(app, {"answer": "hi"}, "hi") == {"answer": "hi"}

    def test_extract_structured_output_workflow_missing_outputs(self) -> None:
        """Missing or malformed outputs fall back to None."""
        app = App(
            mode=AppMode.WORKFLOW,
        )

        assert extract_structured_output(app, {"data": {}}, "ignored") is None

    def test_extract_structured_output_workflow_non_mapping_response(self) -> None:
        """A non-mapping workflow response yields no structured output."""
        app = App(
            mode=AppMode.WORKFLOW,
        )

        assert extract_structured_output(app, None, "ignored") is None

    def test_extract_structured_output_workflow_non_mapping_data(self) -> None:
        """A non-mapping 'data' entry yields no structured output."""
        app = App(
            mode=AppMode.WORKFLOW,
        )

        assert extract_structured_output(app, {"data": "not a mapping"}, "ignored") is None

    def test_extract_structured_output_workflow_non_mapping_outputs(self) -> None:
        """A non-mapping 'outputs' entry yields no structured output."""
        app = App(
            mode=AppMode.WORKFLOW,
        )

        assert extract_structured_output(app, {"data": {"outputs": ["not", "a", "mapping"]}}, "ignored") is None

    @pytest.mark.parametrize("mode", [AppMode.ADVANCED_CHAT, AppMode.AGENT_CHAT, AppMode.COMPLETION])
    def test_extract_structured_output_other_answer_modes(self, mode: AppMode) -> None:
        """Every chat-style mode wraps the answer string under an 'answer' key."""
        app = App(
            mode=mode,
        )

        assert extract_structured_output(app, {"answer": "hi"}, "hi") == {"answer": "hi"}

    def test_extract_structured_output_unknown_mode(self) -> None:
        """Modes outside the MCP surface produce no structured output."""
        app = App(
            mode=AppMode.CHANNEL,
        )

        assert extract_structured_output(app, {"answer": "hi"}, "hi") is None

    def test_process_mapping_response_invalid_mode(self) -> None:
        """Test processing mapping response with invalid app mode"""
        app = App(
            mode=AppMode.CHANNEL,
        )
        # Model a corrupt/legacy database value without weakening the ORM constructor contract.
        app.__dict__["mode"] = "invalid_mode"

        response = {"answer": "test"}

        with pytest.raises(ValueError, match="Invalid app mode"):
            process_mapping_response(app, response)

    def test_convert_input_form_to_parameters(self) -> None:
        """Test converting input form to parameters"""
        user_input_form = [
            VariableEntity(
                type=VariableEntityType.TEXT_INPUT,
                variable="name",
                description="User name",
                label="Name",
                required=True,
            ),
            VariableEntity(
                type=VariableEntityType.SELECT,
                variable="category",
                description="Category",
                label="Category",
                required=False,
                options=["A", "B", "C"],
            ),
            VariableEntity(
                type=VariableEntityType.NUMBER,
                variable="count",
                description="Count",
                label="Count",
                required=True,
            ),
            VariableEntity(
                type=VariableEntityType.FILE,
                variable="upload",
                description="File upload",
                label="Upload",
                required=False,
            ),
            VariableEntity(
                type=VariableEntityType.CHECKBOX,
                variable="enabled",
                description="Enable flag",
                label="Enabled",
                required=False,
            ),
            VariableEntity(
                type=VariableEntityType.JSON_OBJECT,
                variable="config",
                description="Config object",
                label="Config",
                required=True,
            ),
            VariableEntity(
                type=VariableEntityType.JSON_OBJECT,
                variable="schema_config",
                description="Config with schema",
                label="Schema Config",
                required=False,
                json_schema={
                    "properties": {
                        "host": {"type": "string"},
                        "port": {"type": "number"},
                    },
                    "required": ["host"],
                    "additionalProperties": False,
                },
            ),
        ]

        parameters_dict: dict[str, str] = {
            "name": "Enter your name",
            "category": "Select category",
            "count": "Enter count",
            "enabled": "Enable flag",
            "config": "Config object",
            "schema_config": "Config with schema",
        }

        parameters, required = convert_input_form_to_parameters(user_input_form, parameters_dict)

        # Check parameters
        assert "name" in parameters
        assert parameters["name"]["type"] == "string"
        assert parameters["name"]["description"] == "Enter your name"

        assert "category" in parameters
        assert parameters["category"]["type"] == "string"
        assert parameters["category"]["enum"] == ["A", "B", "C"]

        assert "count" in parameters
        assert parameters["count"]["type"] == "number"

        # FILE type is skipped entirely via `continue` — key should not exist
        assert "upload" not in parameters

        # CHECKBOX maps to boolean
        assert parameters["enabled"]["type"] == "boolean"

        # JSON_OBJECT without json_schema maps to object
        assert parameters["config"]["type"] == "object"
        assert "properties" not in parameters["config"]

        # JSON_OBJECT with json_schema forwards schema keys
        assert parameters["schema_config"]["type"] == "object"
        assert parameters["schema_config"]["properties"] == {
            "host": {"type": "string"},
            "port": {"type": "number"},
        }
        assert parameters["schema_config"]["required"] == ["host"]
        assert parameters["schema_config"]["additionalProperties"] is False

        # Check required fields
        assert "name" in required
        assert "count" in required
        assert "config" in required
        assert "category" not in required

    # Note: _get_request_id function has been removed as request_id is now passed as parameter

    def test_convert_input_form_to_parameters_jsonschema_validation_ok(self) -> None:
        """Generated schema with all supported types should be valid JSON Schema."""
        user_input_form = [
            VariableEntity(
                type=VariableEntityType.NUMBER,
                variable="count",
                description="Count",
                label="Count",
                required=True,
            ),
            VariableEntity(
                type=VariableEntityType.TEXT_INPUT,
                variable="name",
                description="User name",
                label="Name",
                required=False,
            ),
            VariableEntity(
                type=VariableEntityType.CHECKBOX,
                variable="enabled",
                description="Toggle",
                label="Enabled",
                required=False,
            ),
            VariableEntity(
                type=VariableEntityType.JSON_OBJECT,
                variable="metadata",
                description="Metadata",
                label="Metadata",
                required=False,
            ),
        ]

        parameters_dict = {
            "count": "Enter count",
            "name": "Enter your name",
            "enabled": "Toggle flag",
            "metadata": "Metadata object",
        }

        parameters, required = convert_input_form_to_parameters(user_input_form, parameters_dict)

        # Build a complete JSON Schema
        schema = {
            "type": "object",
            "properties": parameters,
            "required": required,
        }

        # 1) The schema itself must be valid
        jsonschema.Draft202012Validator.check_schema(schema)

        # 2) Validate instances with all types
        jsonschema.validate(instance={"count": float("3.14"), "name": "alice"}, schema=schema)
        jsonschema.validate(
            instance={"count": 2, "enabled": True, "metadata": {"key": "val"}},
            schema=schema,
        )

    def test_legacy_float_type_schema_is_invalid(self) -> None:
        """Legacy/buggy behavior: using 'float' should produce an invalid JSON Schema."""
        # Manually construct a legacy/incorrect schema (simulating old behavior)
        bad_schema = {
            "type": "object",
            "properties": {
                "count": {
                    "type": "float",  # Invalid type: JSON Schema does not support 'float'
                    "description": "Enter count",
                }
            },
            "required": ["count"],
        }

        # The schema itself should raise a SchemaError
        with pytest.raises(jsonschema.exceptions.SchemaError):
            jsonschema.Draft202012Validator.check_schema(bad_schema)

        # Or validation should also raise SchemaError
        with pytest.raises(jsonschema.exceptions.SchemaError):
            jsonschema.validate(instance={"count": 1.23}, schema=bad_schema)


class TestNegotiateProtocolVersion:
    """Test the MCP-Protocol-Version header resolver."""

    def test_initialize_ignores_header(self) -> None:
        """Initialize negotiates via the request body, so its header is ignored."""
        assert negotiate_protocol_version("anything", True) == types.DEFAULT_NEGOTIATED_VERSION

    def test_absent_header_defaults(self) -> None:
        """An absent header defaults to 2025-03-26 per the spec back-compat rule."""
        assert negotiate_protocol_version(None, False) == types.DEFAULT_NEGOTIATED_VERSION

    def test_empty_header_treated_as_absent(self) -> None:
        """An empty header value is treated as absent and defaults to 2025-03-26."""
        assert negotiate_protocol_version("", False) == types.DEFAULT_NEGOTIATED_VERSION

    def test_supported_header_passes_through(self) -> None:
        """All supported header values are used as the negotiated version."""
        assert negotiate_protocol_version("2025-06-18", False) == "2025-06-18"
        assert negotiate_protocol_version("2025-03-26", False) == "2025-03-26"
        assert negotiate_protocol_version("2024-11-05", False) == "2024-11-05"

    def test_unsupported_header_returns_none(self) -> None:
        """An explicit but unsupported header signals an error (None)."""
        assert negotiate_protocol_version("1999-01-01", False) is None
