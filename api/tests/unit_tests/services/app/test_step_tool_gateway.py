import pytest

from core.plugin.impl.exc import PluginDaemonInternalServerError
from core.tools.entities.api_entities import ToolApiEntity, ToolProviderApiEntity
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import ToolParameter, ToolProviderType
from machinery.context import RequestContext
from services.app import step_tool_gateway
from services.app.step_tool_gateway import StepToolGateway
from services.tools.workflow_tool_lookup import ToolSource, find_step_tool

_CONTEXT = RequestContext("request-1", None, "account-1", "workspace-1")
_TEXT = I18nObject(en_US="x")


def _input(name: str, form: ToolParameter.ToolParameterForm, default: str | None) -> ToolParameter:
    kind = ToolParameter.ToolParameterType.STRING
    return ToolParameter(name=name, label=_TEXT, type=kind, form=form, default=default)


@pytest.fixture
def listed(monkeypatch: pytest.MonkeyPatch) -> list[list[ToolSource]]:
    """Records which sources were listed; the workspace has one MCP server with one tool."""
    calls: list[list[ToolSource]] = []
    form = ToolParameter.ToolParameterForm
    tool = ToolApiEntity(
        author="a",
        name="find",
        label=_TEXT,
        description=_TEXT,
        parameters=[_input("limit", form.LLM, "5"), _input("depth", form.FORM, "basic"), _input("q", form.LLM, None)],
    )
    server = ToolProviderApiEntity(
        id="uuid-1",
        author="a",
        name="Search",
        description=_TEXT,
        icon="",
        label=_TEXT,
        type=ToolProviderType.MCP,
        server_identifier="search",
        tools=[tool],
    )

    def providers(*, account_id: str, workspace_id: str, sources: list[ToolSource]) -> list[ToolProviderApiEntity]:
        assert (account_id, workspace_id) == ("account-1", "workspace-1")
        calls.append(sources)
        return [server] if sources == [ToolSource.MCP] else []

    monkeypatch.setattr(step_tool_gateway, "list_tool_providers", providers)
    return calls


def test_a_steps_defaults_come_from_its_tool_and_each_source_is_listed_once(listed: list[list[ToolSource]]) -> None:
    defaults = StepToolGateway().defaults(_CONTEXT)
    step = {"provider_type": "mcp", "provider_id": "search", "tool_name": "find"}
    expected = {"tool_parameters": {"limit": "5"}, "tool_configurations": {"depth": "basic"}}

    assert listed == []
    assert (defaults.of(step), defaults.of(step)) == (expected, expected)
    assert listed == [[ToolSource.MCP]]


def test_a_tool_that_is_not_here_has_no_defaults(listed: list[list[ToolSource]]) -> None:
    defaults = StepToolGateway().defaults(_CONTEXT)

    odd: dict[str, object] = {"provider_type": [], "provider_id": [], "tool_name": []}
    steps: tuple[dict[str, object], ...] = (
        {"provider_type": "mcp", "provider_id": "search", "tool_name": "gone"},
        {"provider_type": "builtin", "provider_id": "search", "tool_name": "find"},
        {"provider_type": "from-the-future", "provider_id": "search", "tool_name": "find"},
        {"title": "names no tool"},
        odd,
    )
    for step in steps:
        assert defaults.of(step) == {}
    assert listed == [[ToolSource.MCP], [ToolSource.BUILTIN]]
    assert defaults.unavailable == []


def test_a_source_that_does_not_answer_is_asked_once_and_leaves_the_others_alone(
    listed: list[list[ToolSource]], monkeypatch: pytest.MonkeyPatch
) -> None:
    answering = step_tool_gateway.list_tool_providers
    refused: list[ToolSource] = []

    def providers(*, account_id: str, workspace_id: str, sources: list[ToolSource]) -> list[ToolProviderApiEntity]:
        if sources == [ToolSource.BUILTIN]:
            refused.extend(sources)
            raise PluginDaemonInternalServerError("down")
        return answering(account_id=account_id, workspace_id=workspace_id, sources=sources)

    monkeypatch.setattr(step_tool_gateway, "list_tool_providers", providers)
    defaults = StepToolGateway().defaults(_CONTEXT)
    builtin = {"provider_type": "builtin", "provider_id": "search", "tool_name": "find"}

    assert (defaults.of(builtin), defaults.of(builtin)) == ({}, {})
    assert defaults.of({**builtin, "provider_type": "mcp"})["tool_parameters"] == {"limit": "5"}
    assert (refused, defaults.unavailable) == ([ToolSource.BUILTIN], [ToolSource.BUILTIN])
    assert listed == [[ToolSource.MCP]]


@pytest.mark.parametrize(
    ("provider_id", "found"),
    [
        ("langgenius/tavily/tavily", True),
        ("tavily", True),
        ("acme/tavily/tavily", False),
        ("not/an id", False),
        ("", False),
        (None, False),
        (7, False),
    ],
)
def test_a_steps_provider_is_read_as_a_run_reads_it(provider_id: object, found: bool) -> None:
    tool = ToolApiEntity(author="a", name="find", label=_TEXT, description=_TEXT)
    tavily = ToolProviderApiEntity(
        id="langgenius/tavily/tavily",
        author="a",
        name="tavily",
        description=_TEXT,
        icon="",
        label=_TEXT,
        type=ToolProviderType.BUILT_IN,
        tools=[tool],
    )

    step = {"provider_type": "builtin", "provider_id": provider_id, "tool_name": "find"}

    assert (find_step_tool([tavily], step) == tool) is found
