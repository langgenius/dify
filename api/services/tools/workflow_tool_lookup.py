"""The tools a workflow step can call in a workspace, and what a step needs to call one."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from enum import StrEnum
from typing import Any, Final

from core.db.session_factory import session_factory
from core.tools.entities.api_entities import ToolApiEntity, ToolProviderApiEntity
from core.tools.entities.tool_entities import ToolParameter, ToolProviderType
from models.provider_ids import ToolProviderID
from services.tools.api_tools_manage_service import ApiToolManageService
from services.tools.builtin_tools_manage_service import BuiltinToolManageService
from services.tools.mcp_tools_manage_service import MCPToolManageService
from services.tools.workflow_tools_manage_service import WorkflowToolManageService


class ToolSource(StrEnum):
    """Tool provider types a workflow tool node can call; values match the node's provider_type."""

    BUILTIN = ToolProviderType.BUILT_IN.value
    WORKFLOW = ToolProviderType.WORKFLOW.value
    API = ToolProviderType.API.value
    MCP = ToolProviderType.MCP.value


class ToolInputPlace(StrEnum):
    """The part of a tool step an input is written in. Inputs of any other form are fixed when the tool is added."""

    # Annotation-only names are not members; they declare what `__new__` attaches.
    form: ToolParameter.ToolParameterForm

    PARAMETERS = ("tool_parameters", ToolParameter.ToolParameterForm.LLM)
    CONFIGURATIONS = ("tool_configurations", ToolParameter.ToolParameterForm.FORM)

    def __new__(cls, value: str, form: ToolParameter.ToolParameterForm) -> ToolInputPlace:
        member = str.__new__(cls, value)
        member._value_ = value
        member.form = form
        return member

    @classmethod
    def of(cls, parameter: ToolParameter) -> ToolInputPlace | None:
        return next((place for place in cls if place.form == parameter.form), None)


def _mcp_providers(workspace_id: str) -> list[ToolProviderApiEntity]:
    with session_factory.create_session() as session:
        return MCPToolManageService(session=session).list_providers(tenant_id=workspace_id, include_sensitive=False)


_PROVIDERS: Final[Mapping[ToolSource, Callable[[str, str], list[ToolProviderApiEntity]]]] = {
    ToolSource.BUILTIN: BuiltinToolManageService.list_builtin_tools,
    ToolSource.WORKFLOW: WorkflowToolManageService.list_tenant_workflow_tools,
    ToolSource.API: lambda _account_id, workspace_id: ApiToolManageService.list_api_tools(workspace_id),
    ToolSource.MCP: lambda _account_id, workspace_id: _mcp_providers(workspace_id),
}


def list_tool_providers(
    *, account_id: str, workspace_id: str, sources: Iterable[ToolSource] = tuple(ToolSource)
) -> list[ToolProviderApiEntity]:
    return [provider for source in sources for provider in _PROVIDERS[source](account_id, workspace_id)]


def step_provider_id(provider: ToolProviderApiEntity) -> str:
    """The id a tool step names its provider by; an MCP server goes by its own identifier."""
    return provider.server_identifier or provider.id


def providers_named(providers: Collection[ToolProviderApiEntity], name: str) -> list[ToolProviderApiEntity]:
    """The providers ``name`` stands for: the one with this id, else each whose short name it is.

    ``tavily`` stands for ``langgenius/tavily/tavily``. Several plugins may share a short name.
    """
    exact = [provider for provider in providers if name in {provider.id, step_provider_id(provider)}]
    short = name.casefold()
    return exact or [p for p in providers if short in {p.id.rpartition("/")[2].casefold(), p.name.casefold()}]


def default_inputs(tool: ToolApiEntity) -> dict[str, dict[str, Any]]:
    """The tool's own default for each input that has one, by the part of the step it is written in."""
    return {
        place.value: {
            p.name: p.default for p in tool.parameters or [] if p.form == place.form and p.default is not None
        }
        for place in ToolInputPlace
    }


def _is_step_provider(provider: ToolProviderApiEntity, data: Mapping[str, Any]) -> bool:
    if data.get("provider_type") != provider.type.value:
        return False
    named, own = data.get("provider_id"), step_provider_id(provider)
    if named == own:
        return True
    if provider.type != ToolProviderType.BUILT_IN or not isinstance(named, str) or not named:
        return False
    try:
        # A run reads ``tavily`` as ``langgenius/tavily/tavily``.
        return str(ToolProviderID(named)) == own
    except ValueError:
        return False


def find_step_tool(providers: Sequence[ToolProviderApiEntity], data: Mapping[str, Any]) -> ToolApiEntity | None:
    """The tool a tool step's ``data`` names, or None when the workspace does not have it."""
    return next(
        (
            tool
            for provider in providers
            if _is_step_provider(provider, data)
            for tool in provider.tools
            if tool.name == data.get("tool_name")
        ),
        None,
    )
