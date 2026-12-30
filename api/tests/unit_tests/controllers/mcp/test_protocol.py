from unittest.mock import Mock, patch

import jsonschema
import pytest
from pydantic import JsonValue
from sqlalchemy.orm import Session

from configs import dify_config
from controllers.mcp.mcp import (
    ToolArgumentsDict,
    build_parameter_schema,
    convert_input_form_to_parameters,
    extract_answer_from_response,
    extract_structured_output,
    handle_call_tool,
    handle_initialize,
    handle_list_tools,
    handle_mcp_request,
    negotiate_protocol_version,
    prepare_tool_arguments,
    process_mapping_response,
)
from core.app.entities.app_invoke_entities import InvokeFrom
from core.app.features.rate_limiting.rate_limit import RateLimit, RateLimitGenerator
from core.mcp import types
from graphon.variables.input_entities import VariableEntity, VariableEntityType
from models.model import App, AppMCPServer, AppMode, EndUser
from services.errors.app import TriggerWorkflowServiceModeUnavailableError

# The input schema of a chat app without variables.
_QUERY_ONLY_SCHEMA: dict[str, JsonValue] = {
    "type": "object",
    "properties": {"query": {"type": "string", "description": "User Input/Question content"}},
    "required": ["query"],
}


def _call_tool_request() -> types.ClientRequest:
    return types.ClientRequest(
        root=types.CallToolRequest(
            params=types.CallToolRequestParams(name="test_app", arguments={"query": "test question"})
        )
    )


class TestHandleMCPRequest:
    """Test handle_mcp_request function"""

    def setup_method(self) -> None:
        """Setup test fixtures"""
        self.session = Mock()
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

    def _handle(
        self, request: types.ClientRequest, *, request_id: int | str = 123
    ) -> types.JSONRPCResponse | types.JSONRPCError:
        """Dispatch without naming a protocol version, so the default one applies."""
        return handle_mcp_request(self.session, self.app, request, [], self.mcp_server, self.end_user, request_id)

    @pytest.mark.parametrize("request_id", [123, "req-2"])
    def test_ping_initialize_and_list_tools(self, request_id: int | str) -> None:
        cases: list[tuple[types.ClientRequest, dict[str, JsonValue]]] = [
            (types.ClientRequest(root=types.PingRequest()), {}),
            (
                types.ClientRequest(
                    root=types.InitializeRequest(
                        params=types.InitializeRequestParams(
                            protocolVersion="2025-06-18",
                            capabilities=types.ClientCapabilities(),
                            clientInfo=types.Implementation(name="test-client", version="1.0"),
                        )
                    )
                ),
                {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "Dify", "version": dify_config.project.version},
                    "instructions": "Test server",
                },
            ),
            (
                types.ClientRequest(root=types.ListToolsRequest()),
                {"tools": [{"name": "test_app", "description": "Test server", "inputSchema": _QUERY_ONLY_SCHEMA}]},
            ),
        ]
        for request, expected in cases:
            result = self._handle(request, request_id=request_id)

            assert isinstance(result, types.JSONRPCResponse)
            assert result.model_dump() == {"jsonrpc": "2.0", "id": request_id, "result": expected}

    @patch("extensions.ext_application_services.application_services")
    def test_handle_call_tool_request(self, application_services: Mock) -> None:
        """The app runs once, blocking, as the end user, with the query apart from the inputs."""

        def generate(
            *,
            session: Session,
            app_model: App,
            user: EndUser,
            args: ToolArgumentsDict,
            invoke_from: InvokeFrom,
            streaming: bool,
        ) -> dict[str, str]:
            expected = (
                session is self.session
                and app_model is self.app
                and user is self.end_user
                and args == {"query": "test question", "inputs": {}}
                and invoke_from == InvokeFrom.SERVICE_API
                and not streaming
            )
            return {"answer": "test answer" if expected else "unexpected generation request"}

        app_generation = application_services.return_value.app_generation
        app_generation.generate.side_effect = generate

        result = self._handle(_call_tool_request())

        assert isinstance(result, types.JSONRPCResponse)
        assert result.model_dump() == {
            "jsonrpc": "2.0",
            "id": 123,
            "result": {"content": [{"type": "text", "text": "test answer"}], "isError": False},
        }

        # Verify AppGenerateService was called
        app_generation.generate.assert_called_once()

    @patch("extensions.ext_application_services.application_services")
    def test_handle_call_tool_returns_trigger_workflow_business_error(self, application_services: Mock) -> None:
        application_services.return_value.app_generation.generate.side_effect = (
            TriggerWorkflowServiceModeUnavailableError()
        )

        result = self._handle(_call_tool_request())

        assert isinstance(result, types.JSONRPCError)
        assert result.model_dump() == {
            "jsonrpc": "2.0",
            "id": 123,
            "error": {
                "code": types.INVALID_REQUEST,
                "message": (
                    "This workflow uses a trigger entry and cannot be invoked through "
                    "Web App, Service API, OpenAPI, or MCP."
                ),
                "data": {"code": "trigger_workflow_service_mode_unavailable"},
            },
        }

    def test_handle_unknown_request_type(self) -> None:
        """A valid request type with no application-side handler."""
        result = self._handle(types.ClientRequest(root=types.ListResourcesRequest()))

        assert isinstance(result, types.JSONRPCError)
        assert result.model_dump() == {
            "jsonrpc": "2.0",
            "id": 123,
            "error": {
                "code": types.METHOD_NOT_FOUND,
                "message": "Method not found: ListResourcesRequest",
                "data": None,
            },
        }

    @pytest.mark.parametrize(
        "params",
        [types.CallToolRequestParams(name="test_app", arguments={}), types.CallToolRequestParams(name="test_app")],
        ids=["empty-arguments", "no-arguments"],
    )
    def test_call_tool_without_end_user_is_invalid_params(self, params: types.CallToolRequestParams) -> None:
        request = types.ClientRequest(root=types.CallToolRequest(params=params))

        result = handle_mcp_request(self.session, self.app, request, [], self.mcp_server, None, 123)

        assert isinstance(result, types.JSONRPCError)
        assert result.model_dump() == {
            "jsonrpc": "2.0",
            "id": 123,
            "error": {"code": types.INVALID_PARAMS, "message": "End user not found", "data": None},
        }

    def test_handle_generic_exception(self) -> None:
        """Test handling generic exception"""
        # Inject the handler failure while preserving normal request dispatch.
        with patch("controllers.mcp.mcp.handle_ping", side_effect=Exception("Test error")):
            result = self._handle(types.ClientRequest(root=types.PingRequest()))

        assert isinstance(result, types.JSONRPCError)
        assert result.jsonrpc == "2.0"
        assert result.id == 123
        assert result.error.code == types.INTERNAL_ERROR
        assert result.error.data is None
        assert result.error.message.startswith("Internal server error")


class TestIndividualHandlers:
    """Test individual handler functions"""

    @pytest.mark.parametrize(
        ("requested", "negotiated"),
        [
            ("2024-11-05", "2024-11-05"),
            ("2025-03-26", "2025-03-26"),
            ("2025-06-18", "2025-06-18"),
            # Unsupported or malformed: the server's latest version.
            ("1999-01-01", "2025-06-18"),
            (20250618, "2025-06-18"),
        ],
    )
    def test_handle_initialize_negotiates_the_version(self, requested: str | int, negotiated: str) -> None:
        result = handle_initialize("Test server", requested)

        assert isinstance(result, types.InitializeResult)
        assert result.protocolVersion == negotiated
        assert result.instructions == "Test server"

    def test_handle_list_tools_defaults_to_no_structured_output(self) -> None:
        result = handle_list_tools("test_app", AppMode.CHAT, [], "Test server", {})

        assert result == types.ListToolsResult(
            tools=[types.Tool(name="test_app", description="Test server", inputSchema=_QUERY_ONLY_SCHEMA)]
        )

    @pytest.mark.parametrize(
        ("version", "title", "output_schema"),
        [
            ("2024-11-05", None, None),
            ("2025-03-26", None, None),
            ("2025-06-18", "test_app", {"type": "object"}),
        ],
    )
    def test_handle_list_tools_adds_structured_output_from_2025_06_18(
        self, version: str, title: str | None, output_schema: dict[str, str] | None
    ) -> None:
        """The tool advertises outputSchema and title only when negotiated >= 2025-06-18."""
        (tool,) = handle_list_tools("test_app", AppMode.CHAT, [], "Test server", {}, version).tools

        assert tool.title == title
        assert tool.outputSchema == output_schema

    @patch("extensions.ext_application_services.application_services")
    def test_handle_call_tool(self, application_services: Mock) -> None:
        """Without a version, and for 2024-11-05 clients, the answer is text only."""
        app = App(mode=AppMode.CHAT)
        application_services.return_value.app_generation.generate.return_value = {"answer": "test answer"}

        default = handle_call_tool(Mock(), app, _call_tool_request(), [], EndUser())
        legacy = handle_call_tool(Mock(), app, _call_tool_request(), [], EndUser(), "2024-11-05")
        modern = handle_call_tool(Mock(), app, _call_tool_request(), [], EndUser(), "2025-06-18")

        text_only = types.CallToolResult(content=[types.TextContent(type="text", text="test answer")])
        assert default == text_only
        assert legacy == text_only
        assert modern == types.CallToolResult(
            content=[types.TextContent(type="text", text="test answer")],
            structuredContent={"answer": "test answer"},
        )


# Workflow replies without an outputs mapping.
_REPLIES_WITHOUT_OUTPUTS: list[dict[str, JsonValue] | None] = [
    {"data": {}},
    None,
    {"data": "not a mapping"},
    {"data": {"outputs": ["not", "a", "mapping"]}},
]


class TestUtilityFunctions:
    """Test utility functions"""

    def test_build_parameter_schema_chat_mode(self) -> None:
        """The query comes first, before the app's own variables."""
        user_input_form = [
            VariableEntity(
                type=VariableEntityType.TEXT_INPUT,
                variable="name",
                description="User name",
                label="Name",
                required=True,
            )
        ]

        schema = build_parameter_schema(AppMode.CHAT, user_input_form, {"name": "Enter your name"})

        assert schema == {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "User Input/Question content"},
                "name": {"type": "string", "description": "Enter your name"},
            },
            "required": ["query", "name"],
        }

    @pytest.mark.parametrize("mode", [AppMode.WORKFLOW, AppMode.COMPLETION])
    def test_build_parameter_schema_without_query(self, mode: AppMode) -> None:
        user_input_form = [
            VariableEntity(
                type=VariableEntityType.TEXT_INPUT,
                variable="input_text",
                description="Input text",
                label="Input",
                required=True,
            )
        ]

        schema = build_parameter_schema(mode, user_input_form, {"input_text": "Enter text"})

        assert schema == {
            "type": "object",
            "properties": {"input_text": {"type": "string", "description": "Enter text"}},
            "required": ["input_text"],
        }

    def test_prepare_tool_arguments_chat_mode(self) -> None:
        arguments = {"query": "test question", "name": "John"}

        result = prepare_tool_arguments(App(mode=AppMode.CHAT), arguments)

        assert result == {"query": "test question", "inputs": {"name": "John"}}
        # Original arguments should not be modified
        assert arguments == {"query": "test question", "name": "John"}

    def test_prepare_tool_arguments_workflow_mode(self) -> None:
        result = prepare_tool_arguments(App(mode=AppMode.WORKFLOW), {"input_text": "test input"})

        assert result == {"inputs": {"input_text": "test input"}}

    def test_prepare_tool_arguments_completion_mode(self) -> None:
        result = prepare_tool_arguments(App(mode=AppMode.COMPLETION), {"name": "John"})

        assert result == {"query": "", "inputs": {"name": "John"}}

    def test_extract_answer_from_mapping_response_chat(self) -> None:
        response = {"answer": "test answer", "other": "data"}

        assert extract_answer_from_response(App(mode=AppMode.CHAT), response) == "test answer"

    @pytest.mark.parametrize(
        ("outputs", "expected"),
        [
            ({"result": "test result"}, '{"result": "test result"}'),
            ({"result": "test result", "city": "Zürich"}, '{"result": "test result", "city": "Zürich"}'),
        ],
        ids=["one-output", "non-ascii-output"],
    )
    def test_extract_answer_from_mapping_response_workflow(self, outputs: dict[str, str], expected: str) -> None:
        """The outputs are JSON text that keeps non-ASCII characters readable."""
        response = {"data": {"outputs": outputs}}

        assert extract_answer_from_response(App(mode=AppMode.WORKFLOW), response) == expected

    def test_extract_answer_from_streaming_response(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test extracting answer from streaming response"""
        app = App()

        events = [
            'data: {"event": "agent_message", "answer": "thinking..."}',
            'data: {"event": "agent_message", "answer": "more thinking"}',
            'data: {"event": "other", "content": "ignore this"}',
            "not data format",
        ]

        monkeypatch.setattr(RateLimit, "_instance_dict", {})
        rate_limit = RateLimit(client_id="mcp-stream-fixture", max_active_requests=0)
        response = RateLimitGenerator(
            rate_limit=rate_limit, generator=(item for item in events), request_id=rate_limit.enter()
        )
        try:
            result = extract_answer_from_response(app, response)
        finally:
            response.close()

        assert result == "thinking...more thinking"

    def test_extract_structured_output_workflow(self) -> None:
        """Workflow mode exposes the raw outputs mapping as structured content."""
        response = {"data": {"outputs": {"result": "test result"}}}

        assert extract_structured_output(App(mode=AppMode.WORKFLOW), response, "ignored") == {"result": "test result"}

    @pytest.mark.parametrize(
        "response",
        _REPLIES_WITHOUT_OUTPUTS,
        ids=["missing-outputs", "non-mapping-response", "non-mapping-data", "non-mapping-outputs"],
    )
    def test_extract_structured_output_workflow_without_outputs(self, response: dict[str, JsonValue] | None) -> None:
        """Missing or malformed outputs fall back to None."""
        assert extract_structured_output(App(mode=AppMode.WORKFLOW), response, "ignored") is None

    @pytest.mark.parametrize("mode", [AppMode.CHAT, AppMode.ADVANCED_CHAT, AppMode.AGENT_CHAT, AppMode.COMPLETION])
    def test_extract_structured_output_answer_modes(self, mode: AppMode) -> None:
        """Every chat-style mode wraps the answer string under an 'answer' key."""
        assert extract_structured_output(App(mode=mode), {"answer": "hi"}, "hi") == {"answer": "hi"}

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

        with pytest.raises(ValueError, match="^Invalid app mode: invalid_mode$"):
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
                type=VariableEntityType.FILE_LIST,
                variable="attachments",
                description="Attachment list",
                label="Attachments",
                required=True,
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
            VariableEntity(
                type=VariableEntityType.JSON_OBJECT,
                variable="metadata",
                description="Metadata",
                label="Metadata",
                required=False,
            ),
        ]

        parameters_dict: dict[str, str] = {
            "name": "Enter your name",
            "category": "Select category",
            "count": "Enter count",
            "upload": "File upload",
            "attachments": "Attachment list",
            "enabled": "Enable flag",
            "config": "Config object",
            "schema_config": "Config with schema",
            "metadata": "Metadata object",
        }

        parameters, required = convert_input_form_to_parameters(user_input_form, parameters_dict)

        assert parameters == {
            "name": {"type": "string", "description": "Enter your name"},
            "category": {"type": "string", "description": "Select category", "enum": ["A", "B", "C"]},
            # JSON Schema has no "float" type, so a number variable must say "number".
            "count": {"type": "number", "description": "Enter count"},
            # FILE type is represented as the file-object schema, not skipped.
            "upload": {
                "type": "object",
                "description": "File upload",
                "properties": {
                    "type": {"type": "string"},
                    "transfer_method": {"type": "string"},
                    "url": {"type": "string"},
                    "upload_file_id": {"type": "string"},
                },
                "additionalProperties": True,
            },
            # FILE_LIST type is represented as an array of file objects.
            "attachments": {
                "type": "array",
                "description": "Attachment list",
                "items": {
                    "type": "object",
                    "properties": {
                        "type": {"type": "string"},
                        "transfer_method": {"type": "string"},
                        "url": {"type": "string"},
                        "upload_file_id": {"type": "string"},
                    },
                    "additionalProperties": True,
                },
            },
            "enabled": {"type": "boolean", "description": "Enable flag"},
            "config": {"type": "object", "description": "Config object"},
            "schema_config": {
                "type": "object",
                "description": "Config with schema",
                "properties": {"host": {"type": "string"}, "port": {"type": "number"}},
                "required": ["host"],
                "additionalProperties": False,
            },
            "metadata": {"type": "object", "description": "Metadata object"},
        }
        assert required == ["name", "count", "attachments", "config"]

    def test_build_parameter_schema_includes_file_list_for_workflow(self) -> None:
        """#39727: a workflow published as an MCP server must expose its
        File-List input variable in the tool's inputSchema instead of dropping
        it. The same shape that an OpenAPI client sees must reach MCP clients.
        """
        user_input_form = [
            VariableEntity(
                type=VariableEntityType.TEXT_INPUT,
                variable="query",
                description="User question",
                label="Query",
                required=True,
            ),
            VariableEntity(
                type=VariableEntityType.FILE_LIST,
                variable="attachments",
                description="Files to attach",
                label="Attachments",
                required=True,
            ),
            VariableEntity(
                type=VariableEntityType.FILE,
                variable="cover",
                description="Cover image",
                label="Cover",
                required=False,
            ),
        ]
        parameters_dict = {
            "query": "User question",
            "attachments": "Files to attach",
            "cover": "Cover image",
        }

        schema = build_parameter_schema(AppMode.WORKFLOW, user_input_form, parameters_dict)

        # The schema itself must be valid JSON Schema.
        jsonschema.Draft202012Validator.check_schema(schema)

        # The file-list parameter must be present (this is the regression).
        assert "attachments" in schema["properties"]
        assert schema["properties"]["attachments"]["type"] == "array"
        assert schema["properties"]["attachments"]["items"]["type"] == "object"
        assert set(schema["properties"]["attachments"]["items"]["properties"].keys()) == {
            "type",
            "transfer_method",
            "url",
            "upload_file_id",
        }
        assert "attachments" in schema["required"]

        # The single-file parameter must also be present, with the file shape.
        assert "cover" in schema["properties"]
        assert schema["properties"]["cover"]["type"] == "object"
        assert set(schema["properties"]["cover"]["properties"].keys()) == {
            "type",
            "transfer_method",
            "url",
            "upload_file_id",
        }
        assert "cover" not in schema["required"]

    def test_handle_list_tools_workflow_exposes_file_list_input_schema(self) -> None:
        """#39727: the full MCP ``tools/list`` response for a workflow with a
        File-List input must include the file-list parameter in
        ``inputSchema`` so MCP clients can pass files to the workflow.
        """
        user_input_form = [
            VariableEntity(
                type=VariableEntityType.FILE_LIST,
                variable="attachments",
                description="Files to attach",
                label="Attachments",
                required=True,
            ),
        ]
        parameters_dict = {"attachments": "Files to attach"}

        result = handle_list_tools(
            app_name="extract_app",
            app_mode=AppMode.WORKFLOW,
            user_input_form=user_input_form,
            description="Extract content from attachments",
            parameters_dict=parameters_dict,
        )

        assert len(result.tools) == 1
        tool = result.tools[0]
        assert tool.name == "extract_app"
        assert "attachments" in tool.inputSchema["properties"]
        assert tool.inputSchema["properties"]["attachments"]["type"] == "array"
        assert tool.inputSchema["properties"]["attachments"]["items"]["type"] == "object"
        assert "attachments" in tool.inputSchema["required"]

        # And the full schema is valid JSON Schema.
        jsonschema.Draft202012Validator.check_schema(tool.inputSchema)

    def test_external_data_tool_still_skipped(self) -> None:
        """EXTERNAL_DATA_TOOL is a Dify-internal concept (variables bound to
        an external-data-tool plugin at publish time) and is not a value an
        MCP client can supply. It must stay skipped even after FILE /
        FILE_LIST started being included.
        """
        user_input_form = [
            VariableEntity(
                type=VariableEntityType.EXTERNAL_DATA_TOOL,
                variable="ext_data",
                description="External data tool",
                label="Ext",
                required=True,
            ),
        ]
        parameters_dict: dict[str, str] = {}

        parameters, required = convert_input_form_to_parameters(user_input_form, parameters_dict)
        assert "ext_data" not in parameters
        assert "ext_data" not in required


class TestNegotiateProtocolVersion:
    """Test the MCP-Protocol-Version header resolver."""

    @pytest.mark.parametrize(
        ("header", "is_initialize", "negotiated"),
        [
            # Initialize negotiates via the request body, so its header is ignored.
            ("anything", True, "2025-03-26"),
            # An absent or empty header means 2025-03-26, per the spec back-compat rule.
            (None, False, "2025-03-26"),
            ("", False, "2025-03-26"),
            ("2025-06-18", False, "2025-06-18"),
            ("2025-03-26", False, "2025-03-26"),
            ("2024-11-05", False, "2024-11-05"),
            # An explicit but unsupported header signals an error.
            ("1999-01-01", False, None),
        ],
    )
    def test_header_resolution(self, header: str | None, is_initialize: bool, negotiated: str | None) -> None:
        assert negotiate_protocol_version(header, is_initialize) == negotiated
