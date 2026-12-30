from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Final, Literal, Protocol

from dify_agent.layers.dify_core_tools import DifyCoreToolConfig, DifyCoreToolProviderType, DifyCoreToolsLayerConfig
from dify_agent.layers.dify_plugin import (
    DifyPluginCredentialValue,
    DifyPluginToolConfig,
    DifyPluginToolCredentialType,
    DifyPluginToolParameter,
    DifyPluginToolParameterForm,
    DifyPluginToolParameterType,
    DifyPluginToolsLayerConfig,
)
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from adapters.agent_call_temporary_plan import InheritedToolGrant
from core.agent.entities import AgentToolEntity
from core.app.entities.app_invoke_entities import InvokeFrom
from core.db.session_factory import session_factory
from core.plugin.impl.exc import PluginDaemonError
from core.plugin.provider_identity import normalize_plugin_daemon_provider_identity
from core.tools.__base.tool import Tool
from core.tools.entities.common_entities import I18nObjectDict
from core.tools.entities.tool_entities import EmojiIconDict, ToolProviderType, emoji_icon_adapter
from core.tools.errors import (
    BuiltinToolNotFoundError,
    ToolNotFoundError,
    ToolProviderCredentialValidationError,
    ToolProviderNotFoundError,
)
from core.tools.plugin_tool.tool import PluginTool
from core.tools.tool_manager import ToolManager
from core.tools.workflow_as_tool.provider import WorkflowToolProviderController
from models.agent_config_entities import AgentKnowledgeSpaceConfig, AgentSoulDifyToolConfig, AgentSoulToolsConfig
from models.provider_ids import ToolProviderID
from models.tools import WorkflowToolProvider
from services.agent.tool_parameters import (
    REMEDIATION,
    AgentToolParameterError,
    ToolProblem,
    is_missing_setting,
    visible_parameters,
)
from services.tools.mcp_tools_manage_service import MCPToolManageService

_CORE_TOOL_PROVIDER_TYPES: Final[dict[ToolProviderType, DifyCoreToolProviderType]] = {
    ToolProviderType.BUILT_IN: "builtin",
    ToolProviderType.API: "api",
    ToolProviderType.WORKFLOW: "workflow",
    ToolProviderType.MCP: "mcp",
}


class WorkflowAgentDifyToolsBuildError(ValueError):
    """Raised when Agent Soul tools cannot be prepared for Agent backend."""

    def __init__(self, error_code: str, message: str) -> None:
        self.error_code = error_code
        super().__init__(message)


class AgentToolRuntimeProvider(Protocol):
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
    ) -> Tool: ...


class ProviderToolsLister(Protocol):
    def __call__(
        self,
        *,
        tenant_id: str,
        provider_type: ToolProviderType,
        provider_id: str,
    ) -> list[str]: ...


class MCPProviderIDResolver(Protocol):
    def __call__(self, *, tenant_id: str, provider_id: str) -> str: ...


@dataclass(frozen=True, slots=True)
class WorkflowAgentToolLayers:
    """Prepared transports and detached, credential-free display labels and icons.

    Labels and icons are keyed by the exact exposed native tool name, including
    generated aliases. Empty mappings support native-only and older internal
    constructors; a tool without a derivable icon has no icon entry.
    """

    plugin_tools: DifyPluginToolsLayerConfig | None = None
    core_tools: DifyCoreToolsLayerConfig | None = None
    # API-owned display snapshots; never sent in credential-bearing runtime configs.
    tool_labels: Mapping[str, I18nObjectDict] = field(default_factory=dict)
    inherited_tool_grants: tuple[InheritedToolGrant, ...] = ()
    tool_icons: Mapping[str, str | EmojiIconDict] = field(default_factory=dict)

    def exposed_tool_names(self) -> list[str]:
        names: list[str] = []
        if self.plugin_tools is not None:
            names.extend(tool.name or tool.tool_name for tool in self.plugin_tools.tools)
        if self.core_tools is not None:
            names.extend(tool.name or tool.tool_name for tool in self.core_tools.tools)
        return names


class WorkflowAgentDifyToolLayersBuilder(Protocol):
    def build_layers(
        self,
        *,
        tenant_id: str,
        app_id: str,
        user_id: str | None,
        tools: AgentSoulToolsConfig,
        invoke_from: InvokeFrom,
        knowledge_fs_spaces: tuple[AgentKnowledgeSpaceConfig, ...] = (),
    ) -> WorkflowAgentToolLayers: ...


def _list_provider_tool_names(
    *,
    session_maker: sessionmaker[Session],
    tenant_id: str,
    provider_type: ToolProviderType,
    provider_id: str,
) -> list[str]:
    """Tool names a provider currently declares for provider-level Agent entries.

    Preconditions: ``session_maker`` is bound to the application database. The API
    branch uses it to read the ``ApiToolProvider`` row, and the workflow branch to read
    the ``WorkflowToolProvider`` row, each in a short-lived read-only session.

    Postconditions: returns the declared tool names and writes nothing. Raises
    ``ToolProviderNotFoundError`` when the provider type is unsupported or the
    workflow provider row does not exist for ``tenant_id``.
    """
    match provider_type:
        case ToolProviderType.PLUGIN:
            plugin_provider = ToolManager.get_plugin_provider(provider_id, tenant_id)
            return [tool.entity.identity.name for tool in plugin_provider.get_tools() or []]
        case ToolProviderType.BUILT_IN:
            builtin_provider = ToolManager.get_builtin_provider(provider_id, tenant_id)
            return [tool.entity.identity.name for tool in builtin_provider.get_tools() or []]
        case ToolProviderType.API:
            with session_maker() as session:
                api_provider, _ = ToolManager.get_api_provider_controller(tenant_id, provider_id, session=session)
            return [tool.entity.identity.name for tool in api_provider.get_tools(tenant_id) or []]
        case ToolProviderType.WORKFLOW:
            with session_maker() as session:
                db_provider = session.scalar(
                    select(WorkflowToolProvider)
                    .where(
                        WorkflowToolProvider.id == provider_id,
                        WorkflowToolProvider.tenant_id == tenant_id,
                    )
                    .limit(1)
                )
            # The controller reads only loaded column attributes and opens its own
            # sessions, so the detached row is safe to hand over.
            if db_provider is None:
                raise ToolProviderNotFoundError(f"workflow provider {provider_id} not found")
            workflow_provider = WorkflowToolProviderController.from_db(db_provider)
            return [tool.entity.identity.name for tool in workflow_provider.get_tools(tenant_id) or []]
        case ToolProviderType.MCP:
            mcp_provider = ToolManager.get_mcp_provider_controller(tenant_id, provider_id)
            return [tool.entity.identity.name for tool in mcp_provider.get_tools() or []]
        case _:
            raise ToolProviderNotFoundError(f"provider type {provider_type.value} not found")


def _resolve_mcp_provider_id(*, session_maker: sessionmaker[Session], tenant_id: str, provider_id: str) -> str:
    """Normalize a persisted MCP provider reference to the runtime-facing server identifier.

    Preconditions: ``session_maker`` is bound to the application database;
    ``provider_id`` is either the provider row id or its server identifier.

    Postconditions: returns the server identifier of the tenant's matching provider.
    The lookup runs in a short-lived read-only session that is closed on return, and
    nothing is written. Raises ``ToolProviderNotFoundError`` when no provider matches.
    """
    with session_maker() as session:
        service = MCPToolManageService(session=session)
        try:
            return service.get_provider_entity_by_persisted_reference(
                id_or_server_identifier=provider_id, tenant_id=tenant_id
            ).server_identifier
        except ValueError as exc:
            raise ToolProviderNotFoundError(f"mcp provider {provider_id} not found") from exc


class WorkflowAgentDifyToolsBuilder:
    """Prepare Agent Soul Dify tools for Agent backend run-layer configs.

    Plugin tools keep their existing direct daemon path. Core-routed tools
    (`builtin`/`api`/`workflow`/`mcp`) are emitted as `dify.core.tools`.
    """

    def __init__(
        self,
        *,
        tool_runtime_provider: AgentToolRuntimeProvider | None = None,
        provider_tools_lister: ProviderToolsLister | None = None,
        mcp_provider_id_resolver: MCPProviderIDResolver | None = None,
        session_maker: sessionmaker[Session] | None = None,
    ) -> None:
        """Wire the tool runtime and the provider lookups.

        ``session_maker`` opens the read-only sessions of the default provider-tools
        lister and MCP provider-id resolver. ``None`` means the process-wide session
        factory, which must already be configured; the builder is only constructed
        while serving a request. Custom ``provider_tools_lister`` and
        ``mcp_provider_id_resolver`` callables are used as given.
        """
        maker = session_maker or session_factory.get_session_maker()
        self._tool_runtime_provider = tool_runtime_provider or ToolManager
        self._provider_tools_lister = provider_tools_lister or partial(_list_provider_tool_names, session_maker=maker)
        self._mcp_provider_id_resolver = mcp_provider_id_resolver or partial(
            _resolve_mcp_provider_id, session_maker=maker
        )

    def build_layers(
        self,
        *,
        tenant_id: str,
        app_id: str,
        user_id: str | None,
        tools: AgentSoulToolsConfig,
        invoke_from: InvokeFrom,
        knowledge_fs_spaces: tuple[AgentKnowledgeSpaceConfig, ...] = (),
    ) -> WorkflowAgentToolLayers:
        """Resolve user-selected Dify tools into direct/core Agent backend DTOs.

        `invoke_from` is the real runtime caller category (DEBUGGER for a
        Composer test run, SERVICE_API / WEB_APP for a published run). It must
        be threaded through to `ToolManager` so credential quotas, rate limits,
        and audit tags match the actual call site.

        Requires validated Agent Soul tools. Preserves each concrete
        operation's call limit on either transport, including generated
        Knowledge Base variants, so exposing another name cannot add quota.
        Declaration or credential failures abort request preparation.
        Display labels and icons are detached from the resolved runtime and stay
        outside the backend layer configs, so consumers can freeze them in
        process logs. Icons come from the already resolved runtime, never from
        an extra provider lookup.
        """
        enabled_tools = [tool for tool in tools.dify_tools if tool.enabled]
        if not enabled_tools:
            return WorkflowAgentToolLayers()

        prepared_plugin: list[DifyPluginToolConfig] = []
        prepared_core: list[DifyCoreToolConfig] = []
        tool_labels: dict[str, I18nObjectDict] = {}
        tool_icons: dict[str, str | EmojiIconDict] = {}
        seen_names: set[str] = set()
        inherited_tool_grants: list[InheritedToolGrant] = []

        for tool_config in self._expand_provider_entries(tenant_id=tenant_id, enabled_tools=enabled_tools):
            normalized_tool_config = self._normalized_tool_config(tenant_id=tenant_id, tool_config=tool_config)
            destination = self._tool_layer_destination(normalized_tool_config)
            choices = self._knowledge_fs_research_choices(normalized_tool_config, knowledge_fs_spaces)
            for index, knowledge_space in enumerate(choices):
                exposed_name = self._exposed_tool_name(normalized_tool_config)
                if knowledge_space is not None and len(choices) > 1:
                    exposed_name = f"{exposed_name}_{index + 1}"
                if exposed_name in seen_names:
                    raise WorkflowAgentDifyToolsBuildError(
                        "agent_tool_name_duplicated",
                        f"Duplicate Dify Tool name {exposed_name!r}.",
                    )
                seen_names.add(exposed_name)

                agent_tool = self._to_agent_tool_entity(
                    normalized_tool_config,
                    knowledge_fs_space_id=knowledge_space.control_space_id if knowledge_space else None,
                )
                tool_runtime = self._fetch_tool_runtime(
                    tenant_id=tenant_id,
                    app_id=app_id,
                    user_id=user_id,
                    agent_tool=agent_tool,
                    invoke_from=invoke_from,
                    tool_config=normalized_tool_config,
                )
                tool_labels[exposed_name] = tool_runtime.entity.identity.label.to_dict()
                runtime = tool_runtime.runtime
                inherited_tool_grants.append(
                    InheritedToolGrant(
                        name=exposed_name,
                        config=normalized_tool_config,
                        credential_id=runtime.credential_id if runtime is not None else None,
                        connection_id=runtime.connection_id if runtime is not None else None,
                        plugin_installation=(
                            tool_runtime.plugin_unique_identifier if isinstance(tool_runtime, PluginTool) else None
                        ),
                    )
                )
                icon = self._tool_icon(
                    tenant_id=tenant_id, tool_config=normalized_tool_config, tool_runtime=tool_runtime
                )
                if icon is not None:
                    tool_icons[exposed_name] = icon

                if destination == "plugin":
                    prepared_plugin.append(
                        self._to_plugin_backend_tool_config(normalized_tool_config, tool_runtime, exposed_name)
                    )
                else:
                    description = self._description(normalized_tool_config, tool_runtime)
                    if knowledge_space is not None and len(choices) > 1:
                        description = (
                            f"{description or 'Create a research task.'} "
                            f"Agent Knowledge Base: {knowledge_space.name} (alias: {knowledge_space.id})."
                        )
                        if knowledge_space.description:
                            description += f" {knowledge_space.description}"
                    prepared_core.append(
                        self._to_core_backend_tool_config(
                            normalized_tool_config, tool_runtime, exposed_name, description=description
                        )
                    )

        return WorkflowAgentToolLayers(
            plugin_tools=DifyPluginToolsLayerConfig(tools=prepared_plugin) if prepared_plugin else None,
            core_tools=DifyCoreToolsLayerConfig(tools=prepared_core) if prepared_core else None,
            tool_labels=tool_labels,
            inherited_tool_grants=tuple(inherited_tool_grants),
            tool_icons=tool_icons,
        )

    def _expand_provider_entries(
        self,
        *,
        tenant_id: str,
        enabled_tools: list[AgentSoulDifyToolConfig],
    ) -> list[AgentSoulDifyToolConfig]:
        """Expand provider-level entries (`tool_name` omitted = all tools)."""
        explicit_by_provider: dict[tuple[ToolProviderType, str], set[str]] = {}
        for tool_config in enabled_tools:
            if tool_config.tool_name is not None:
                explicit_by_provider.setdefault(self._provider_key(tool_config), set()).add(tool_config.tool_name)

        expanded: list[AgentSoulDifyToolConfig] = []
        for tool_config in enabled_tools:
            if tool_config.tool_name is not None:
                expanded.append(tool_config)
                continue
            provider_type = tool_config.provider_type
            provider_id = self._provider_id(tool_config)
            try:
                tool_names = self._provider_declared_tool_names(
                    tenant_id=tenant_id,
                    provider_type=provider_type,
                    provider_id=provider_id,
                )
            except ToolProviderNotFoundError as exc:
                raise WorkflowAgentDifyToolsBuildError(
                    "agent_tool_declaration_not_found",
                    f"Dify Tool provider {provider_id!r} declaration not found.",
                ) from exc
            except (PluginDaemonError, ConnectionError, TimeoutError) as exc:
                raise WorkflowAgentDifyToolsBuildError(
                    ToolProblem.UNAVAILABLE, REMEDIATION[ToolProblem.UNAVAILABLE]
                ) from exc
            if not tool_names:
                raise WorkflowAgentDifyToolsBuildError(
                    "agent_tool_declaration_not_found",
                    f"Dify Tool provider {provider_id!r} declares no tools.",
                )
            already_explicit = explicit_by_provider.get(self._provider_key(tool_config), set())
            for tool_name in tool_names:
                if tool_name in already_explicit:
                    continue
                expanded.append(tool_config.model_copy(update={"tool_name": tool_name, "runtime_parameters": {}}))
        return expanded

    def _provider_declared_tool_names(
        self,
        *,
        tenant_id: str,
        provider_type: ToolProviderType,
        provider_id: str,
    ) -> list[str]:
        return self._provider_tools_lister(
            tenant_id=tenant_id,
            provider_type=provider_type,
            provider_id=provider_id,
        )

    def _normalized_tool_config(
        self,
        *,
        tenant_id: str,
        tool_config: AgentSoulDifyToolConfig,
    ) -> AgentSoulDifyToolConfig:
        if tool_config.provider_type is not ToolProviderType.MCP:
            return tool_config
        try:
            provider_id = self._mcp_provider_id_resolver(
                tenant_id=tenant_id, provider_id=self._provider_id(tool_config)
            )
        except ToolProviderNotFoundError as exc:
            raise WorkflowAgentDifyToolsBuildError(ToolProblem.PROVIDER, REMEDIATION[ToolProblem.PROVIDER]) from exc
        return tool_config.model_copy(update={"provider_id": provider_id, "plugin_id": None, "provider": None})

    def _fetch_tool_runtime(
        self,
        *,
        tenant_id: str,
        app_id: str,
        user_id: str | None,
        agent_tool: AgentToolEntity,
        invoke_from: InvokeFrom,
        tool_config: AgentSoulDifyToolConfig,
    ) -> Tool:
        """Resolve the API-side `Tool` runtime and map fetch errors to stable codes."""
        try:
            return self._tool_runtime_provider.get_agent_tool_runtime(
                tenant_id=tenant_id,
                app_id=app_id,
                agent_tool=agent_tool,
                user_id=user_id,
                invoke_from=invoke_from,
                variable_pool=None,
                allow_file_parameters=True,
                use_default_for_missing_form_parameters=True,
            )
        except AgentToolParameterError as exc:
            raise WorkflowAgentDifyToolsBuildError(
                exc.issue.code, f"Dify Tool {tool_config.tool_name!r}: {exc}"
            ) from exc
        except (BuiltinToolNotFoundError, ToolNotFoundError) as exc:
            raise WorkflowAgentDifyToolsBuildError(
                ToolProblem.ACTION, f"Dify Tool {tool_config.tool_name!r}: {REMEDIATION[ToolProblem.ACTION]}"
            ) from exc
        except ToolProviderNotFoundError as exc:
            raise WorkflowAgentDifyToolsBuildError(ToolProblem.PROVIDER, REMEDIATION[ToolProblem.PROVIDER]) from exc
        except (PluginDaemonError, ConnectionError, TimeoutError) as exc:
            raise WorkflowAgentDifyToolsBuildError(
                ToolProblem.UNAVAILABLE, REMEDIATION[ToolProblem.UNAVAILABLE]
            ) from exc
        except ToolProviderCredentialValidationError as exc:
            raise WorkflowAgentDifyToolsBuildError(
                "agent_tool_credential_invalid",
                f"Dify Tool {tool_config.tool_name!r} credential validation failed. Reauthorize the provider.",
            ) from exc
        except ValueError as exc:
            raise WorkflowAgentDifyToolsBuildError(
                "agent_tool_config_invalid",
                f"Dify Tool {tool_config.tool_name!r} runtime construction failed. Check the tool settings.",
            ) from exc

    @staticmethod
    def _knowledge_fs_research_choices(
        tool_config: AgentSoulDifyToolConfig,
        knowledge_fs_spaces: tuple[AgentKnowledgeSpaceConfig, ...],
    ) -> tuple[AgentKnowledgeSpaceConfig | None, ...]:
        if tool_config.is_research_tool(tool_config.tool_name):
            spaces = tuple(space for space in knowledge_fs_spaces if not space.is_missing)
            if not spaces:
                raise WorkflowAgentDifyToolsBuildError(ToolProblem.KNOWLEDGE, REMEDIATION[ToolProblem.KNOWLEDGE])
            return spaces
        return (None,)

    @staticmethod
    def _to_agent_tool_entity(
        tool_config: AgentSoulDifyToolConfig, *, knowledge_fs_space_id: str | None
    ) -> AgentToolEntity:
        assert tool_config.tool_name is not None
        tool_parameters: dict[str, Any] = dict(tool_config.runtime_parameters)
        if tool_config.is_research_tool(tool_config.tool_name):
            if knowledge_fs_space_id is None:
                raise WorkflowAgentDifyToolsBuildError(ToolProblem.KNOWLEDGE, REMEDIATION[ToolProblem.KNOWLEDGE])
            # The selected Agent Knowledge Base supplies the hidden form
            # parameter. The model still sees only query and mode.
            tool_parameters["resource"] = {
                "kind": "knowledge_fs",
                "control_space_id": knowledge_fs_space_id,
            }
        return AgentToolEntity(
            provider_type=tool_config.provider_type,
            provider_id=WorkflowAgentDifyToolsBuilder._provider_id(tool_config),
            tool_name=tool_config.tool_name,
            tool_parameters=tool_parameters,
            credential_id=tool_config.credential_ref.id if tool_config.credential_ref else None,
        )

    @classmethod
    def _tool_icon(
        cls, *, tenant_id: str, tool_config: AgentSoulDifyToolConfig, tool_runtime: Tool
    ) -> str | EmojiIconDict | None:
        """Return the provider icon in the Tool node's URL-or-emoji shape, or ``None`` when unknown.

        Plugin and built-in icons become console URLs. API, workflow and MCP
        runtimes carry the provider's stored icon, kept only when it is an
        emoji; uploaded-file icons would need short-lived signed URLs.
        """
        if isinstance(tool_runtime, PluginTool):
            return (
                ToolManager.generate_plugin_tool_icon_url(tenant_id, tool_runtime.icon) if tool_runtime.icon else None
            )
        if tool_config.provider_type is ToolProviderType.BUILT_IN:
            return ToolManager.generate_builtin_tool_icon_url(cls._provider_id(tool_config))
        try:
            return emoji_icon_adapter.validate_json(tool_runtime.entity.identity.icon or "")
        except ValidationError:
            return None

    @staticmethod
    def _provider_id(tool_config: AgentSoulDifyToolConfig) -> str:
        return tool_config.resolved_provider_id()

    @staticmethod
    def _provider_key(tool_config: AgentSoulDifyToolConfig) -> tuple[ToolProviderType, str]:
        return (tool_config.provider_type, WorkflowAgentDifyToolsBuilder._provider_id(tool_config))

    @staticmethod
    def _tool_layer_destination(tool_config: AgentSoulDifyToolConfig) -> Literal["plugin", "core"]:
        provider_type = tool_config.provider_type
        if provider_type is ToolProviderType.PLUGIN or (
            provider_type is ToolProviderType.BUILT_IN and _is_plugin_provider_id(tool_config.provider_id)
        ):
            return "plugin"
        if provider_type in _CORE_TOOL_PROVIDER_TYPES:
            return "core"
        if provider_type is ToolProviderType.DATASET_RETRIEVAL:
            raise WorkflowAgentDifyToolsBuildError(
                "agent_tool_provider_not_supported",
                "dataset-retrieval remains on the knowledge path and is not supported in Agent tool layers.",
            )
        raise WorkflowAgentDifyToolsBuildError(
            "agent_tool_provider_not_supported",
            f"Dify Tool provider type {provider_type.value!r} is not supported in Agent tool layers.",
        )

    @staticmethod
    def _exposed_tool_name(tool_config: AgentSoulDifyToolConfig) -> str:
        assert tool_config.tool_name is not None
        return tool_config.tool_name

    def _to_plugin_backend_tool_config(
        self,
        tool_config: AgentSoulDifyToolConfig,
        tool_runtime: Tool,
        exposed_name: str,
    ) -> DifyPluginToolConfig:
        runtime = tool_runtime.runtime
        if runtime is None:
            raise WorkflowAgentDifyToolsBuildError(
                "agent_tool_config_invalid",
                f"Dify Tool {tool_config.tool_name!r} has no runtime.",
            )

        provider_id = ToolProviderID(self._provider_id(tool_config))
        plugin_id, provider = normalize_plugin_daemon_provider_identity(provider_id, tool_config.plugin_id)
        if not isinstance(tool_runtime, PluginTool) or not tool_runtime.plugin_unique_identifier:
            raise WorkflowAgentDifyToolsBuildError(
                "agent_tool_config_invalid",
                f"Dify Tool {tool_config.tool_name!r} has no plugin installation identity.",
            )
        parameters = self._prepared_parameters(tool_runtime)
        runtime_parameters = self._runtime_parameters(tool_runtime, parameters)
        description = self._description(tool_config, tool_runtime)

        return DifyPluginToolConfig(
            plugin_id=plugin_id,
            plugin_unique_identifier=tool_runtime.plugin_unique_identifier,
            provider=provider,
            tool_name=exposed_name,
            credential_type=self._credential_type(tool_config, runtime.credentials),
            name=exposed_name,
            description=description,
            credentials=self._normalize_credentials(runtime.credentials, tool_name=exposed_name),
            runtime_parameters=runtime_parameters,
            parameters=parameters,
            parameters_json_schema=self._plugin_parameters_json_schema(tool_runtime, parameters),
            max_calls_per_run=tool_config.max_calls_per_run,
        )

    def _to_core_backend_tool_config(
        self,
        tool_config: AgentSoulDifyToolConfig,
        tool_runtime: Tool,
        exposed_name: str,
        description: str | None = None,
    ) -> DifyCoreToolConfig:
        parameters = self._prepared_parameters(tool_runtime)
        return DifyCoreToolConfig(
            provider_type=_CORE_TOOL_PROVIDER_TYPES[tool_config.provider_type],
            provider_id=self._provider_id(tool_config),
            tool_name=tool_config.tool_name or exposed_name,
            credential_id=tool_config.credential_ref.id if tool_config.credential_ref else None,
            name=exposed_name,
            description=description or self._description(tool_config, tool_runtime),
            runtime_parameters=self._runtime_parameters(tool_runtime, parameters),
            parameters=parameters,
            parameters_json_schema=self._core_parameters_json_schema(tool_config, tool_runtime, parameters),
            max_calls_per_run=tool_config.max_calls_per_run,
        )

    @staticmethod
    def _core_parameters_json_schema(
        tool_config: AgentSoulDifyToolConfig,
        tool_runtime: Tool,
        parameters: list[DifyPluginToolParameter],
    ) -> dict[str, Any]:
        """Return the model-visible parameter schema for a core-routed tool.

        Core tools normally receive their files from the platform, so
        ``get_llm_parameters_json_schema()`` hides FILE / FILES / SYSTEM_FILES.
        A workflow tool's file input is a Start-node variable that only the model can
        fill, so for workflow tools we reuse the plugin transport's file-aware builder.
        Other provider types keep the previous behaviour.
        """
        if tool_config.provider_type is ToolProviderType.WORKFLOW:
            return WorkflowAgentDifyToolsBuilder._plugin_parameters_json_schema(tool_runtime, parameters)
        return tool_runtime.get_llm_parameters_json_schema()

    @staticmethod
    def _credential_type(
        tool_config: AgentSoulDifyToolConfig,
        credentials: Mapping[str, Any],
    ) -> DifyPluginToolCredentialType:
        if not credentials and tool_config.credential_type == "unauthorized":
            return "unauthorized"
        return tool_config.credential_type

    @staticmethod
    def _prepared_parameters(tool_runtime: Tool) -> list[DifyPluginToolParameter]:
        return [
            DifyPluginToolParameter.model_validate(parameter.model_dump(mode="json"))
            for parameter in visible_parameters(
                tool_runtime.get_merged_runtime_parameters(),
                tool_runtime.runtime.runtime_parameters if tool_runtime.runtime else {},
            )
        ]

    @staticmethod
    def _description(tool_config: AgentSoulDifyToolConfig, tool_runtime: Tool) -> str | None:
        description = tool_config.description
        if description is None and tool_runtime.entity.description is not None:
            description = tool_runtime.entity.description.llm
        return description

    @staticmethod
    def _plugin_parameters_json_schema(
        tool_runtime: Tool,
        parameters: list[DifyPluginToolParameter],
    ) -> dict[str, Any]:
        schema = tool_runtime.get_llm_parameters_json_schema()
        properties = schema.setdefault("properties", {})
        required = schema.setdefault("required", [])
        if not isinstance(properties, dict) or not isinstance(required, list):
            raise WorkflowAgentDifyToolsBuildError(
                "agent_tool_declaration_invalid",
                f"Dify Plugin Tool {tool_runtime.entity.identity.name!r} has invalid parameter schema.",
            )

        for parameter in parameters:
            if parameter.form is not DifyPluginToolParameterForm.LLM:
                continue
            if parameter.type is DifyPluginToolParameterType.FILE:
                properties[parameter.name] = _plugin_file_input_schema(parameter.llm_description or "")
            elif parameter.type in {
                DifyPluginToolParameterType.FILES,
                DifyPluginToolParameterType.SYSTEM_FILES,
            }:
                properties[parameter.name] = {
                    "type": "array",
                    "items": _plugin_file_input_schema(parameter.llm_description or ""),
                    "description": parameter.llm_description or "",
                }
            else:
                continue

            if parameter.required and parameter.name not in required:
                required.append(parameter.name)
        return schema

    @staticmethod
    def _runtime_parameters(
        tool_runtime: Tool,
        parameters: list[DifyPluginToolParameter],
    ) -> dict[str, Any]:
        runtime = tool_runtime.runtime
        runtime_parameters = dict(runtime.runtime_parameters if runtime is not None else {})
        missing = [
            parameter.name
            for parameter in parameters
            if parameter.form is not DifyPluginToolParameterForm.LLM
            and parameter.required
            and is_missing_setting(runtime_parameters.get(parameter.name, parameter.default))
        ]
        if missing:
            names = ", ".join(sorted(missing))
            raise WorkflowAgentDifyToolsBuildError(
                "agent_tool_runtime_parameter_missing",
                f"Dify Tool {tool_runtime.entity.identity.name!r} is missing runtime parameters: {names}.",
            )
        return runtime_parameters

    @staticmethod
    def _normalize_credentials(
        credentials: Mapping[str, Any],
        *,
        tool_name: str,
    ) -> dict[str, DifyPluginCredentialValue]:
        normalized: dict[str, DifyPluginCredentialValue] = {}
        for key, value in credentials.items():
            if isinstance(value, str | int | float | bool) or value is None:
                normalized[key] = value
                continue
            raise WorkflowAgentDifyToolsBuildError(
                "agent_tool_credential_shape_invalid",
                (
                    f"Dify Plugin Tool {tool_name!r} credential {key!r} has a non-scalar value "
                    f"({type(value).__name__}); only str/int/float/bool/None are forwarded to the daemon."
                ),
            )
        return normalized


def _is_plugin_provider_id(provider_id: str | None) -> bool:
    if not provider_id:
        return False
    parts = provider_id.split("/")
    return len(parts) == 3 and all(parts)


def _plugin_file_input_schema(description: str) -> dict[str, Any]:
    return {
        "description": description,
        "anyOf": [
            {
                "type": "string",
                "minLength": 1,
                "description": "HTTP(S) URL or sandbox-local file path.",
            },
            {
                "type": "object",
                "additionalProperties": False,
                "required": ["transfer_method", "url"],
                "properties": {
                    "transfer_method": {"type": "string", "enum": ["remote_url"]},
                    "url": {"type": "string", "minLength": 1},
                },
            },
            {
                "type": "object",
                "additionalProperties": False,
                "required": ["transfer_method", "reference"],
                "properties": {
                    "transfer_method": {
                        "type": "string",
                        "enum": ["local_file", "tool_file", "datasource_file"],
                    },
                    "reference": {"type": "string", "minLength": 1},
                },
            },
        ],
    }
