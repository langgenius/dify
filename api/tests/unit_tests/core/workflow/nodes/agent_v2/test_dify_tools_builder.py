from __future__ import annotations

from collections.abc import Generator
from typing import Any, override

import pytest
from sqlalchemy.orm import Session, sessionmaker

from core.agent.entities import AgentToolEntity
from core.app.entities.app_invoke_entities import InvokeFrom
from core.tools.__base.tool import Tool
from core.tools.__base.tool_runtime import ToolRuntime
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import (
    ToolDescription,
    ToolEntity,
    ToolIdentity,
    ToolInvokeMessage,
    ToolParameter,
    ToolProviderType,
)
from core.tools.errors import ToolNotFoundError, ToolProviderNotFoundError
from core.tools.plugin_tool.tool import PluginTool
from core.tools.tool_manager import ToolManager
from core.workflow.nodes.agent_v2.dify_tools_builder import (
    WorkflowAgentDifyToolsBuilder,
    WorkflowAgentDifyToolsBuildError,
    _list_provider_tool_names,
    _resolve_mcp_provider_id,
)
from models.agent_config_entities import AgentKnowledgeSpaceConfig, AgentSoulToolsConfig
from models.tools import MCPToolProvider
from services.knowledge_fs.builtin_tool.knowledge_fs.knowledge_fs import KnowledgeFSProvider


class FakeRuntimeProvider:
    def __init__(self, tool: Tool | Exception) -> None:
        # Either a Tool to hand back, or an exception to raise on lookup. The
        # latter lets tests exercise the error-mapping branches in
        # ``WorkflowAgentDifyToolsBuilder._fetch_tool_runtime``.
        self.tool = tool
        self.call_count = 0
        self.last_agent_tool: AgentToolEntity | None = None
        self.last_invoke_from: InvokeFrom | None = None
        self.last_allow_file_parameters: bool | None = None
        self.last_use_default_for_missing_form_parameters: bool | None = None

    def get_agent_tool_runtime(
        self,
        tenant_id: str,
        app_id: str,
        agent_tool: AgentToolEntity,
        user_id: str | None = None,
        invoke_from: InvokeFrom = InvokeFrom.DEBUGGER,
        variable_pool: Any | None = None,
        allow_file_parameters: bool = False,
        use_default_for_missing_form_parameters: bool = False,
    ) -> Tool:
        self.call_count += 1
        self.last_agent_tool = agent_tool
        self.last_invoke_from = invoke_from
        self.last_allow_file_parameters = allow_file_parameters
        self.last_use_default_for_missing_form_parameters = use_default_for_missing_form_parameters
        if isinstance(self.tool, Exception):
            raise self.tool
        if self.tool.runtime is not None:
            runtime_parameters = ToolManager._convert_tool_parameters_type(
                self.tool.get_merged_runtime_parameters(),
                variable_pool,
                agent_tool.tool_parameters,
                typ="agent",
                allow_file_parameters=allow_file_parameters,
                use_default_for_missing_form_parameters=use_default_for_missing_form_parameters,
            )
            self.tool.runtime.runtime_parameters.update(runtime_parameters)
        return self.tool


class FakeTool(PluginTool):
    plugin_unique_identifier = "langgenius/search:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

    def __init__(self, entity: ToolEntity, runtime: ToolRuntime) -> None:
        super().__init__(entity, runtime, runtime.tenant_id, "icon.svg", self.plugin_unique_identifier)

    @override
    def tool_provider_type(self) -> ToolProviderType:
        raise NotImplementedError

    @override
    def _invoke(
        self,
        session: Session,
        user_id: str,
        tool_parameters: dict[str, Any],
        conversation_id: str | None = None,
        app_id: str | None = None,
        message_id: str | None = None,
    ) -> Generator[ToolInvokeMessage]:
        raise NotImplementedError


def _tool(*, runtime_parameters: dict[str, Any] | None = None) -> FakeTool:
    if runtime_parameters is None:
        runtime_parameters = {"region": "us"}
    parameters = [
        ToolParameter(
            name="query",
            label=I18nObject(en_US="Query"),
            type=ToolParameter.ToolParameterType.STRING,
            form=ToolParameter.ToolParameterForm.LLM,
            required=True,
            llm_description="Search query",
        ),
        ToolParameter(
            name="region",
            label=I18nObject(en_US="Region"),
            type=ToolParameter.ToolParameterType.STRING,
            form=ToolParameter.ToolParameterForm.FORM,
            required=True,
        ),
    ]
    entity = ToolEntity(
        identity=ToolIdentity(
            author="langgenius",
            name="search",
            label=I18nObject(en_US="Search", zh_Hans="搜索"),
            provider="search",
        ),
        description=ToolDescription(human=I18nObject(en_US="Search"), llm="Search the web."),
        parameters=parameters,
    )
    runtime = ToolRuntime(
        tenant_id="tenant-1",
        user_id="user-1",
        credentials={"api_key": "secret"},
        runtime_parameters=runtime_parameters,
    )
    return FakeTool(entity=entity, runtime=runtime)


def _file_tool() -> FakeTool:
    parameters = [
        ToolParameter(
            name="audio_file",
            label=I18nObject(en_US="Audio File"),
            type=ToolParameter.ToolParameterType.FILE,
            form=ToolParameter.ToolParameterForm.LLM,
            required=True,
            llm_description="The audio file to be converted.",
        )
    ]
    entity = ToolEntity(
        identity=ToolIdentity(
            author="langgenius",
            name="asr",
            label=I18nObject(en_US="Speech To Text"),
            provider="audio",
        ),
        description=ToolDescription(human=I18nObject(en_US="Speech To Text"), llm="Convert audio file to text."),
        parameters=parameters,
    )
    runtime = ToolRuntime(tenant_id="tenant-1", user_id="user-1", credentials={}, runtime_parameters={})
    return FakeTool(entity=entity, runtime=runtime)


def _files_tool() -> FakeTool:
    parameters = [
        ToolParameter(
            name="documents",
            label=I18nObject(en_US="Documents"),
            type=ToolParameter.ToolParameterType.FILES,
            form=ToolParameter.ToolParameterForm.LLM,
            required=True,
            llm_description="The documents to inspect.",
        )
    ]
    entity = ToolEntity(
        identity=ToolIdentity(
            author="langgenius",
            name="inspect",
            label=I18nObject(en_US="Inspect"),
            provider="documents",
        ),
        description=ToolDescription(human=I18nObject(en_US="Inspect"), llm="Inspect documents."),
        parameters=parameters,
    )
    runtime = ToolRuntime(tenant_id="tenant-1", user_id="user-1", credentials={}, runtime_parameters={})
    return FakeTool(entity=entity, runtime=runtime)


def _tts_tool() -> FakeTool:
    parameters = [
        ToolParameter(
            name="text",
            label=I18nObject(en_US="Text"),
            type=ToolParameter.ToolParameterType.STRING,
            form=ToolParameter.ToolParameterForm.LLM,
            required=True,
            llm_description="The text to be converted.",
        ),
        ToolParameter(
            name="model",
            label=I18nObject(en_US="Model"),
            type=ToolParameter.ToolParameterType.SELECT,
            form=ToolParameter.ToolParameterForm.FORM,
            required=True,
            options=[
                {"value": "provider-a#model-a", "label": {"en_US": "model-a(provider-a)"}},
                {"value": "provider-b#model-b", "label": {"en_US": "model-b(provider-b)"}},
            ],
        ),
    ]
    entity = ToolEntity(
        identity=ToolIdentity(
            author="langgenius",
            name="tts",
            label=I18nObject(en_US="Text To Speech"),
            provider="audio",
        ),
        description=ToolDescription(human=I18nObject(en_US="Text To Speech"), llm="Convert text to audio file."),
        parameters=parameters,
    )
    runtime = ToolRuntime(tenant_id="tenant-1", user_id="user-1", credentials={}, runtime_parameters={})
    return FakeTool(entity=entity, runtime=runtime)


def _build(
    builder: WorkflowAgentDifyToolsBuilder,
    tools: AgentSoulToolsConfig,
    *,
    invoke_from: InvokeFrom = InvokeFrom.DEBUGGER,
):
    """Shorthand for tests that expect ``build_layers(...)`` to return only plugin tools."""
    layers = builder.build_layers(
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="user-1",
        tools=tools,
        invoke_from=invoke_from,
    )
    assert layers.core_tools is None
    return layers.plugin_tools


def test_builds_dify_plugin_tools_layer_from_existing_tool_runtime():
    runtime_provider = FakeRuntimeProvider(_tool())
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=runtime_provider)
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "langgenius/search/search",
                    "provider_type": "plugin",
                    "tool_name": "search",
                    "credential_type": "api-key",
                    "credential_id": "credential-1",
                    "runtime_parameters": {"region": "us"},
                }
            ]
        }
    )

    result = _build(builder, tools)

    assert result is not None
    prepared = result.tools[0]
    assert prepared.plugin_id == "langgenius/search"
    assert prepared.provider == "search"
    assert prepared.tool_name == "search"
    assert prepared.name == "search"
    assert prepared.credentials == {"api_key": "secret"}
    assert prepared.runtime_parameters == {"region": "us"}
    assert prepared.parameters_json_schema["properties"]["query"]["type"] == "string"
    assert "region" not in prepared.parameters_json_schema["properties"]
    assert runtime_provider.last_agent_tool is not None
    assert runtime_provider.last_agent_tool.credential_id == "credential-1"
    assert runtime_provider.last_agent_tool.provider_type.value == "plugin"


@pytest.mark.parametrize("limit", [None, 3])
@pytest.mark.parametrize(
    ("provider_type", "provider_id", "destination"),
    [
        ("plugin", "langgenius/search/search", "plugin"),
        ("builtin", "langgenius/search/search", "plugin"),
        ("builtin", "search", "core"),
        ("api", "api-provider-1", "core"),
        ("workflow", "workflow-provider-1", "core"),
        ("mcp", "persisted-mcp-provider-id", "core"),
    ],
)
def test_call_limit_survives_preparation_on_every_dify_tool_route(
    provider_type: str, provider_id: str, destination: str, limit: int | None
) -> None:
    runtime = _tool()
    builder = WorkflowAgentDifyToolsBuilder(
        tool_runtime_provider=FakeRuntimeProvider(runtime),
        mcp_provider_id_resolver=lambda *, tenant_id, provider_id: "canonical-mcp-server",
    )
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_type": provider_type,
                    "provider_id": provider_id,
                    "tool_name": "search",
                    "credential_type": "unauthorized",
                    "max_calls_per_run": limit,
                    "last_max_calls_per_run": 7,
                }
            ]
        }
    )

    result = builder.build_layers(
        tenant_id="tenant-1", app_id="app-1", user_id="user-1", tools=tools, invoke_from=InvokeFrom.SERVICE_API
    )

    layer = result.plugin_tools if destination == "plugin" else result.core_tools
    assert layer is not None
    assert layer.tools[0].max_calls_per_run == limit
    assert result.tool_labels["search"] == {"en_US": "Search", "zh_Hans": "搜索", "pt_BR": "Search", "ja_JP": "Search"}
    runtime.entity.identity.label.en_US = "Renamed after preparation"
    assert result.tool_labels["search"]["en_US"] == "Search"
    serialized_tool = layer.model_dump(mode="json")["tools"][0]
    assert "last_max_calls_per_run" not in serialized_tool
    assert "tool_labels" not in serialized_tool
    if limit is None:
        assert "max_calls_per_run" not in serialized_tool
    else:
        assert serialized_tool["max_calls_per_run"] == limit


class FakeCoreTool(Tool):
    @override
    def tool_provider_type(self) -> ToolProviderType:
        raise NotImplementedError

    @override
    def _invoke(
        self,
        session: Session,
        user_id: str,
        tool_parameters: dict[str, Any],
        conversation_id: str | None = None,
        app_id: str | None = None,
        message_id: str | None = None,
    ) -> Generator[ToolInvokeMessage]:
        raise NotImplementedError


def _core_tool(icon: str | None) -> FakeCoreTool:
    plugin_tool = _tool()
    identity = plugin_tool.entity.identity.model_copy(update={"icon": icon})
    return FakeCoreTool(
        entity=plugin_tool.entity.model_copy(update={"identity": identity}), runtime=plugin_tool.runtime
    )


_EMOJI_ICON = '{"background": "#FFEAD5", "content": "🔍"}'


@pytest.mark.parametrize(
    ("provider_type", "provider_id", "runtime", "expected"),
    [
        pytest.param(
            "plugin",
            "langgenius/search/search",
            _tool(),
            ToolManager.generate_plugin_tool_icon_url("tenant-1", "icon.svg"),
            id="plugin",
        ),
        pytest.param(
            "builtin",
            "langgenius/search/search",
            _tool(),
            ToolManager.generate_plugin_tool_icon_url("tenant-1", "icon.svg"),
            id="builtin-plugin",
        ),
        pytest.param(
            "builtin", "search", _core_tool(None), ToolManager.generate_builtin_tool_icon_url("search"), id="builtin"
        ),
        pytest.param(
            "api", "api-provider-1", _core_tool(_EMOJI_ICON), {"background": "#FFEAD5", "content": "🔍"}, id="api"
        ),
        pytest.param(
            "workflow",
            "workflow-provider-1",
            _core_tool(_EMOJI_ICON),
            {"background": "#FFEAD5", "content": "🔍"},
            id="workflow",
        ),
        pytest.param(
            "mcp", "mcp-provider-1", _core_tool(_EMOJI_ICON), {"background": "#FFEAD5", "content": "🔍"}, id="mcp"
        ),
        pytest.param("mcp", "mcp-provider-1", _core_tool("upload-file-id"), None, id="mcp-uploaded-file"),
        pytest.param("api", "api-provider-1", _core_tool(None), None, id="missing"),
    ],
)
def test_tool_icons_come_from_the_resolved_runtime_without_extra_lookups(
    provider_type: str, provider_id: str, runtime: Tool, expected: object
) -> None:
    """Icons use the Tool node shape and are omitted rather than guessed when unavailable."""
    runtime_provider = FakeRuntimeProvider(runtime)
    builder = WorkflowAgentDifyToolsBuilder(
        tool_runtime_provider=runtime_provider,
        mcp_provider_id_resolver=lambda *, tenant_id, provider_id: provider_id,
    )
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_type": provider_type,
                    "provider_id": provider_id,
                    "tool_name": "search",
                    "credential_type": "unauthorized",
                }
            ]
        }
    )

    result = builder.build_layers(
        tenant_id="tenant-1", app_id="app-1", user_id="user-1", tools=tools, invoke_from=InvokeFrom.SERVICE_API
    )

    assert result.tool_icons.get("search") == expected
    assert runtime_provider.call_count == 1
    layer = result.plugin_tools or result.core_tools
    assert layer is not None
    assert "icon" not in layer.model_dump_json()


def test_normalizes_fully_qualified_builtin_plugin_provider_for_daemon_transport():
    runtime_provider = FakeRuntimeProvider(_tool())
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=runtime_provider)
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "plugin_id": "langgenius/google",
                    "provider_id": "langgenius/google/google",
                    "provider": "langgenius/google/google",
                    "provider_type": "builtin",
                    "tool_name": "google_search",
                    "credential_type": "unauthorized",
                }
            ]
        }
    )

    result = _build(builder, tools)

    assert result is not None
    prepared = result.tools[0]
    assert prepared.plugin_id == "langgenius/google"
    assert prepared.provider == "google"


def test_builds_core_tool_with_file_llm_parameter():
    runtime_provider = FakeRuntimeProvider(_file_tool())
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=runtime_provider)
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "audio",
                    "provider_type": "builtin",
                    "tool_name": "asr",
                    "credential_type": "unauthorized",
                }
            ]
        }
    )

    result = builder.build_layers(
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="user-1",
        tools=tools,
        invoke_from=InvokeFrom.DEBUGGER,
    )

    assert result.core_tools is not None
    prepared = result.core_tools.tools[0]
    assert prepared.tool_name == "asr"
    assert prepared.runtime_parameters == {}
    assert prepared.parameters[0].name == "audio_file"
    assert prepared.parameters[0].type == "file"
    assert prepared.parameters_json_schema == {"type": "object", "properties": {}, "required": []}
    assert runtime_provider.last_allow_file_parameters is True
    assert runtime_provider.last_use_default_for_missing_form_parameters is True


def test_builds_plugin_tool_with_file_llm_parameter_schema():
    runtime_provider = FakeRuntimeProvider(_file_tool())
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=runtime_provider)
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "langgenius/audio/audio",
                    "provider_type": "plugin",
                    "tool_name": "asr",
                    "credential_type": "unauthorized",
                }
            ]
        }
    )

    result = _build(builder, tools)

    assert result is not None
    schema = result.tools[0].parameters_json_schema
    file_schema = schema["properties"]["audio_file"]
    assert file_schema["anyOf"][0]["type"] == "string"
    assert file_schema["anyOf"][1]["properties"]["transfer_method"]["enum"] == ["remote_url"]
    assert file_schema["anyOf"][2]["properties"]["transfer_method"]["enum"] == [
        "local_file",
        "tool_file",
        "datasource_file",
    ]
    assert schema["required"] == ["audio_file"]


def test_builds_builtin_compat_plugin_tool_with_files_llm_parameter_schema():
    runtime_provider = FakeRuntimeProvider(_files_tool())
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=runtime_provider)
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "langgenius/dify-gmail/dify-gmail",
                    "provider_type": "builtin",
                    "provider": "langgenius/dify-gmail/dify-gmail",
                    "tool_name": "add_attachment_to_draft",
                    "credential_type": "api-key",
                    "credential_id": "credential-1",
                }
            ]
        }
    )

    result = builder.build_layers(
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="user-1",
        tools=tools,
        invoke_from=InvokeFrom.DEBUGGER,
    )

    assert result.plugin_tools is not None
    assert result.core_tools is None
    prepared = result.plugin_tools.tools[0]
    assert prepared.plugin_id == "langgenius/dify-gmail"
    assert prepared.provider == "dify-gmail"
    assert prepared.tool_name == "add_attachment_to_draft"
    files_schema = prepared.parameters_json_schema["properties"]["documents"]
    assert files_schema["type"] == "array"
    assert files_schema["items"]["anyOf"][0]["description"] == "HTTP(S) URL or sandbox-local file path."
    assert prepared.parameters_json_schema["required"] == ["documents"]
    assert runtime_provider.last_agent_tool is not None
    assert runtime_provider.last_agent_tool.provider_type.value == "builtin"


def test_build_layers_routes_plugin_direct_and_builtin_via_core() -> None:
    runtime_provider = FakeRuntimeProvider(_tool())
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=runtime_provider)
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "langgenius/search/search",
                    "provider_type": "plugin",
                    "tool_name": "search",
                    "credential_type": "api-key",
                    "credential_id": "credential-1",
                    "runtime_parameters": {"region": "us"},
                },
                {
                    "provider_id": "audio",
                    "provider_type": "builtin",
                    "tool_name": "transcribe",
                    "credential_type": "unauthorized",
                },
            ]
        }
    )

    result = builder.build_layers(
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="user-1",
        tools=tools,
        invoke_from=InvokeFrom.DEBUGGER,
    )

    assert result.plugin_tools is not None
    assert [tool.tool_name for tool in result.plugin_tools.tools] == ["search"]
    assert result.core_tools is not None
    assert [tool.provider_type for tool in result.core_tools.tools] == ["builtin"]
    assert [tool.tool_name for tool in result.core_tools.tools] == ["transcribe"]


@pytest.mark.parametrize(
    ("provider_type", "provider_id"),
    [
        ("api", "search-api"),
        ("workflow", "workflow-provider-1"),
    ],
)
def test_build_layers_routes_api_and_workflow_via_core(provider_type: str, provider_id: str) -> None:
    runtime_provider = FakeRuntimeProvider(_tool())
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=runtime_provider)
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": provider_id,
                    "provider_type": provider_type,
                    "tool_name": "search",
                    "credential_type": "unauthorized",
                }
            ]
        }
    )

    result = builder.build_layers(
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="user-1",
        tools=tools,
        invoke_from=InvokeFrom.DEBUGGER,
    )

    assert result.plugin_tools is None
    assert result.core_tools is not None
    assert [tool.provider_type for tool in result.core_tools.tools] == [provider_type]
    assert [tool.provider_id for tool in result.core_tools.tools] == [provider_id]
    assert [tool.tool_name for tool in result.core_tools.tools] == ["search"]


def test_build_layers_rejects_app_provider_type() -> None:
    runtime_provider = FakeRuntimeProvider(_tool())
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=runtime_provider)
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "app-provider",
                    "provider_type": "app",
                    "tool_name": "search",
                    "credential_type": "unauthorized",
                }
            ]
        }
    )

    with pytest.raises(WorkflowAgentDifyToolsBuildError, match="not supported"):
        builder.build_layers(
            tenant_id="tenant-1",
            app_id="app-1",
            user_id="user-1",
            tools=tools,
            invoke_from=InvokeFrom.DEBUGGER,
        )
    assert runtime_provider.last_agent_tool is None


def test_build_layers_rejects_dataset_retrieval_provider_type() -> None:
    runtime_provider = FakeRuntimeProvider(_tool())
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=runtime_provider)
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "dataset-provider",
                    "provider_type": "dataset-retrieval",
                    "tool_name": "search",
                    "credential_type": "unauthorized",
                }
            ]
        }
    )

    with pytest.raises(WorkflowAgentDifyToolsBuildError) as exc_info:
        builder.build_layers(
            tenant_id="tenant-1",
            app_id="app-1",
            user_id="user-1",
            tools=tools,
            invoke_from=InvokeFrom.DEBUGGER,
        )

    assert exc_info.value.error_code == "agent_tool_provider_not_supported"
    assert runtime_provider.last_agent_tool is None


def test_builds_core_tool_with_missing_required_select_default():
    runtime_provider = FakeRuntimeProvider(_tts_tool())
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=runtime_provider)
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "audio",
                    "provider_type": "builtin",
                    "tool_name": "tts",
                    "credential_type": "unauthorized",
                }
            ]
        }
    )

    result = builder.build_layers(
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="user-1",
        tools=tools,
        invoke_from=InvokeFrom.DEBUGGER,
    )

    assert result.core_tools is not None
    prepared = result.core_tools.tools[0]
    assert prepared.tool_name == "tts"
    assert prepared.runtime_parameters == {"model": "provider-a#model-a"}
    assert runtime_provider.last_use_default_for_missing_form_parameters is True


def test_rejects_duplicate_exposed_tool_names():
    runtime_provider = FakeRuntimeProvider(_tool())
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=runtime_provider)
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "langgenius/search/search",
                    "provider_type": "plugin",
                    "tool_name": "search",
                    "credential_type": "api-key",
                    "credential_id": "credential-1",
                    "runtime_parameters": {"region": "us"},
                },
                {
                    "provider_id": "langgenius/search/search",
                    "provider_type": "plugin",
                    "tool_name": "search",
                    "credential_type": "api-key",
                    "credential_id": "credential-1",
                    "runtime_parameters": {"region": "us"},
                },
            ]
        }
    )

    with pytest.raises(WorkflowAgentDifyToolsBuildError) as exc_info:
        _build(builder, tools)

    assert exc_info.value.error_code == "agent_tool_name_duplicated"
    assert runtime_provider.call_count == 1


def test_rejects_missing_required_runtime_parameter():
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=FakeRuntimeProvider(_tool(runtime_parameters={})))
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "langgenius/search/search",
                    "provider_type": "plugin",
                    "tool_name": "search",
                    "credential_type": "api-key",
                    "credential_id": "credential-1",
                }
            ]
        }
    )

    with pytest.raises(WorkflowAgentDifyToolsBuildError) as exc_info:
        _build(builder, tools)

    assert exc_info.value.error_code == "agent_tool_runtime_parameter_missing"


@pytest.mark.parametrize("tool_name", ["create_research_task", None])
def test_research_tool_uses_sole_bound_agent_knowledge_space(tool_name: str | None) -> None:
    tool = KnowledgeFSProvider().get_tool("create_research_task")
    assert tool is not None
    runtime_provider = FakeRuntimeProvider(tool)
    builder = WorkflowAgentDifyToolsBuilder(
        tool_runtime_provider=runtime_provider,
        provider_tools_lister=lambda **_kwargs: ["create_research_task"],
    )
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "knowledge_fs",
                    "provider_type": "builtin",
                    "tool_name": tool_name,
                    "credential_type": "unauthorized",
                }
            ]
        }
    )

    result = builder.build_layers(
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="user-1",
        tools=tools,
        invoke_from=InvokeFrom.DEBUGGER,
        knowledge_fs_spaces=(
            AgentKnowledgeSpaceConfig(
                id="docs",
                control_space_id="00000000-0000-4000-8000-000000000001",
                name="Docs",
            ),
        ),
    )

    assert result.core_tools is not None
    assert len(result.core_tools.tools) == 1
    prepared = result.core_tools.tools[0]
    resource = {"kind": "knowledge_fs", "control_space_id": "00000000-0000-4000-8000-000000000001"}
    assert runtime_provider.last_agent_tool is not None
    assert runtime_provider.last_agent_tool.tool_parameters["resource"] == resource
    assert prepared.runtime_parameters["resource"] == resource
    assert prepared.name == "create_research_task"
    assert prepared.tool_name == "create_research_task"
    assert "resource" not in prepared.parameters_json_schema["properties"]


@pytest.mark.parametrize("tool_name", ["create_research_task", None])
def test_research_tool_exposes_one_choice_per_bound_agent_knowledge_space(tool_name: str | None) -> None:
    tool = KnowledgeFSProvider().get_tool("create_research_task")
    assert tool is not None
    builder = WorkflowAgentDifyToolsBuilder(
        tool_runtime_provider=FakeRuntimeProvider(tool),
        provider_tools_lister=lambda **_kwargs: ["create_research_task"],
    )
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "knowledge_fs",
                    "provider_type": "builtin",
                    "tool_name": tool_name,
                    "credential_type": "unauthorized",
                    "runtime_parameters": {"resource": "untrusted-selection"},
                }
            ]
        }
    )
    spaces = (
        AgentKnowledgeSpaceConfig(
            id="product",
            control_space_id="00000000-0000-4000-8000-000000000001",
            name="Product Docs",
            description="Product specifications and guides",
        ),
        AgentKnowledgeSpaceConfig(
            id="support",
            control_space_id="00000000-0000-4000-8000-000000000002",
            name="Support Docs",
        ),
    )

    result = builder.build_layers(
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="user-1",
        tools=tools,
        invoke_from=InvokeFrom.DEBUGGER,
        knowledge_fs_spaces=spaces,
    )

    assert result.core_tools is not None
    assert [prepared.name for prepared in result.core_tools.tools] == [
        "create_research_task_1",
        "create_research_task_2",
    ]
    assert [prepared.tool_name for prepared in result.core_tools.tools] == [
        "create_research_task",
        "create_research_task",
    ]
    assert result.tool_labels == {
        "create_research_task_1": tool.entity.identity.label.to_dict(),
        "create_research_task_2": tool.entity.identity.label.to_dict(),
    }
    for prepared, space in zip(result.core_tools.tools, spaces, strict=True):
        assert prepared.runtime_parameters["resource"] == {
            "kind": "knowledge_fs",
            "control_space_id": space.control_space_id,
        }
        assert space.name in prepared.description
        assert space.id in prepared.description
        if space.description:
            assert space.description in prepared.description
        assert "resource" not in prepared.parameters_json_schema["properties"]


def test_research_tool_without_bound_space_requires_binding() -> None:
    tool = KnowledgeFSProvider().get_tool("create_research_task")
    assert tool is not None
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=FakeRuntimeProvider(tool))
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "knowledge_fs",
                    "provider_type": "builtin",
                    "tool_name": "create_research_task",
                    "credential_type": "unauthorized",
                }
            ]
        }
    )

    with pytest.raises(WorkflowAgentDifyToolsBuildError) as exc_info:
        builder.build_layers(
            tenant_id="tenant-1",
            app_id="app-1",
            user_id="user-1",
            tools=tools,
            invoke_from=InvokeFrom.DEBUGGER,
        )

    assert exc_info.value.error_code == "agent_tool_knowledge_space_required"


# ──────────────────────────────────────────────────────────────────────────────
# invoke_from is threaded through to ToolManager
# ──────────────────────────────────────────────────────────────────────────────


def test_invoke_from_is_forwarded_to_tool_runtime_provider():
    """``WorkflowAgentRuntimeRequestBuilder`` passes the *real* runtime
    invocation source (DEBUGGER for draft test run, SERVICE_API for published
    run, etc.). ToolManager uses ``invoke_from`` for credential quotas / rate
    limits / audit tags, so any default-falling-back here would silently
    misattribute usage. Lock in the forwarding behaviour for both
    representative invoke_from values."""
    for invoke_from in (InvokeFrom.DEBUGGER, InvokeFrom.SERVICE_API, InvokeFrom.WEB_APP):
        runtime_provider = FakeRuntimeProvider(_tool())
        builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=runtime_provider)
        tools = AgentSoulToolsConfig.model_validate(
            {
                "dify_tools": [
                    {
                        "provider_id": "langgenius/search/search",
                        "provider_type": "plugin",
                        "tool_name": "search",
                        "credential_type": "api-key",
                        "credential_id": "credential-1",
                        "runtime_parameters": {"region": "us"},
                    }
                ]
            }
        )

        _build(builder, tools, invoke_from=invoke_from)

        assert runtime_provider.last_invoke_from == invoke_from


# ──────────────────────────────────────────────────────────────────────────────
# disabled tools / plugin_id+provider fallback / unauthorized credentials
# ──────────────────────────────────────────────────────────────────────────────


def test_disabled_tools_are_skipped():
    runtime_provider = FakeRuntimeProvider(_tool())
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=runtime_provider)
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "langgenius/search/search",
                    "provider_type": "plugin",
                    "tool_name": "search",
                    "credential_type": "api-key",
                    "credential_id": "credential-1",
                    "runtime_parameters": {"region": "us"},
                    "enabled": False,
                }
            ]
        }
    )

    # All entries are disabled → builder short-circuits and returns None so the
    # request_builder skips adding the tools layer entirely.
    assert _build(builder, tools) is None
    assert runtime_provider.last_agent_tool is None  # ToolManager never queried


def test_plugin_id_plus_provider_fallback_when_provider_id_missing():
    """Frontend may send ``plugin_id`` + ``provider`` instead of the
    concatenated ``provider_id``; the builder must accept both shapes."""
    runtime_provider = FakeRuntimeProvider(_tool())
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=runtime_provider)
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "plugin_id": "langgenius/search",
                    "provider": "search",
                    "provider_type": "plugin",
                    "tool_name": "search",
                    "credential_type": "api-key",
                    "credential_id": "credential-1",
                    "runtime_parameters": {"region": "us"},
                }
            ]
        }
    )

    result = _build(builder, tools)

    assert result is not None
    assert runtime_provider.last_agent_tool is not None
    assert runtime_provider.last_agent_tool.provider_id == "langgenius/search/search"
    assert result.tools[0].plugin_id == "langgenius/search"
    assert result.tools[0].provider == "search"


def test_unauthorized_tool_without_credentials():
    """``credential_type=unauthorized`` removes the ``credential_ref.id``
    requirement (e.g. public Wikipedia / current_time tools)."""

    def _no_credentials_tool() -> FakeTool:
        tool = _tool()
        assert tool.runtime is not None
        tool.runtime.credentials = {}
        return tool

    runtime_provider = FakeRuntimeProvider(_no_credentials_tool())
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=runtime_provider)
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "langgenius/time/time",
                    "provider_type": "plugin",
                    "tool_name": "current_time",
                    "credential_type": "unauthorized",
                    "runtime_parameters": {"region": "us"},
                }
            ]
        }
    )

    result = _build(builder, tools)
    assert result is not None
    assert result.tools[0].credential_type == "unauthorized"
    assert result.tools[0].credentials == {}


# ──────────────────────────────────────────────────────────────────────────────
# Error-code mapping: declaration not found / credential invalid / config
# ──────────────────────────────────────────────────────────────────────────────


def _standard_tools_payload() -> AgentSoulToolsConfig:
    return AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "langgenius/search/search",
                    "provider_type": "plugin",
                    "tool_name": "search",
                    "credential_type": "api-key",
                    "credential_id": "credential-1",
                    "runtime_parameters": {"region": "us"},
                }
            ]
        }
    )


def test_prepares_selector_objects_without_pinning_model_arguments() -> None:
    tool = _tool()
    for name, kind in (("model", "model-selector"), ("app", "app-selector")):
        tool.entity.parameters.append(
            ToolParameter.model_validate(
                {"name": name, "type": kind, "form": "form", "label": {"en_US": name}, "required": True}
            )
        )
    tools = _standard_tools_payload()
    selection = {"model": "m", "provider": "p", "model_type": "llm", "completion_params": {"temperature": 0}}
    tools.dify_tools[0].runtime_parameters.update({"model": selection, "app": {"app_id": "id"}, "query": "ignored"})
    result = _build(WorkflowAgentDifyToolsBuilder(tool_runtime_provider=FakeRuntimeProvider(tool)), tools)
    assert result is not None
    prepared = result.tools[0]
    assert prepared.runtime_parameters == {"region": "us", "model": selection, "app": {"app_id": "id"}}
    assert prepared.parameters_json_schema["required"] == ["query"]


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (ToolNotFoundError("sensitive detail"), "agent_tool_action_not_found"),
        (TimeoutError("sensitive detail"), "agent_tool_catalog_unavailable"),
    ],
)
def test_runtime_failures_distinguish_actions_from_provider_outages(failure: Exception, code: str) -> None:
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=FakeRuntimeProvider(failure))
    with pytest.raises(WorkflowAgentDifyToolsBuildError) as caught:
        _build(builder, _standard_tools_payload())
    assert caught.value.error_code == code
    assert "sensitive detail" not in str(caught.value)


def test_research_rejects_unbound_author_supplied_resource_before_runtime_resolution() -> None:
    provider = FakeRuntimeProvider(_tool())
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=provider)
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_type": "builtin",
                    "provider_id": "knowledge_fs",
                    "tool_name": "create_research_task",
                    "runtime_parameters": {"resource": "forged"},
                    "credential_type": "unauthorized",
                }
            ]
        }
    )
    with pytest.raises(WorkflowAgentDifyToolsBuildError) as caught:
        _build(builder, tools)
    assert caught.value.error_code == "agent_tool_knowledge_space_required"
    assert provider.call_count == 0


def test_tool_provider_not_found_maps_to_declaration_not_found():
    from core.tools.errors import ToolProviderNotFoundError

    builder = WorkflowAgentDifyToolsBuilder(
        tool_runtime_provider=FakeRuntimeProvider(ToolProviderNotFoundError("provider gone"))
    )
    with pytest.raises(WorkflowAgentDifyToolsBuildError) as exc_info:
        _build(builder, _standard_tools_payload())
    assert exc_info.value.error_code == "agent_tool_declaration_not_found"


def test_credential_validation_error_maps_to_credential_invalid():
    from core.tools.errors import ToolProviderCredentialValidationError

    builder = WorkflowAgentDifyToolsBuilder(
        tool_runtime_provider=FakeRuntimeProvider(ToolProviderCredentialValidationError("creds expired"))
    )
    with pytest.raises(WorkflowAgentDifyToolsBuildError) as exc_info:
        _build(builder, _standard_tools_payload())
    assert exc_info.value.error_code == "agent_tool_credential_invalid"
    assert "credential validation failed" in str(exc_info.value)


def test_generic_value_error_maps_to_config_invalid():
    """Bare ``ValueError`` from ToolManager (e.g. "runtime not found") becomes
    ``agent_tool_config_invalid`` — distinct from
    ``agent_tool_declaration_not_found`` so callers can render a different
    hint."""
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=FakeRuntimeProvider(ValueError("runtime missing")))
    with pytest.raises(WorkflowAgentDifyToolsBuildError) as exc_info:
        _build(builder, _standard_tools_payload())
    assert exc_info.value.error_code == "agent_tool_config_invalid"


# ──────────────────────────────────────────────────────────────────────────────
# Non-scalar credentials rejected instead of silently str()'d
# ──────────────────────────────────────────────────────────────────────────────


def test_rejects_non_scalar_credential_value():
    """If a credential ever shows up shaped like ``{"access_token": "..."}``,
    ``str(value)`` would forward a Python repr to the plugin daemon. The
    builder should refuse and surface an explicit error code so an operator
    fixes the credential schema instead of debugging a daemon JSON parse
    failure."""

    def _dict_credential_tool() -> FakeTool:
        tool = _tool()
        assert tool.runtime is not None
        tool.runtime.credentials = {"oauth": {"access_token": "secret", "expires_in": 3600}}
        return tool

    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=FakeRuntimeProvider(_dict_credential_tool()))
    with pytest.raises(WorkflowAgentDifyToolsBuildError) as exc_info:
        _build(builder, _standard_tools_payload())
    assert exc_info.value.error_code == "agent_tool_credential_shape_invalid"


# ──────────────────────────────────────────────────────────────────────────────
# Legacy payload normalization
# ──────────────────────────────────────────────────────────────────────────────


def test_legacy_provider_name_and_tool_parameters_normalized():
    """Old Composer save payloads used ``provider_name`` / ``tool_parameters``
    keys. The ``@model_validator(mode="before")`` on AgentSoulDifyToolConfig
    rewrites them in-place so reading historical Agent Soul snapshots from the
    DB still works."""
    config = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_name": "langgenius/search/search",
                    "provider_type": "plugin",
                    "tool_name": "search",
                    "credential_type": "api-key",
                    "credential_id": "credential-1",
                    "tool_parameters": {"region": "us"},
                }
            ]
        }
    )

    tool = config.dify_tools[0]
    assert tool.provider_id == "langgenius/search/search"
    assert tool.runtime_parameters == {"region": "us"}
    assert tool.credential_ref is not None
    assert tool.credential_ref.id == "credential-1"


@pytest.mark.parametrize("provider_type", ["api", "workflow"])
def test_provider_scoped_tool_accepts_authorized_without_credential_id(provider_type: str):
    """``api`` / ``workflow`` credentials live on the provider record, so the
    runtime resolves them from ``provider_id`` alone. An authorized tool of
    these types must validate without a fabricated ``credential_ref.id``."""
    config = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "api-provider-1",
                    "provider_type": provider_type,
                    "tool_name": "get_pet",
                    "credential_type": "api-key",
                }
            ]
        }
    )

    tool = config.dify_tools[0]
    # No id is invented; the provider_id already locates the credential.
    assert tool.credential_ref is None
    assert tool.credential_type == "api-key"


@pytest.mark.parametrize("provider_type", ["plugin", "builtin"])
def test_tool_scoped_provider_still_requires_credential_id(provider_type: str):
    """Tool-level credential providers (plugin / builtin) select a specific
    stored secret, so an authorized tool without a ``credential_ref.id`` is
    still rejected at the config boundary."""
    with pytest.raises(ValueError, match="credential_ref.id is required"):
        AgentSoulToolsConfig.model_validate(
            {
                "dify_tools": [
                    {
                        "provider_id": "langgenius/search/search",
                        "provider_type": provider_type,
                        "tool_name": "search",
                        "credential_type": "api-key",
                    }
                ]
            }
        )


# ── provider-level entries (tool_name omitted = all tools of the provider) ───


def test_provider_level_entry_expands_to_all_tools() -> None:
    runtime_provider = FakeRuntimeProvider(_tool())
    listed: list[tuple[str, str, ToolProviderType]] = []

    def lister(*, tenant_id: str, provider_type: ToolProviderType, provider_id: str) -> list[str]:
        listed.append((tenant_id, provider_id, provider_type))
        return ["search", "image_search"]

    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=runtime_provider, provider_tools_lister=lister)
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "langgenius/search/search",
                    "provider_type": "plugin",
                    "credential_type": "unauthorized",
                }
            ]
        }
    )

    result = builder.build_layers(
        tenant_id="tenant-1", app_id="app-1", user_id="user-1", tools=tools, invoke_from=InvokeFrom.DEBUGGER
    )

    assert result.plugin_tools is not None
    assert [tool.tool_name for tool in result.plugin_tools.tools] == ["search", "image_search"]
    assert set(result.tool_labels) == {"search", "image_search"}
    assert all(label["zh_Hans"] == "搜索" for label in result.tool_labels.values())
    assert listed == [("tenant-1", "langgenius/search/search", ToolProviderType.PLUGIN)]


def test_explicit_tool_entry_wins_over_provider_expansion():
    builder = WorkflowAgentDifyToolsBuilder(
        tool_runtime_provider=FakeRuntimeProvider(_tool()),
        provider_tools_lister=lambda *, tenant_id, provider_type, provider_id: ["search", "image_search"],
    )
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "langgenius/search/search",
                    "provider_type": "plugin",
                    "credential_type": "unauthorized",
                },
                {
                    "provider_id": "langgenius/search/search",
                    "provider_type": "plugin",
                    "tool_name": "search",
                    "credential_type": "unauthorized",
                    "runtime_parameters": {"region": "eu"},
                    "max_calls_per_run": 3,
                },
            ]
        }
    )

    result = _build(builder, tools)

    # the expansion skips "search" (explicit entry wins); no duplicate error
    assert result is not None
    assert sorted(tool.tool_name for tool in result.tools) == ["image_search", "search"]
    assert {tool.tool_name: tool.max_calls_per_run for tool in result.tools} == {"search": 3, "image_search": None}


def test_provider_level_entry_with_no_tools_maps_to_declaration_not_found():
    builder = WorkflowAgentDifyToolsBuilder(
        tool_runtime_provider=FakeRuntimeProvider(_tool()),
        provider_tools_lister=lambda *, tenant_id, provider_type, provider_id: [],
    )
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "langgenius/search/search",
                    "provider_type": "plugin",
                    "credential_type": "unauthorized",
                }
            ]
        }
    )

    with pytest.raises(WorkflowAgentDifyToolsBuildError) as exc_info:
        _build(builder, tools)
    assert exc_info.value.error_code == "agent_tool_declaration_not_found"


def test_provider_level_entry_unknown_provider_maps_to_declaration_not_found():
    from core.tools.errors import ToolProviderNotFoundError

    def lister(*, tenant_id: str, provider_type: ToolProviderType, provider_id: str) -> list[str]:
        raise ToolProviderNotFoundError("provider gone")

    builder = WorkflowAgentDifyToolsBuilder(
        tool_runtime_provider=FakeRuntimeProvider(_tool()), provider_tools_lister=lister
    )
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "langgenius/search/search",
                    "provider_type": "plugin",
                    "credential_type": "unauthorized",
                }
            ]
        }
    )

    with pytest.raises(WorkflowAgentDifyToolsBuildError) as exc_info:
        _build(builder, tools)
    assert exc_info.value.error_code == "agent_tool_declaration_not_found"


def test_list_provider_tool_names_reads_builtin_provider(
    monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
):
    """The default provider-tools lister maps ToolManager's provider controller
    to the plain name list the expansion step consumes."""
    from types import SimpleNamespace

    from core.workflow.nodes.agent_v2 import dify_tools_builder as module

    provider = SimpleNamespace(
        get_tools=lambda: [
            SimpleNamespace(entity=SimpleNamespace(identity=SimpleNamespace(name="ddg_search"))),
            SimpleNamespace(entity=SimpleNamespace(identity=SimpleNamespace(name="ddg_news"))),
        ]
    )
    captured: dict[str, str] = {}

    def fake_get_builtin_provider(provider_id, tenant_id):
        captured["provider_id"] = provider_id
        captured["tenant_id"] = tenant_id
        return provider

    monkeypatch.setattr(module.ToolManager, "get_builtin_provider", staticmethod(fake_get_builtin_provider))

    names = module._list_provider_tool_names(
        session_maker=sqlite_session_factory,
        tenant_id="tenant-1",
        provider_type=module.ToolProviderType.BUILT_IN,
        provider_id="langgenius/duckduckgo/duckduckgo",
    )

    assert names == ["ddg_search", "ddg_news"]
    assert captured == {"provider_id": "langgenius/duckduckgo/duckduckgo", "tenant_id": "tenant-1"}


def _persist_mcp_provider(session: Session, *, tenant_id: str, server_identifier: str) -> MCPToolProvider:
    provider = MCPToolProvider(
        name=f"{server_identifier} server",
        server_identifier=server_identifier,
        server_url="encrypted-url",
        server_url_hash=f"{server_identifier}-hash",
        icon="icon.svg",
        tenant_id=tenant_id,
        user_id="user-1",
        identity_mode="off",
    )
    session.add(provider)
    session.commit()
    return provider


def test_list_provider_tool_names_raises_when_workflow_provider_is_missing(
    sqlite_session_factory: sessionmaker[Session],
):
    """The workflow branch reads the provider row through the injected session maker."""
    with pytest.raises(ToolProviderNotFoundError, match="workflow provider"):
        _list_provider_tool_names(
            session_maker=sqlite_session_factory,
            tenant_id="tenant-1",
            provider_type=ToolProviderType.WORKFLOW,
            provider_id="00000000-0000-0000-0000-000000000000",
        )


def test_resolve_mcp_provider_id_reads_persisted_provider(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
):
    """Both persisted reference forms resolve to the server identifier through the injected maker."""
    provider = _persist_mcp_provider(sqlite_session, tenant_id="tenant-1", server_identifier="mcp-server-1")

    by_id = _resolve_mcp_provider_id(
        session_maker=sqlite_session_factory, tenant_id="tenant-1", provider_id=provider.id
    )
    by_identifier = _resolve_mcp_provider_id(
        session_maker=sqlite_session_factory, tenant_id="tenant-1", provider_id="mcp-server-1"
    )

    assert by_id == "mcp-server-1"
    assert by_identifier == "mcp-server-1"


def test_resolve_mcp_provider_id_raises_for_unknown_or_foreign_provider(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
):
    provider = _persist_mcp_provider(sqlite_session, tenant_id="tenant-2", server_identifier="mcp-server-2")

    with pytest.raises(ToolProviderNotFoundError, match="mcp provider"):
        _resolve_mcp_provider_id(session_maker=sqlite_session_factory, tenant_id="tenant-1", provider_id="unknown")
    with pytest.raises(ToolProviderNotFoundError, match="mcp provider"):
        _resolve_mcp_provider_id(session_maker=sqlite_session_factory, tenant_id="tenant-1", provider_id=provider.id)


@pytest.mark.usefixtures("unbound_session_factory")
def test_build_layers_default_resolver_uses_injected_session_maker(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
):
    """Without a custom resolver, MCP provider ids are normalized from rows read via the injected maker.

    The process-wide factory is unbound here, so the lookup succeeds only through the injected maker.
    """
    provider = _persist_mcp_provider(sqlite_session, tenant_id="tenant-1", server_identifier="mcp-server-1")
    builder = WorkflowAgentDifyToolsBuilder(
        tool_runtime_provider=FakeRuntimeProvider(_tool()),
        session_maker=sqlite_session_factory,
    )
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": provider.id,
                    "provider_type": "mcp",
                    "tool_name": "search",
                    "credential_type": "unauthorized",
                }
            ]
        }
    )

    result = builder.build_layers(
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="user-1",
        tools=tools,
        invoke_from=InvokeFrom.DEBUGGER,
    )

    assert result.core_tools is not None
    assert result.core_tools.tools[0].provider_id == "mcp-server-1"


def _variable_pool(values: dict[tuple[str, ...], Any]) -> Any:
    from graphon.runtime.variable_pool import VariablePool

    pool = VariablePool()
    for selector, value in values.items():
        pool.add(selector, value)
    return pool


def _user_email_plugin_tool() -> FakeTool:
    parameters = [
        ToolParameter(
            name="query",
            label=I18nObject(en_US="Query"),
            type=ToolParameter.ToolParameterType.STRING,
            form=ToolParameter.ToolParameterForm.LLM,
            required=True,
            llm_description="Leave balance query.",
        ),
        ToolParameter(
            name="user_email",
            label=I18nObject(en_US="User Email"),
            type=ToolParameter.ToolParameterType.STRING,
            form=ToolParameter.ToolParameterForm.LLM,
            required=True,
            llm_description="Target user email.",
        ),
        ToolParameter(
            name="region",
            label=I18nObject(en_US="Region"),
            type=ToolParameter.ToolParameterType.SELECT,
            form=ToolParameter.ToolParameterForm.FORM,
            required=True,
            options=[
                {"value": "us", "label": {"en_US": "US"}},
                {"value": "eu", "label": {"en_US": "EU"}},
            ],
        ),
    ]
    entity = ToolEntity(
        identity=ToolIdentity(
            author="langgenius",
            name="leave_balance",
            label=I18nObject(en_US="Leave Balance"),
            provider="hr",
        ),
        description=ToolDescription(human=I18nObject(en_US="HR"), llm="Query leave balances."),
        parameters=parameters,
    )
    return FakeTool(entity=entity, runtime=ToolRuntime(tenant_id="tenant-1", credentials={"api_key": "k"}))


def test_build_layers_resolves_workflow_variables_and_hides_bound_llm_parameters_for_plugin_tool():
    tool = _user_email_plugin_tool()
    pool = _variable_pool(
        {
            ("start", "user_email"): "alice@example.com",
            ("sys", "region"): "eu",
        }
    )
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "langgenius/hr/hr",
                    "provider_type": "plugin",
                    "tool_name": "leave_balance",
                    "credential_type": "api-key",
                    "credential_ref": {"type": "tool", "id": "cred-1"},
                    "runtime_parameters": {
                        "user_email": "{{#start.user_email#}}",
                        "region": "{{#sys.region#}}",
                    },
                }
            ]
        }
    )
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=FakeRuntimeProvider(tool))

    result = builder.build_layers(
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="user-1",
        tools=tools,
        invoke_from=InvokeFrom.WEB_APP,
        variable_pool=pool,
    )

    assert result.plugin_tools is not None
    prepared = result.plugin_tools.tools[0]
    assert prepared.runtime_parameters == {"user_email": "alice@example.com", "region": "eu"}
    assert "user_email" not in prepared.parameters_json_schema["properties"]
    assert "user_email" not in prepared.parameters_json_schema["required"]
    assert "query" in prepared.parameters_json_schema["properties"]
    forms = {parameter.name: parameter.form.value for parameter in prepared.parameters}
    assert forms == {"query": "llm", "user_email": "form", "region": "form"}
    # Original declaration on the tool runtime must stay unmutated.
    original_forms = {parameter.name: parameter.form for parameter in tool.entity.parameters}
    assert original_forms["user_email"] is ToolParameter.ToolParameterForm.LLM


def test_build_layers_resolves_workflow_variables_and_hides_bound_llm_parameters_for_core_tool():
    from core.tools.builtin_tool.tool import BuiltinTool

    class _FakeBuiltinTool(BuiltinTool):
        def __init__(self) -> None:
            parameters = [
                ToolParameter(
                    name="query",
                    label=I18nObject(en_US="Query"),
                    type=ToolParameter.ToolParameterType.STRING,
                    form=ToolParameter.ToolParameterForm.LLM,
                    required=True,
                ),
                ToolParameter(
                    name="user_email",
                    label=I18nObject(en_US="User Email"),
                    type=ToolParameter.ToolParameterType.STRING,
                    form=ToolParameter.ToolParameterForm.LLM,
                    required=True,
                ),
                ToolParameter(
                    name="count",
                    label=I18nObject(en_US="Count"),
                    type=ToolParameter.ToolParameterType.NUMBER,
                    form=ToolParameter.ToolParameterForm.LLM,
                    required=False,
                ),
            ]
            entity = ToolEntity(
                identity=ToolIdentity(
                    author="langgenius",
                    name="leave_balance",
                    label=I18nObject(en_US="Leave Balance"),
                    provider="hr",
                ),
                description=ToolDescription(human=I18nObject(en_US="HR"), llm="Query leave balances."),
                parameters=parameters,
            )
            super().__init__(entity=entity, runtime=ToolRuntime(tenant_id="tenant-1", credentials={}), provider="hr")

        @override
        def _invoke(
            self,
            session: Session,
            user_id: str,
            tool_parameters: dict[str, Any],
            conversation_id: str | None = None,
            app_id: str | None = None,
            message_id: str | None = None,
        ) -> Generator[ToolInvokeMessage]:
            raise NotImplementedError

    tool = _FakeBuiltinTool()
    pool = _variable_pool(
        {
            ("conversation", "user_email"): "bob@example.com",
            ("upstream", "count"): 3,
        }
    )
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "hr",
                    "provider_type": "builtin",
                    "tool_name": "leave_balance",
                    "credential_type": "unauthorized",
                    "runtime_parameters": {
                        "user_email": "user:{{#conversation.user_email#}}",
                        "count": "{{#upstream.count#}}",
                    },
                }
            ]
        }
    )
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=FakeRuntimeProvider(tool))

    result = builder.build_layers(
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="user-1",
        tools=tools,
        invoke_from=InvokeFrom.WEB_APP,
        variable_pool=pool,
    )

    assert result.core_tools is not None
    prepared = result.core_tools.tools[0]
    assert prepared.runtime_parameters == {"user_email": "user:bob@example.com", "count": 3}
    assert set(prepared.parameters_json_schema["properties"]) == {"query"}
    assert prepared.parameters_json_schema["required"] == ["query"]
    forms = {parameter.name: parameter.form.value for parameter in prepared.parameters}
    assert forms == {"query": "llm", "user_email": "form", "count": "form"}


def test_build_layers_fails_on_missing_or_null_bound_workflow_variable():
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "langgenius/hr/hr",
                    "provider_type": "plugin",
                    "tool_name": "leave_balance",
                    "credential_type": "api-key",
                    "credential_ref": {"type": "tool", "id": "cred-1"},
                    "runtime_parameters": {
                        "user_email": "{{#start.user_email#}}",
                        "region": "us",
                    },
                }
            ]
        }
    )
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=FakeRuntimeProvider(_user_email_plugin_tool()))

    with pytest.raises(WorkflowAgentDifyToolsBuildError) as missing_exc:
        builder.build_layers(
            tenant_id="tenant-1",
            app_id="app-1",
            user_id="user-1",
            tools=tools,
            invoke_from=InvokeFrom.WEB_APP,
            variable_pool=_variable_pool({}),
        )
    assert missing_exc.value.error_code == "agent_tool_variable_not_found"

    with pytest.raises(WorkflowAgentDifyToolsBuildError) as null_exc:
        builder.build_layers(
            tenant_id="tenant-1",
            app_id="app-1",
            user_id="user-1",
            tools=tools,
            invoke_from=InvokeFrom.WEB_APP,
            variable_pool=_variable_pool({("start", "user_email"): None}),
        )
    assert null_exc.value.error_code == "agent_tool_runtime_parameter_missing"


def test_build_layers_leaves_template_strings_untouched_when_variable_pool_is_none():
    tool = _user_email_plugin_tool()
    tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_id": "langgenius/hr/hr",
                    "provider_type": "plugin",
                    "tool_name": "leave_balance",
                    "credential_type": "api-key",
                    "credential_ref": {"type": "tool", "id": "cred-1"},
                    "runtime_parameters": {
                        "user_email": "{{#start.user_email#}}",
                        "region": "us",
                    },
                }
            ]
        }
    )
    builder = WorkflowAgentDifyToolsBuilder(tool_runtime_provider=FakeRuntimeProvider(tool))

    result = builder.build_layers(
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="user-1",
        tools=tools,
        invoke_from=InvokeFrom.WEB_APP,
        variable_pool=None,
    )

    assert result.plugin_tools is not None
    prepared = result.plugin_tools.tools[0]
    assert prepared.runtime_parameters["user_email"] == "{{#start.user_email#}}"
    assert "user_email" not in prepared.parameters_json_schema["properties"]
