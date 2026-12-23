import logging
from collections.abc import Mapping
from typing import Any

from pydantic import TypeAdapter, ValidationError
from sqlalchemy.orm import Session
from yarl import URL

from configs import dify_config
from core.helper.provider_cache import ToolProviderCredentialsCache
from core.mcp.types import Tool as MCPTool
from core.plugin.entities.plugin_daemon import CredentialType, PluginDatasourceProviderEntity
from core.plugin.plugin_service import PluginService
from core.tools.__base.tool import Tool
from core.tools.__base.tool_runtime import ToolRuntime
from core.tools.builtin_tool.provider import BuiltinToolProviderController
from core.tools.custom_tool.provider import ApiToolProviderController
from core.tools.entities.api_entities import ToolApiEntity, ToolProviderApiEntity, ToolProviderCredentialApiEntity
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_bundle import ApiToolBundle
from core.tools.entities.tool_entities import (
    ApiProviderAuthType,
    ToolParameter,
    ToolProviderType,
    emoji_icon_adapter,
)
from core.tools.mcp_tool.tool import schema_accepts_multiple_types
from core.tools.plugin_tool.provider import PluginToolProviderController
from core.tools.utils.encryption import create_provider_encrypter, create_tool_provider_encrypter
from core.tools.workflow_as_tool.provider import WorkflowToolProviderController
from core.tools.workflow_as_tool.tool import WorkflowTool
from extensions.ext_database import db
from models.tools import ApiToolProvider, BuiltinToolProvider, MCPToolProvider, WorkflowToolProvider

logger = logging.getLogger(__name__)

_mcp_tools_adapter: TypeAdapter[list[MCPTool]] = TypeAdapter(list[MCPTool])


class ToolTransformService:
    _MCP_SCHEMA_TYPE_RESOLUTION_MAX_DEPTH = 10

    @classmethod
    def get_tool_provider_icon_url(
        cls, provider_type: str, provider_name: str, icon: str | Mapping[str, str]
    ) -> str | Mapping[str, str]:
        """
        get tool provider icon url
        """
        url_prefix = (
            URL(dify_config.CONSOLE_API_URL or "/") / "console" / "api" / "workspaces" / "current" / "tool-provider"
        )

        match provider_type:
            case ToolProviderType.BUILT_IN:
                return str(url_prefix / "builtin" / provider_name / "icon")
            case ToolProviderType.API | ToolProviderType.WORKFLOW:
                try:
                    if isinstance(icon, str):
                        parsed = emoji_icon_adapter.validate_json(icon)
                        return {"background": parsed["background"], "content": parsed["content"]}
                    return {"background": icon["background"], "content": icon["content"]}
                except (ValueError, KeyError):
                    return {"background": "#252525", "content": "\ud83d\ude01"}
            case ToolProviderType.MCP:
                if isinstance(icon, Mapping):
                    return {"background": icon.get("background", ""), "content": icon.get("content", "")}
                return icon
            case ToolProviderType.PLUGIN | ToolProviderType.APP | ToolProviderType.DATASET_RETRIEVAL:
                return ""
            case _:
                return ""

    @staticmethod
    def repack_provider(
        tenant_id: str, provider: dict[str, Any] | ToolProviderApiEntity | PluginDatasourceProviderEntity
    ):
        """
        repack provider

        :param tenant_id: the tenant id
        :param provider: the provider dict
        """
        match provider:
            case dict() if "icon" in provider:
                provider["icon"] = ToolTransformService.get_tool_provider_icon_url(
                    provider_type=provider["type"], provider_name=provider["name"], icon=provider["icon"]
                )
            case ToolProviderApiEntity():
                if provider.plugin_id:
                    if isinstance(provider.icon, str):
                        provider.icon = PluginService.get_plugin_icon_url(tenant_id=tenant_id, filename=provider.icon)
                    if isinstance(provider.icon_dark, str) and provider.icon_dark:
                        provider.icon_dark = PluginService.get_plugin_icon_url(
                            tenant_id=tenant_id, filename=provider.icon_dark
                        )
                else:
                    provider.icon = ToolTransformService.get_tool_provider_icon_url(
                        provider_type=provider.type.value, provider_name=provider.name, icon=provider.icon
                    )
                    if provider.icon_dark:
                        provider.icon_dark = ToolTransformService.get_tool_provider_icon_url(
                            provider_type=provider.type.value, provider_name=provider.name, icon=provider.icon_dark
                        )
            case PluginDatasourceProviderEntity():
                if provider.plugin_id:
                    if isinstance(provider.declaration.identity.icon, str):
                        provider.declaration.identity.icon = PluginService.get_plugin_icon_url(
                            tenant_id=tenant_id, filename=provider.declaration.identity.icon
                        )

    @classmethod
    def builtin_provider_to_user_provider(
        cls,
        provider_controller: BuiltinToolProviderController | PluginToolProviderController,
        db_provider: BuiltinToolProvider | None,
        decrypt_credentials: bool = True,
    ) -> ToolProviderApiEntity:
        """
        convert provider controller to user provider
        """
        result = ToolProviderApiEntity(
            id=provider_controller.entity.identity.name,
            author=provider_controller.entity.identity.author,
            name=provider_controller.entity.identity.name,
            description=provider_controller.entity.identity.description,
            icon=provider_controller.entity.identity.icon,
            icon_dark=provider_controller.entity.identity.icon_dark or "",
            label=provider_controller.entity.identity.label,
            type=ToolProviderType.BUILT_IN,
            masked_credentials={},
            is_team_authorization=False,
            plugin_id=None,
            tools=[],
            labels=provider_controller.tool_labels,
        )

        if isinstance(provider_controller, PluginToolProviderController):
            result.plugin_id = provider_controller.plugin_id
            result.plugin_unique_identifier = provider_controller.plugin_unique_identifier

        # get credentials schema
        schema = {
            x.to_basic_provider_config().name: x
            for x in provider_controller.get_credentials_schema_by_type(
                CredentialType.of(db_provider.credential_type) if db_provider else CredentialType.API_KEY
            )
        }

        masked_creds = {}
        for name in schema:
            masked_creds[name] = ""
        result.masked_credentials = masked_creds

        # check if the provider need credentials
        if not provider_controller.need_credentials:
            result.is_team_authorization = True
            result.allow_delete = False
        elif db_provider:
            result.is_team_authorization = True

            if decrypt_credentials:
                credentials = db_provider.credentials
                if not db_provider.tenant_id:
                    raise ValueError(f"Required tenant_id is missing for BuiltinToolProvider with id {db_provider.id}")
                # init tool configuration
                encrypter, _ = create_provider_encrypter(
                    tenant_id=db_provider.tenant_id,
                    config=[
                        x.to_basic_provider_config()
                        for x in provider_controller.get_credentials_schema_by_type(
                            CredentialType.of(db_provider.credential_type)
                        )
                    ],
                    cache=ToolProviderCredentialsCache(
                        tenant_id=db_provider.tenant_id,
                        provider=db_provider.provider,
                        credential_id=db_provider.id,
                    ),
                )
                # decrypt the credentials and mask the credentials
                decrypted_credentials = encrypter.decrypt(data=credentials)
                masked_credentials = encrypter.mask_plugin_credentials(data=decrypted_credentials)

                result.masked_credentials = masked_credentials
                result.original_credentials = decrypted_credentials

        return result

    @staticmethod
    def api_provider_to_controller(
        db_provider: ApiToolProvider,
    ) -> ApiToolProviderController:
        """
        convert provider controller to user provider
        """
        # package tool provider controller
        auth_type = ApiProviderAuthType.NONE
        credentials_auth_type = db_provider.credentials.get("auth_type")
        if credentials_auth_type in ("api_key_header", "api_key"):  # backward compatibility
            auth_type = ApiProviderAuthType.API_KEY_HEADER
        elif credentials_auth_type == "api_key_query":
            auth_type = ApiProviderAuthType.API_KEY_QUERY

        controller = ApiToolProviderController.from_db(
            db_provider=db_provider,
            auth_type=auth_type,
            session=db.session(),
        )

        return controller

    @staticmethod
    def workflow_provider_to_controller(db_provider: WorkflowToolProvider) -> WorkflowToolProviderController:
        """
        convert provider controller to provider
        """
        return WorkflowToolProviderController.from_db(db_provider)

    @staticmethod
    def workflow_provider_to_user_provider(
        provider_controller: WorkflowToolProviderController,
        labels: list[str] | None = None,
        workflow_app_id: str | None = None,
    ):
        """
        convert provider controller to user provider
        """
        return ToolProviderApiEntity(
            id=provider_controller.provider_id,
            author=provider_controller.entity.identity.author,
            name=provider_controller.entity.identity.name,
            description=provider_controller.entity.identity.description,
            icon=provider_controller.entity.identity.icon,
            icon_dark=provider_controller.entity.identity.icon_dark or "",
            label=provider_controller.entity.identity.label,
            type=ToolProviderType.WORKFLOW,
            masked_credentials={},
            is_team_authorization=True,
            plugin_id=None,
            plugin_unique_identifier=None,
            tools=[],
            labels=labels or [],
            workflow_app_id=workflow_app_id,
        )

    @staticmethod
    def mcp_provider_to_user_provider(
        db_provider: MCPToolProvider,
        user_name: str | None = None,
        include_sensitive: bool = True,
        *,
        session: Session,
    ) -> ToolProviderApiEntity:
        from core.entities.mcp_provider import MCPConfiguration

        # Use provided user_name to avoid N+1 query, fallback to load_user() if not provided
        if user_name is None:
            user = db_provider.load_user(session)
            user_name = user.name if user else None

        # Convert to entity and use its API response method
        provider_entity = db_provider.to_entity()

        response = provider_entity.to_api_response(user_name=user_name, include_sensitive=include_sensitive)
        try:
            mcp_tools = _mcp_tools_adapter.validate_json(db_provider.tools)
        except (ValidationError, ValueError):
            mcp_tools = []
        # Add additional fields specific to the transform
        response["id"] = db_provider.id
        response["tools"] = ToolTransformService.mcp_tool_to_user_tool(
            db_provider, mcp_tools, user_name=user_name, session=session
        )
        response["server_identifier"] = db_provider.server_identifier

        # Convert configuration dict to MCPConfiguration object
        if "configuration" in response and isinstance(response["configuration"], dict):
            response["configuration"] = MCPConfiguration(
                timeout=float(response["configuration"]["timeout"]),
                sse_read_timeout=float(response["configuration"]["sse_read_timeout"]),
            )

        return ToolProviderApiEntity(**response)

    @staticmethod
    def mcp_tool_to_user_tool(
        mcp_provider: MCPToolProvider,
        tools: list[MCPTool],
        user_name: str | None = None,
        *,
        session: Session,
    ) -> list[ToolApiEntity]:
        # Use provided user_name to avoid N+1 query, fallback to load_user() if not provided
        if user_name is None:
            user = mcp_provider.load_user(session)
            user_name = user.name if user else "Anonymous"

        return [
            ToolApiEntity(
                author=user_name or "Anonymous",
                name=tool.name,
                # Prefer the server-provided human-readable title and fall back
                # to the programmatic name when the server omitted the title
                # or returned ``title: null`` (e.g. Exa's MCP server).
                label=I18nObject(en_US=tool.title or tool.name, zh_Hans=tool.title or tool.name),
                description=I18nObject(en_US=tool.description or "", zh_Hans=tool.description or ""),
                parameters=ToolTransformService.convert_mcp_schema_to_parameter(tool.inputSchema),
                labels=[],
                output_schema=tool.outputSchema or {},
            )
            for tool in tools
        ]

    @classmethod
    def api_provider_to_user_provider(
        cls,
        provider_controller: ApiToolProviderController,
        db_provider: ApiToolProvider,
        decrypt_credentials: bool = True,
        labels: list[str] | None = None,
        *,
        session: Session,
    ) -> ToolProviderApiEntity:
        """
        convert provider controller to user provider
        """
        username = "Anonymous"
        user = db_provider.user(session=session)
        if user is None:
            raise ValueError(f"user is None for api provider {db_provider.id}")
        try:
            if not user:
                raise ValueError("user not found")

            username = user.name
        except Exception:
            logger.exception("failed to get user name for api provider %s", db_provider.id)
        # add provider into providers
        credentials = db_provider.credentials
        result = ToolProviderApiEntity(
            id=db_provider.id,
            author=username,
            name=db_provider.name,
            description=I18nObject(
                en_US=db_provider.description,
                zh_Hans=db_provider.description,
            ),
            icon=db_provider.icon,
            label=I18nObject(
                en_US=db_provider.name,
                zh_Hans=db_provider.name,
            ),
            type=ToolProviderType.API,
            plugin_id=None,
            plugin_unique_identifier=None,
            masked_credentials={},
            is_team_authorization=True,
            tools=[],
            labels=labels or [],
        )

        if decrypt_credentials:
            # init tool configuration
            encrypter, _ = create_tool_provider_encrypter(
                tenant_id=db_provider.tenant_id,
                controller=provider_controller,
            )

            # decrypt the credentials and mask the credentials
            decrypted_credentials = encrypter.decrypt(data=credentials)
            masked_credentials = encrypter.mask_plugin_credentials(data=decrypted_credentials)

            result.masked_credentials = masked_credentials

        return result

    @staticmethod
    def convert_tool_entity_to_api_entity(
        tool: ApiToolBundle | WorkflowTool | Tool,
        tenant_id: str,
        labels: list[str] | None = None,
    ) -> ToolApiEntity:
        """
        convert tool to user tool
        """
        if isinstance(tool, Tool):
            # fork tool runtime
            tool = tool.fork_tool_runtime(
                runtime=ToolRuntime(
                    credentials={},
                    tenant_id=tenant_id,
                )
            )

            # get tool parameters
            base_parameters = tool.entity.parameters or []
            # get tool runtime parameters
            runtime_parameters = tool.get_runtime_parameters()

            # merge parameters using a functional approach to avoid type issues
            merged_parameters: list[ToolParameter] = []

            # create a mapping of runtime parameters for quick lookup
            runtime_param_map = {(rp.name, rp.form): rp for rp in runtime_parameters}

            # process base parameters, replacing with runtime versions if they exist
            for base_param in base_parameters:
                key = (base_param.name, base_param.form)
                if key in runtime_param_map:
                    merged_parameters.append(runtime_param_map[key])
                else:
                    merged_parameters.append(base_param)

            # add any runtime parameters that weren't in base parameters
            for runtime_parameter in runtime_parameters:
                if runtime_parameter.form == ToolParameter.ToolParameterForm.FORM:
                    # check if this parameter is already in merged_parameters
                    already_exists = any(
                        p.name == runtime_parameter.name and p.form == runtime_parameter.form for p in merged_parameters
                    )
                    if not already_exists:
                        merged_parameters.append(runtime_parameter)

            return ToolApiEntity(
                author=tool.entity.identity.author,
                name=tool.entity.identity.name,
                label=tool.entity.identity.label,
                description=tool.entity.description.human if tool.entity.description else I18nObject(en_US=""),
                output_schema=tool.entity.output_schema,
                parameters=merged_parameters,
                labels=labels or [],
            )
        else:
            assert tool.operation_id
            return ToolApiEntity(
                author=tool.author,
                name=tool.operation_id or "",
                label=I18nObject(en_US=tool.operation_id, zh_Hans=tool.operation_id),
                description=I18nObject(en_US=tool.summary or "", zh_Hans=tool.summary or ""),
                output_schema=tool.output_schema,
                parameters=tool.parameters,
                labels=labels or [],
            )

    @staticmethod
    def convert_builtin_provider_to_credential_entity(
        provider: BuiltinToolProvider, credentials: dict[str, Any]
    ) -> ToolProviderCredentialApiEntity:
        return ToolProviderCredentialApiEntity(
            id=provider.id,
            name=provider.name,
            provider=provider.provider,
            credential_type=provider.credential_type,
            is_default=provider.is_default,
            credentials=credentials,
        )

    @staticmethod
    def convert_mcp_schema_to_parameter(schema: dict[str, Any]) -> list["ToolParameter"]:
        """
        Convert MCP JSON schema to tool parameters

        :param schema: JSON schema dictionary
        :return: list of ToolParameter instances
        """

        def resolve_property_type(prop: dict[str, Any], depth: int = 0) -> str:
            """
            Resolve a JSON schema property type while guarding against cyclic or deeply nested unions.
            """
            if depth >= ToolTransformService._MCP_SCHEMA_TYPE_RESOLUTION_MAX_DEPTH:
                return "string"
            prop_type = prop.get("type")
            match prop_type:
                case list():
                    non_null_types = [type_name for type_name in prop_type if type_name != "null"]
                    if non_null_types:
                        return non_null_types[0]
                    if prop_type:
                        return "string"
                case str():
                    if prop_type == "null":
                        return "string"
                    return prop_type

            for union_key in ("anyOf", "oneOf"):
                union_schemas = prop.get(union_key)
                if not isinstance(union_schemas, list):
                    continue

                for union_schema in union_schemas:
                    if not isinstance(union_schema, dict):
                        continue
                    union_type = resolve_property_type(union_schema, depth + 1)
                    if union_type != "null":
                        return union_type

            all_of_schemas = prop.get("allOf")
            if isinstance(all_of_schemas, list):
                for all_of_schema in all_of_schemas:
                    if not isinstance(all_of_schema, dict):
                        continue
                    all_of_type = resolve_property_type(all_of_schema, depth + 1)
                    if all_of_type != "null":
                        return all_of_type
            return "string"

        def resolve_local_ref(
            prop: Any, seen: frozenset[str] = frozenset(), seen_objects: set[int] | None = None, depth: int = 0
        ) -> Any:
            """
            Inline local JSON schema references so a property that is only a reference keeps its own type and fields.

            Only local pointers (``#/$defs/...`` and ``#/definitions/...``) are resolved; remote references are
            left untouched, as are cyclic ones.
            """
            if seen_objects is None:
                seen_objects = set()
            if depth >= ToolTransformService._MCP_SCHEMA_TYPE_RESOLUTION_MAX_DEPTH:
                return prop
            if isinstance(prop, list):
                if id(prop) in seen_objects:
                    return prop
                seen_objects.add(id(prop))
                return [resolve_local_ref(item, seen, seen_objects, depth + 1) for item in prop]
            if not isinstance(prop, dict):
                return prop
            if id(prop) in seen_objects:
                return prop
            seen_objects.add(id(prop))

            ref = prop.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/"):
                if ref in seen:
                    return prop
                target: Any = schema
                for part in ref[2:].split("/"):
                    key = part.replace("~1", "/").replace("~0", "~")
                    if not isinstance(target, dict) or key not in target:
                        return prop
                    target = target[key]
                if not isinstance(target, dict):
                    return prop
                resolved = resolve_local_ref(target, seen | {ref}, seen_objects, depth + 1)
                if not isinstance(resolved, dict):
                    return prop
                # Keep the keywords written next to the reference, such as a description.
                return {**resolved, **{key: value for key, value in prop.items() if key != "$ref"}}

            return {key: resolve_local_ref(value, seen, seen_objects, depth + 1) for key, value in prop.items()}

        def create_parameter(
            name: str, description: str, param_type: str, required: bool, input_schema: dict[str, Any] | None = None
        ) -> ToolParameter:
            """Create a ToolParameter instance with given attributes"""
            input_schema_dict: dict[str, Any] = {"input_schema": input_schema} if input_schema else {}
            return ToolParameter(
                name=name,
                llm_description=description,
                label=I18nObject(en_US=name),
                form=ToolParameter.ToolParameterForm.LLM,
                required=required,
                type=ToolParameter.ToolParameterType(param_type),
                human_description=I18nObject(en_US=description),
                **input_schema_dict,
            )

        def process_properties(
            props: dict[str, dict[str, Any]], required: list[str], prefix: str = ""
        ) -> list[ToolParameter]:
            """Process properties recursively"""
            type_mapping = {"integer": "number", "float": "number"}
            complex_types = ["array", "object"]

            parameters = []
            for name, prop in props.items():
                prop = resolve_local_ref(prop)
                current_description = prop.get("description", "")
                prop_type = resolve_property_type(prop)
                if prop_type in type_mapping:
                    prop_type = type_mapping[prop_type]
                # Keep the raw schema for multi-type unions so the LLM sees every accepted type, not just prop_type.
                input_schema = prop if prop_type in complex_types or schema_accepts_multiple_types(prop) else None
                parameters.append(
                    create_parameter(name, current_description, prop_type, name in required, input_schema)
                )

            return parameters

        if schema.get("type") == "object" and "properties" in schema:
            return process_properties(schema["properties"], schema.get("required", []))
        return []
