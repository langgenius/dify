from __future__ import annotations

import base64
import json
import logging
from collections.abc import Generator, Mapping
from copy import deepcopy
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Protocol, Self, cast, override

from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.db.session_factory import session_has_checked_out_connection, sessionmaker_for
from core.entities.mcp_provider import IdentityMode, MCPProviderEntity
from core.mcp.auth_client import MCPClientWithAuthRetry
from core.mcp.error import MCPConnectionError
from core.mcp.mcp_client import MCPToolArguments
from core.mcp.types import (
    AudioContent,
    BlobResourceContents,
    CallToolResult,
    EmbeddedResource,
    ImageContent,
    TextContent,
    TextResourceContents,
)
from core.tools.__base.tool import Tool
from core.tools.__base.tool_runtime import ToolRuntime
from core.tools.entities.tool_entities import ToolEntity, ToolInvokeMessage, ToolProviderType
from core.tools.errors import ToolInvokeError
from enums import DeploymentEdition
from graphon.model_runtime.entities.llm_entities import LLMUsage, LLMUsageMetadata

logger = logging.getLogger(__name__)

# Custom header used to carry the forwarded SSO access token. Picked to avoid
# stomping on the workspace-scoped Authorization header (provider OAuth /
# user-supplied custom credentials), which would silently break those flows.
FORWARDED_IDENTITY_HEADER = "X-Dify-SSO-Token"


def schema_accepts_multiple_types(schema: Mapping[str, Any]) -> bool:
    """Whether a JSON schema property accepts more than one JSON type, e.g. `string` or `array`."""
    branches = [schema]
    for union_key in ("anyOf", "oneOf"):
        union_schemas = schema.get(union_key)
        if isinstance(union_schemas, list):
            branches.extend(branch for branch in union_schemas if isinstance(branch, Mapping))

    type_names: set[str] = set()
    for branch in branches:
        declared = branch.get("type")
        for type_name in declared if isinstance(declared, list) else [declared]:
            if isinstance(type_name, str) and type_name != "null":
                type_names.add("number" if type_name in ("integer", "float") else type_name)
    return len(type_names) > 1


class _MCPClientHandle(Protocol):
    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        exc_type: type | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...

    def invoke_tool(self, tool_name: str, tool_args: MCPToolArguments) -> CallToolResult: ...


class _MCPClientFactory(Protocol):
    def __call__(
        self,
        *,
        server_url: str,
        headers: dict[str, str],
        timeout: float | None,
        sse_read_timeout: float | None,
        provider_entity: MCPProviderEntity,
        forward_identity_active: bool,
        session_factory: sessionmaker[Session],
        auth_session: Session | None,
    ) -> _MCPClientHandle: ...


@dataclass(frozen=True, slots=True)
class _PreparedRemoteMCPToolInvocation:
    server_url: str
    headers: dict[str, str]
    provider_entity: MCPProviderEntity
    session_factory: sessionmaker[Session]
    auth_session: Session | None
    tool_parameters: MCPToolArguments
    user_id: str | None
    app_id: str | None
    forward_identity_active: bool


def _default_mcp_client_factory(
    *,
    server_url: str,
    headers: dict[str, str],
    timeout: float | None,
    sse_read_timeout: float | None,
    provider_entity: MCPProviderEntity,
    forward_identity_active: bool,
    session_factory: sessionmaker[Session],
    auth_session: Session | None,
) -> MCPClientWithAuthRetry:
    return MCPClientWithAuthRetry(
        server_url=server_url,
        headers=headers,
        timeout=timeout,
        sse_read_timeout=sse_read_timeout,
        provider_entity=provider_entity,
        forward_identity_active=forward_identity_active,
        session_factory=session_factory,
        auth_session=auth_session,
    )


class MCPTool(Tool):
    def __init__(
        self,
        entity: ToolEntity,
        runtime: ToolRuntime,
        tenant_id: str,
        icon: str,
        server_url: str,
        server_identifier: str,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
        sse_read_timeout: float | None = None,
        identity_mode: IdentityMode = IdentityMode.OFF,
        mcp_client_factory: _MCPClientFactory | None = None,
    ):
        super().__init__(entity, runtime)
        self.tenant_id = tenant_id
        self.icon = icon
        self.server_url = server_url
        self.server_identifier = server_identifier
        self.headers = headers or {}
        self.timeout = timeout
        self.sse_read_timeout = sse_read_timeout
        self.identity_mode: IdentityMode = identity_mode
        self._mcp_client_factory: _MCPClientFactory = (
            mcp_client_factory if mcp_client_factory is not None else _default_mcp_client_factory
        )
        self._latest_usage = LLMUsage.empty_usage()

    @override
    def tool_provider_type(self) -> ToolProviderType:
        return ToolProviderType.MCP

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
        prepared_invocation = self._prepare_remote_mcp_tool(
            tool_parameters, user_id=user_id, app_id=app_id, session=session
        )
        yield from self._stream_remote_mcp_result(prepared_invocation)

    def _stream_remote_mcp_result(
        self, prepared_invocation: _PreparedRemoteMCPToolInvocation
    ) -> Generator[ToolInvokeMessage]:
        result = self._execute_remote_mcp_tool(prepared_invocation)

        # Extract usage metadata from MCP protocol's _meta field
        self._latest_usage = self._derive_usage_from_result(result)

        # handle dify tool output
        for content in result.content:
            match content:
                case TextContent():
                    yield from self._process_text_content(content)
                case ImageContent() | AudioContent():
                    yield self.create_blob_message(
                        blob=base64.b64decode(content.data), meta={"mime_type": content.mimeType}
                    )
                case EmbeddedResource():
                    resource = content.resource
                    match resource:
                        case TextResourceContents():
                            yield self.create_text_message(resource.text)
                        case BlobResourceContents():
                            mime_type = resource.mimeType or "application/octet-stream"
                            yield self.create_blob_message(
                                blob=base64.b64decode(resource.blob), meta={"mime_type": mime_type}
                            )
                        case _:
                            raise ToolInvokeError(f"Unsupported embedded resource type: {type(resource)}")
                case _:
                    logger.warning("Unsupported content type=%s", type(content))

        # handle MCP structured output
        if self.entity.output_schema and result.structuredContent:
            for k, v in result.structuredContent.items():
                yield self.create_variable_message(k, v)
        elif result.structuredContent:
            yield self.create_json_message(result.structuredContent)

    def _process_text_content(self, content: TextContent) -> Generator[ToolInvokeMessage]:
        """Process text content and yield appropriate messages."""
        # Check if content looks like JSON before attempting to parse
        text = content.text.strip()
        if text and text[0] in ("{", "[") and text[-1] in ("}", "]"):
            try:
                content_json = json.loads(text)
                yield from self._process_json_content(content_json)
                return
            except json.JSONDecodeError:
                pass

        # If not JSON or parsing failed, treat as plain text
        yield self.create_text_message(content.text)

    def _process_json_content(self, content_json: Any) -> Generator[ToolInvokeMessage]:
        """Process JSON content based on its type."""
        match content_json:
            case dict():
                yield self.create_json_message(content_json)
            case list():
                yield from self._process_json_list(content_json)
            case _:
                # For primitive types (str, int, bool, etc.), convert to string
                yield self.create_text_message(str(content_json))

    def _process_json_list(self, json_list: list) -> Generator[ToolInvokeMessage]:
        """Process a list of JSON items."""
        if any(not isinstance(item, dict) for item in json_list):
            # If the list contains any non-dict item, treat the entire list as a text message.
            yield self.create_text_message(str(json_list))
            return

        # Otherwise, process each dictionary as a separate JSON message.
        for item in json_list:
            yield self.create_json_message(item)

    @property
    def latest_usage(self) -> LLMUsage:
        return self._latest_usage

    @classmethod
    def _derive_usage_from_result(cls, result: CallToolResult) -> LLMUsage:
        """
        Extract usage metadata from MCP tool result's _meta field.

        The MCP protocol's _meta field (aliased as 'meta' in Python) can contain
        usage information such as token counts, costs, and other metadata.

        Args:
            result: The CallToolResult from MCP tool invocation

        Returns:
            LLMUsage instance with values from meta or empty_usage if not found
        """
        # Extract usage from the meta field if present
        if result.meta:
            usage_dict = cls._extract_usage_dict(result.meta)
            if usage_dict is not None:
                return LLMUsage.from_metadata(cast(LLMUsageMetadata, dict(usage_dict)))

        return LLMUsage.empty_usage()

    @classmethod
    def _extract_usage_dict(cls, payload: Mapping[str, Any]) -> Mapping[str, Any] | None:
        """
        Recursively search for usage dictionary in the payload.

        The MCP protocol's _meta field can contain usage data in various formats:
        - Direct usage field: {"usage": {...}}
        - Nested in metadata: {"metadata": {"usage": {...}}}
        - Or nested within other fields

        Args:
            payload: The payload to search for usage data

        Returns:
            The usage dictionary if found, None otherwise
        """
        # Check for direct usage field
        usage_candidate = payload.get("usage")
        if isinstance(usage_candidate, Mapping):
            return usage_candidate

        # Check for metadata nested usage
        metadata_candidate = payload.get("metadata")
        if isinstance(metadata_candidate, Mapping):
            usage_candidate = metadata_candidate.get("usage")
            if isinstance(usage_candidate, Mapping):
                return usage_candidate

        # Check for common token counting fields directly in payload
        # Some MCP servers may include token counts directly
        if "total_tokens" in payload or "prompt_tokens" in payload or "completion_tokens" in payload:
            usage_dict: dict[str, Any] = {}
            for key in (
                "prompt_tokens",
                "completion_tokens",
                "total_tokens",
                "prompt_unit_price",
                "completion_unit_price",
                "total_price",
                "currency",
                "prompt_price_unit",
                "completion_price_unit",
                "prompt_price",
                "completion_price",
                "latency",
                "time_to_first_token",
                "time_to_generate",
            ):
                if key in payload:
                    usage_dict[key] = payload[key]
            if usage_dict:
                return usage_dict

        # Recursively search through nested structures
        for value in payload.values():
            match value:
                case _ if isinstance(value, Mapping):
                    found = cls._extract_usage_dict(value)
                    if found is not None:
                        return found
                case list() if not isinstance(value, (str, bytes, bytearray)):
                    for item in value:
                        if isinstance(item, Mapping):
                            found = cls._extract_usage_dict(item)
                            if found is not None:
                                return found
        return None

    @override
    def fork_tool_runtime(self, runtime: ToolRuntime) -> MCPTool:
        return MCPTool(
            entity=self.entity,
            runtime=runtime,
            tenant_id=self.tenant_id,
            icon=self.icon,
            server_url=self.server_url,
            server_identifier=self.server_identifier,
            headers=self.headers,
            timeout=self.timeout,
            sse_read_timeout=self.sse_read_timeout,
            identity_mode=self.identity_mode,
        )

    @override
    def _transform_tool_parameters_type(self, tool_parameters: dict[str, Any]) -> dict[str, Any]:
        # A multi-type union is declared to Dify as just one of its types, so casting would corrupt values
        # of the other types (e.g. str(["light"]) -> "['light']"). Forward them as-is; the server validates.
        union_names = {
            parameter.name
            for parameter in self.entity.parameters or []
            if parameter.input_schema is not None and schema_accepts_multiple_types(parameter.input_schema)
        }
        result = super()._transform_tool_parameters_type(
            {name: value for name, value in tool_parameters.items() if name not in union_names}
        )
        result.update({name: deepcopy(value) for name, value in tool_parameters.items() if name in union_names})
        return result

    def _handle_none_parameter(self, parameter: dict[str, Any]) -> dict[str, Any]:
        """
        in mcp tool invoke, if the parameter is empty, it will be set to None
        """
        return {
            key: value
            for key, value in parameter.items()
            if value is not None and not (isinstance(value, str) and value.strip() == "")
        }

    @property
    def _forwarding_requested(self) -> bool:
        """True only when the configured identity_mode wants forwarding AND
        the deployment actually has the enterprise side that can mint tokens.
        Non-enterprise installs treat the DB value as a no-op — a stale row
        won't trigger a 5xx against a missing inner-API endpoint."""
        return self.identity_mode != IdentityMode.OFF and dify_config.DEPLOYMENT_EDITION == DeploymentEdition.ENTERPRISE

    def _prepare_remote_mcp_tool(
        self,
        tool_parameters: dict[str, Any],
        user_id: str | None = None,
        app_id: str | None = None,
        *,
        session: Session,
    ) -> _PreparedRemoteMCPToolInvocation:
        # Fail closed: forwarding requires user_id (refuse before any DB I/O).
        if self._forwarding_requested and not user_id:
            raise ToolInvokeError(
                "Forward-user-identity is enabled for this MCP provider but no end-user context was supplied."
            )

        headers = self.headers.copy() if self.headers else {}
        cleaned_parameters = self._handle_none_parameter(tool_parameters)
        session_factory = sessionmaker_for(session)

        from services.tools.mcp_tools_manage_service import MCPToolManageService

        def load_provider_credentials(read_session: Session) -> tuple[MCPProviderEntity, str, dict[str, str]]:
            mcp_service = MCPToolManageService(session=read_session)
            provider_entity = mcp_service.get_provider_entity_by_server_identifier(
                server_identifier=self.server_identifier, tenant_id=self.tenant_id
            )
            loaded_headers = provider_entity.decrypt_headers()
            if not loaded_headers:
                tokens = provider_entity.retrieve_tokens()
                if tokens and tokens.access_token:
                    loaded_headers["Authorization"] = f"{tokens.token_type.capitalize()} {tokens.access_token}"
            return provider_entity, provider_entity.decrypt_server_url(), loaded_headers

        if session_has_checked_out_connection(session):
            # The caller already owns a checked-out connection; reusing it avoids
            # opening a nested session that can exhaust a one-connection pool.
            provider_entity, server_url, headers = load_provider_credentials(session)
        else:
            with session_factory.begin() as read_session:
                provider_entity, server_url, headers = load_provider_credentials(read_session)

        return _PreparedRemoteMCPToolInvocation(
            server_url=server_url,
            headers=headers,
            provider_entity=provider_entity,
            session_factory=session_factory,
            auth_session=session,
            tool_parameters=cleaned_parameters,
            user_id=user_id,
            app_id=app_id,
            forward_identity_active=self._forwarding_requested and user_id is not None,
        )

    def _execute_remote_mcp_tool(self, prepared_invocation: _PreparedRemoteMCPToolInvocation) -> CallToolResult:
        headers = prepared_invocation.headers
        forward_identity_active = prepared_invocation.forward_identity_active
        if forward_identity_active and prepared_invocation.user_id:
            self._inject_forwarded_identity(
                headers,
                user_id=prepared_invocation.user_id,
                app_id=prepared_invocation.app_id,
                audience=prepared_invocation.server_url,
            )

        try:
            with self._mcp_client_factory(
                server_url=prepared_invocation.server_url,
                headers=headers,
                timeout=self.timeout,
                sse_read_timeout=self.sse_read_timeout,
                provider_entity=prepared_invocation.provider_entity,
                forward_identity_active=forward_identity_active,
                session_factory=prepared_invocation.session_factory,
                auth_session=prepared_invocation.auth_session,
            ) as mcp_client:
                return mcp_client.invoke_tool(
                    tool_name=self.entity.identity.name, tool_args=prepared_invocation.tool_parameters
                )
        except MCPConnectionError as e:
            raise ToolInvokeError(f"Failed to connect to MCP server: {e}") from e
        except Exception as e:
            raise ToolInvokeError(f"Failed to invoke tool: {e}") from e

    def invoke_remote_mcp_tool(
        self,
        tool_parameters: MCPToolArguments,
        user_id: str | None = None,
        app_id: str | None = None,
        *,
        session: Session,
    ) -> CallToolResult:
        prepared_invocation = self._prepare_remote_mcp_tool(
            tool_parameters, user_id=user_id, app_id=app_id, session=session
        )
        return self._execute_remote_mcp_tool(prepared_invocation)

    def _inject_forwarded_identity(
        self,
        headers: dict[str, str],
        *,
        user_id: str,
        app_id: str | None,
        audience: str,
    ) -> None:
        """Call the enterprise IssueMCPToken endpoint and stamp the issued
        token into X-Dify-SSO-Token.

        A custom header is used (rather than Authorization) so it composes
        with workspace-scoped provider credentials — the user may have OAuth
        tokens or a custom Authorization header configured on the MCP
        provider, and forwarding must not silently overwrite them.

        Errors are surfaced as ToolInvokeError so the workflow halts with a
        clear message instead of silently dropping identity and hitting the
        MCP server unauthenticated.
        """
        from services.enterprise.base import MCPTokenError
        from services.enterprise.enterprise_service import EnterpriseService

        try:
            token, _expires_at = EnterpriseService.issue_mcp_token(
                user_id=user_id,
                tenant_id=self.tenant_id,
                app_id=app_id,
                audience=audience,
                user_type=self._resolve_user_type(),
            )
        except MCPTokenError as e:
            raise ToolInvokeError(f"Failed to obtain forwarded identity token: {e}") from e
        headers[FORWARDED_IDENTITY_HEADER] = token

    def _resolve_user_type(self) -> str:
        """Return "account" for console-authenticated callers (debugger/explore),
        "end_user" for webapp / service-api / trigger callers — so the enterprise
        side routes to the console store vs the published-webapp store."""
        invoke_from = self.runtime.invoke_from
        if invoke_from is not None and invoke_from.runs_as_account():
            return "account"
        return "end_user"
