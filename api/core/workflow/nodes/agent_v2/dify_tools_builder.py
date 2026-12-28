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
from core.tools.entities.tool_entities import EmojiIconDict, ToolParameter, ToolProviderType, emoji_icon_adapter
from core.tools.errors import (
    BuiltinToolNotFoundError,
    ToolNotFoundError,
    ToolProviderCredentialValidationError,
    ToolProviderNotFoundError,
)
from core.tools.plugin_tool.tool import PluginTool
from core.tools.tool_manager import ToolManager
from core.tools.workflow_as_tool.provider import WorkflowToolProviderController
from graphon.variables.template_resolution import VARIABLE_PATTERN
from libs.workflow_template_values import TemplateVariablePool, resolve_template_value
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
        variable_pool: TemplateVariablePool | None = None,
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
        variable_pool: TemplateVariablePool | None = None,
    ) -> WorkflowAgentToolLayers:
        """Resolve user-selected Dify tools into direct/core Agent backend DTOs.

        `invoke_from` is the real runtime caller category (DEBUGGER for a
        Composer test run, SERVICE_API / WEB_APP for a published run). It must
        be threaded through to `ToolManager` so credential quotas, rate limits,
        and audit tags match the actual call site.

        When `variable_pool` is provided, workflow variable template strings in
        each tool's `runtime_parameters` are resolved per run before tool
        runtime preparation. `None` means no workflow execution variable pool
        is available (for example, standalone Agent App or delegated runs), so
        template strings are left untouched. Any parameter bound to a workflow
        variable template is prepared as a hidden `form` parameter and removed
        from the model-visible JSON schema, preserving static non-variable
        parameter behavior and the original tool declaration.

        Requires validated Agent Soul tools. Preserves each concrete
        operation's call limit on either transport, including generated
        Knowledge Base variants, so exposing another name cannot add quota.
        Declaration, missing variable, or credential failures abort request
        preparation. Display labels and icons are detached from the resolved
        runtime and stay outside the backend layer configs, so consumers can
        freeze them in process logs. Icons come from the already resolved
        runtime, never from an extra provider lookup.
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
            bound_parameter_names = frozenset(
                name
                for name, value in normalized_tool_config.runtime_parameters.items()
                if isinstance(value, str) and VARIABLE_PATTERN.search(value) is not None
            )
            resolved_tool_config = self._resolve_tool_runtime_parameters(
                normalized_tool_config,
                variable_pool=variable_pool,
            )
            destination = self._tool_layer_destination(resolved_tool_config)
            choices = self._knowledge_fs_research_choices(resolved_tool_config, knowledge_fs_spaces)
            for index, knowledge_space in enumerate(choices):
                exposed_name = self._exposed_tool_name(resolved_tool_config)
                if knowledge_space is not None and len(choices) > 1:
                    exposed_name = f"{exposed_name}_{index + 1}"
                if exposed_name in seen_names:
                    raise WorkflowAgentDifyToolsBuildError(
                        "agent_tool_name_duplicated",
                        f"Duplicate Dify Tool name {exposed_name!r}.",
                    )
                seen_names.add(exposed_name)

                agent_tool = self._to_agent_tool_entity(
                    resolved_tool_config,
                    knowledge_fs_space_id=knowledge_space.control_space_id if knowledge_space else None,
                )
                tool_runtime = self._fetch_tool_runtime(
                    tenant_id=tenant_id,
                    app_id=app_id,
                    user_id=user_id,
                    agent_tool=agent_tool,
                    invoke_from=invoke_from,
                    tool_config=resolved_tool_config,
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
                icon = self._tool_icon(tenant_id=tenant_id, tool_config=resolved_tool_config, tool_runtime=tool_runtime)
                if icon is not None:
                    tool_icons[exposed_name] = icon

                if destination == "plugin":
                    prepared_plugin.append(
                        self._to_plugin_backend_tool_config(
                            resolved_tool_config,
                            tool_runtime,
                            exposed_name,
                            bound_parameter_names=bound_parameter_names,
                        )
                    )
                else:
                    description = self._description(resolved_tool_config, tool_runtime)
                    if knowledge_space is not None and len(choices) > 1:
                        description = (
                            f"{description or 'Create a research task.'} "
                            f"Agent Knowledge Base: {knowledge_space.name} (alias: {knowledge_space.id})."
                        )
                        if knowledge_space.description:
                            description += f" {knowledge_space.description}"
                    prepared_core.append(
                        self._to_core_backend_tool_config(
                            resolved_tool_config,
                            tool_runtime,
                            exposed_name,
                            description=description,
                            bound_parameter_names=bound_parameter_names,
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

    @staticmethod
    def _resolve_tool_runtime_parameters(
        tool_config: AgentSoulDifyToolConfig,
        *,
        variable_pool: TemplateVariablePool | None,
    ) -> AgentSoulDifyToolConfig:
        """Resolve workflow variable templates inside ``runtime_parameters``.

        Preconditions: ``tool_config`` is a validated tool config. ``variable_pool``
        belongs to the current workflow run, or is ``None`` when no workflow pool
        is available (in which case template strings are returned unchanged).

        Postconditions: returns ``tool_config`` unchanged when no pool is given
        or no parameter contains a variable reference; otherwise returns a copy
        with resolved values while leaving both inputs unmutated. Whole-value
        references preserve native booleans, numbers, strings, lists, and dicts
        so downstream parameter validation sees the true runtime value; missing
        variables raise ``WorkflowAgentDifyToolsBuildError``.
        """
        if variable_pool is None or not tool_config.runtime_parameters:
            return tool_config

        resolved_parameters = {
            name: _resolve_parameter_value(value, variable_pool, tool_name=tool_config.tool_name, parameter_name=name)
            for name, value in tool_config.runtime_parameters.items()
        }
        return tool_config.model_copy(update={"runtime_parameters": resolved_parameters})

    def _to_plugin_backend_tool_config(
        self,
        tool_config: AgentSoulDifyToolConfig,
        tool_runtime: Tool,
        exposed_name: str,
        *,
        bound_parameter_names: frozenset[str] = frozenset(),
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
        parameters = self._prepared_parameters(tool_runtime, bound_parameter_names=bound_parameter_names)
        runtime_parameters = self._runtime_parameters(
            tool_runtime,
            parameters,
            tool_config=tool_config,
            bound_parameter_names=bound_parameter_names,
        )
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
            parameters_json_schema=self._plugin_parameters_json_schema(
                tool_runtime, parameters, bound_parameter_names=bound_parameter_names
            ),
            max_calls_per_run=tool_config.max_calls_per_run,
        )

    def _to_core_backend_tool_config(
        self,
        tool_config: AgentSoulDifyToolConfig,
        tool_runtime: Tool,
        exposed_name: str,
        description: str | None = None,
        *,
        bound_parameter_names: frozenset[str] = frozenset(),
    ) -> DifyCoreToolConfig:
        parameters = self._prepared_parameters(tool_runtime, bound_parameter_names=bound_parameter_names)
        return DifyCoreToolConfig(
            provider_type=_CORE_TOOL_PROVIDER_TYPES[tool_config.provider_type],
            provider_id=self._provider_id(tool_config),
            tool_name=tool_config.tool_name or exposed_name,
            credential_id=tool_config.credential_ref.id if tool_config.credential_ref else None,
            name=exposed_name,
            description=description or self._description(tool_config, tool_runtime),
            runtime_parameters=self._runtime_parameters(
                tool_runtime,
                parameters,
                tool_config=tool_config,
                bound_parameter_names=bound_parameter_names,
            ),
            parameters=parameters,
            parameters_json_schema=_strip_bound_parameters_from_schema(
                tool_runtime.get_llm_parameters_json_schema(),
                bound_parameter_names=bound_parameter_names,
            ),
            max_calls_per_run=tool_config.max_calls_per_run,
        )

    @staticmethod
    def _credential_type(
        tool_config: AgentSoulDifyToolConfig,
        credentials: Mapping[str, Any],
    ) -> DifyPluginToolCredentialType:
        if not credentials and tool_config.credential_type == "unauthorized":
            return "unauthorized"
        return tool_config.credential_type

    @staticmethod
    def _prepared_parameters(
        tool_runtime: Tool,
        *,
        bound_parameter_names: frozenset[str] = frozenset(),
    ) -> list[DifyPluginToolParameter]:
        """Convert visible tool parameters to detached DTOs and hide bound ones.

        Preconditions: ``tool_runtime.get_merged_runtime_parameters()`` returns
        detached declarations.

        Postconditions: returns new ``DifyPluginToolParameter`` instances without
        mutating ``tool_runtime``. Parameters in ``bound_parameter_names`` are
        marked ``FORM`` so downstream runtime layers treat them as authoritative
        hidden inputs rather than model-supplied arguments.
        """
        prepared: list[DifyPluginToolParameter] = []
        for parameter in visible_parameters(
            tool_runtime.get_merged_runtime_parameters(),
            tool_runtime.runtime.runtime_parameters if tool_runtime.runtime else {},
        ):
            dto = DifyPluginToolParameter.model_validate(parameter.model_dump(mode="json"))
            if dto.name in bound_parameter_names and dto.form is DifyPluginToolParameterForm.LLM:
                dto = dto.model_copy(update={"form": DifyPluginToolParameterForm.FORM})
            prepared.append(dto)
        return prepared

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
        *,
        bound_parameter_names: frozenset[str] = frozenset(),
    ) -> dict[str, Any]:
        schema = _strip_bound_parameters_from_schema(
            tool_runtime.get_llm_parameters_json_schema(),
            bound_parameter_names=bound_parameter_names,
        )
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
        *,
        tool_config: AgentSoulDifyToolConfig | None = None,
        bound_parameter_names: frozenset[str] = frozenset(),
    ) -> dict[str, Any]:
        """Collect prepared hidden runtime parameters including bound LLM arguments.

        Preconditions: ``tool_config`` contains already resolved
        ``runtime_parameters`` when provided; ``bound_parameter_names`` identifies
        parameters bound to workflow variable templates before resolution.

        Postconditions: returns a fresh dict containing ``tool_runtime``'s
        resolved form parameters plus any bound LLM-declared parameter values
        cast according to their declared ``ToolParameter`` type. Raises
        ``WorkflowAgentDifyToolsBuildError`` when any required non-LLM parameter
        (including a bound LLM parameter whose variable resolved to missing) is
        absent or when a bound value cannot be cast to its declared type.
        """
        runtime = tool_runtime.runtime
        runtime_parameters = dict(runtime.runtime_parameters if runtime is not None else {})
        if tool_config is not None and bound_parameter_names:
            declared = {parameter.name: parameter for parameter in tool_runtime.get_merged_runtime_parameters()}
            for name in bound_parameter_names:
                parameter_decl = declared.get(name)
                value = tool_config.runtime_parameters.get(name)
                if (
                    parameter_decl is not None
                    and parameter_decl.form is ToolParameter.ToolParameterForm.LLM
                    and value is not None
                ):
                    runtime_parameters[name] = _cast_bound_parameter_value(
                        parameter_decl,
                        value,
                        tool_name=tool_runtime.entity.identity.name,
                    )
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


def _resolve_parameter_value(
    value: Any,
    variable_pool: TemplateVariablePool,
    *,
    tool_name: str | None,
    parameter_name: str,
) -> Any:
    """Resolve workflow variable templates inside one tool parameter value.

    Preconditions: ``variable_pool`` belongs to the current workflow run.
    Postconditions: non-string values and strings without variable references
    are returned unchanged. Whole-value references return the underlying
    variable object (preserving booleans, numbers, lists, dicts, and ``None``);
    interpolated templates delegate to ``resolve_template_value``. Missing
    references raise ``WorkflowAgentDifyToolsBuildError``.
    """
    if not isinstance(value, str) or VARIABLE_PATTERN.search(value) is None:
        return value
    if match := VARIABLE_PATTERN.fullmatch(value):
        selector = match.group(1)
        segment = variable_pool.get(selector.split("."))
        if segment is None:
            raise WorkflowAgentDifyToolsBuildError(
                "agent_tool_variable_not_found",
                f"Dify Tool {tool_name!r} parameter {parameter_name!r}: workflow variable {selector} is not available.",
            )
        return segment.to_object()
    try:
        return resolve_template_value(value, variable_pool)
    except ValueError as exc:
        raise WorkflowAgentDifyToolsBuildError(
            "agent_tool_variable_not_found",
            f"Dify Tool {tool_name!r} parameter {parameter_name!r}: {exc}",
        ) from exc


def _cast_bound_parameter_value(
    parameter: ToolParameter,
    value: Any,
    *,
    tool_name: str,
) -> Any:
    """Coerce a bound parameter value according to its declared tool parameter type.

    Preconditions: ``parameter`` is the declared ``ToolParameter`` and ``value``
    is non-``None``.
    Postconditions: returns the normalized runtime value. Raises
    ``WorkflowAgentDifyToolsBuildError`` when coercion fails.
    """
    try:
        return parameter.init_frontend_parameter(value) if parameter.multiple else parameter.type.cast_value(value)
    except (ValueError, TypeError) as exc:
        raise WorkflowAgentDifyToolsBuildError(
            "agent_tool_config_invalid",
            f"Dify Tool {tool_name!r} parameter {parameter.name!r} has an invalid bound value.",
        ) from exc


def _strip_bound_parameters_from_schema(
    schema: dict[str, Any],
    *,
    bound_parameter_names: frozenset[str],
) -> dict[str, Any]:
    """Remove bound parameter names from a model-facing JSON schema copy.

    Preconditions: ``schema`` is a JSON schema dict produced by the tool runtime.
    Postconditions: returns ``schema`` with bound keys removed from
    ``properties`` and ``required``; leaves ``schema`` unchanged when no bound
    parameters are present.
    """
    if not bound_parameter_names:
        return schema
    updated = dict(schema)
    properties = updated.get("properties")
    if isinstance(properties, dict):
        updated["properties"] = {name: prop for name, prop in properties.items() if name not in bound_parameter_names}
    required = updated.get("required")
    if isinstance(required, list):
        updated["required"] = [name for name in required if name not in bound_parameter_names]
    return updated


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
