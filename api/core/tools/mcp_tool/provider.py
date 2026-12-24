from typing import Any, Self, override

from jsonschema import Draft202012Validator, SchemaError

from core.entities.mcp_provider import IdentityMode, MCPProviderEntity
from core.mcp.types import Tool as RemoteMCPTool
from core.tools.__base.tool_provider import ToolProviderController
from core.tools.__base.tool_runtime import ToolRuntime
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import (
    ToolDescription,
    ToolEntity,
    ToolIdentity,
    ToolParameter,
    ToolProviderEntityWithPlugin,
    ToolProviderIdentity,
    ToolProviderType,
)
from core.tools.errors import ToolNotFoundError
from core.tools.mcp_tool.tool import MCPTool
from models.tools import MCPToolProvider
from services.tools.tools_transform_service import ToolTransformService


class MCPToolProviderController(ToolProviderController[ToolProviderEntityWithPlugin, MCPTool]):
    def __init__(
        self,
        entity: ToolProviderEntityWithPlugin,
        server_identifier: str,
        tenant_id: str,
        server_url: str,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
        sse_read_timeout: float | None = None,
        identity_mode: IdentityMode = IdentityMode.OFF,
    ):
        super().__init__(entity)
        self.entity: ToolProviderEntityWithPlugin = entity
        self.tenant_id = tenant_id
        self.server_identifier = server_identifier
        self.server_url = server_url
        self.headers = headers or {}
        self.timeout = timeout
        self.sse_read_timeout = sse_read_timeout
        self.identity_mode: IdentityMode = identity_mode

    @property
    @override
    def provider_type(self) -> ToolProviderType:
        """
        returns the type of the provider

        :return: type of the provider
        """
        return ToolProviderType.MCP

    @classmethod
    def from_db(cls, db_provider: MCPToolProvider) -> Self:
        """
        from db provider
        """
        # Convert to entity first
        provider_entity = db_provider.to_entity()
        return cls.from_entity(provider_entity)

    @classmethod
    def from_entity(cls, entity: MCPProviderEntity) -> Self:
        """
        create a MCPToolProviderController from a MCPProviderEntity
        """
        declarations = [
            declaration
            for raw_tool in entity.tools
            if (declaration := cls.compatible_declaration(raw_tool)) is not None
        ]

        tools = [
            ToolEntity(
                identity=ToolIdentity(
                    author="Anonymous",  # Tool level author is not stored
                    name=remote_mcp_tool.name,
                    # Prefer the server-provided human-readable title and fall
                    # back to the programmatic name when the server omitted the
                    # title or returned ``title: null`` (e.g. Exa's MCP server).
                    label=I18nObject(
                        en_US=remote_mcp_tool.title or remote_mcp_tool.name,
                        zh_Hans=remote_mcp_tool.title or remote_mcp_tool.name,
                    ),
                    provider=entity.server_identifier,
                    icon=entity.icon if isinstance(entity.icon, str) else "",
                ),
                parameters=parameters,
                description=ToolDescription(
                    human=I18nObject(
                        en_US=remote_mcp_tool.description or "", zh_Hans=remote_mcp_tool.description or ""
                    ),
                    llm=remote_mcp_tool.description or "",
                ),
                output_schema=remote_mcp_tool.outputSchema or {},
                has_runtime_parameters=len(remote_mcp_tool.inputSchema) > 0,
            )
            for remote_mcp_tool, parameters in declarations
        ]
        if not entity.icon:
            raise ValueError("Database provider icon is required")
        return cls(
            entity=ToolProviderEntityWithPlugin(
                identity=ToolProviderIdentity(
                    author="Anonymous",  # Provider level author is not stored in entity
                    name=entity.name,
                    label=I18nObject(en_US=entity.name, zh_Hans=entity.name),
                    description=I18nObject(en_US="", zh_Hans=""),
                    icon=entity.icon if isinstance(entity.icon, str) else "",
                ),
                plugin_id=None,
                credentials_schema=[],
                tools=tools,
            ),
            server_identifier=entity.server_identifier,
            tenant_id=entity.tenant_id,
            server_url=entity.server_url,
            headers=entity.headers,
            timeout=entity.timeout,
            sse_read_timeout=entity.sse_read_timeout,
            identity_mode=entity.identity_mode,
        )

    @classmethod
    def compatible_declaration(cls, raw_tool: object) -> tuple[RemoteMCPTool, list[ToolParameter]] | None:
        """Admit one public action only when its declared schemas convert natively.

        Returns None for an invalid/unsupported action, leaving valid siblings
        usable. This pure boundary catches declaration/conversion failures only;
        provider ownership, credential, configuration and transport errors remain
        with their existing owners and are never swallowed here.
        """
        try:
            tool = RemoteMCPTool.model_validate(raw_tool)
            if not tool.name.strip():
                return None
            Draft202012Validator.check_schema(tool.inputSchema)
            if tool.outputSchema is not None:
                Draft202012Validator.check_schema(tool.outputSchema)
            return tool, cls.parameters_from_schema(tool.inputSchema)
        except (TypeError, ValueError, AttributeError, SchemaError):
            return None

    @staticmethod
    def parameters_from_schema(schema: dict[str, Any]) -> list[ToolParameter]:
        """Convert a public cached input declaration without constructing a provider.

        Uses the ordinary native MCP mapping, with no credentials, sessions or
        transport. Invalid schemas retain the native converter's failure behavior.
        """
        return ToolTransformService.convert_mcp_schema_to_parameter(schema)

    def _validate_credentials(self, user_id: str, credentials: dict[str, Any]):
        """
        validate the credentials of the provider
        """
        pass

    @override
    def get_tool(self, tool_name: str) -> MCPTool:
        """
        return tool with given name
        """
        tool_entity = next(
            (tool_entity for tool_entity in self.entity.tools if tool_entity.identity.name == tool_name), None
        )

        if not tool_entity:
            raise ToolNotFoundError(f"Tool with name {tool_name} not found")

        return MCPTool(
            entity=tool_entity,
            runtime=ToolRuntime(tenant_id=self.tenant_id),
            tenant_id=self.tenant_id,
            icon=self.entity.identity.icon,
            server_url=self.server_url,
            server_identifier=self.server_identifier,
            headers=self.headers,
            timeout=self.timeout,
            sse_read_timeout=self.sse_read_timeout,
            identity_mode=self.identity_mode,
        )

    def get_tools(self) -> list[MCPTool]:
        """
        get all tools
        """
        return [
            MCPTool(
                entity=tool_entity,
                runtime=ToolRuntime(tenant_id=self.tenant_id),
                tenant_id=self.tenant_id,
                icon=self.entity.identity.icon,
                server_url=self.server_url,
                server_identifier=self.server_identifier,
                headers=self.headers,
                timeout=self.timeout,
                sse_read_timeout=self.sse_read_timeout,
                identity_mode=self.identity_mode,
            )
            for tool_entity in self.entity.tools
        ]
