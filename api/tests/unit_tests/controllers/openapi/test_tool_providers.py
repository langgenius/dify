import uuid
from collections.abc import Callable, Collection

import pytest
from flask import Flask
from pydantic import ValidationError
from sqlalchemy.orm import Session
from werkzeug.exceptions import BadRequest

from constants.oauth_bearer import TokenType
from controllers.common.fields import SimpleResultResponse
from controllers.openapi import tool_providers
from controllers.openapi._errors import CredentialNotFound, ToolNotFound
from controllers.openapi._models import PageQuery, ToolDetailResponse, ToolListQuery, ToolListResponse
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.data import AuthContext
from controllers.openapi.auth.subjects import AccountSubject
from controllers.openapi.tool_providers import (
    ToolApi,
    ToolProviderCredentialApi,
    ToolsApi,
    _credential_write_errors,
    tool_row,
    tool_rows,
)
from core.helper.marketplace import MarketplaceSearchPage, MarketplaceSearchUnavailableError
from core.plugin.entities.plugin_daemon import CredentialType
from core.tools.__base.tool import ToolParameter
from core.tools.entities.api_entities import (
    ToolApiEntity,
    ToolProviderApiEntity,
    ToolProviderCredentialApiEntity,
)
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import ToolProviderType
from extensions.ext_application_services import ApplicationServices
from services.tools.builtin_tools_manage_service import BuiltinToolManageService
from services.tools.workflow_tool_lookup import ToolSource
from tests.helpers.unit.model_factories import make_account, make_tenant


@pytest.mark.parametrize(
    "message",
    [
        "the credential name 'main' is already used",
        "you have reached the maximum number of providers for tavily",
        "provider tavily does not need credentials",
    ],
)
def test_other_failures_are_bad_request_with_the_service_message(message: str) -> None:
    with pytest.raises(BadRequest, match=message):
        with _credential_write_errors():
            raise ValueError(message)


Form = ToolParameter.ToolParameterForm
ParamType = ToolParameter.ToolParameterType


def _param(
    name: str, form: ToolParameter.ToolParameterForm, *, default: str | None = None, required: bool = False
) -> ToolParameter:
    return ToolParameter(
        name=name, label=I18nObject(en_US=name), type=ParamType.STRING, form=form, default=default, required=required
    )


def _tool(name: str, parameters: list[ToolParameter] | None, label: str | None = None) -> ToolApiEntity:
    return ToolApiEntity(
        author="a",
        name=name,
        label=I18nObject(en_US=label if label is not None else name.title()),
        description=I18nObject(en_US=f"{name} tool"),
        parameters=parameters,
    )


def _provider(
    pid: str,
    kind: ToolProviderType,
    tools: list[ToolApiEntity],
    *,
    plugin_id: str = "",
    plugin_unique_identifier: str = "",
    server_identifier: str = "",
    is_team_authorization: bool = True,
) -> ToolProviderApiEntity:
    return ToolProviderApiEntity(
        id=pid,
        author="a",
        name=pid,
        description=I18nObject(en_US=pid),
        icon="",
        label=I18nObject(en_US=pid.split("/")[-1].title()),
        type=kind,
        tools=tools,
        plugin_id=plugin_id,
        plugin_unique_identifier=plugin_unique_identifier,
        server_identifier=server_identifier,
        is_team_authorization=is_team_authorization,
    )


GITHUB = _provider(
    "langgenius/github/github",
    ToolProviderType.BUILT_IN,
    [
        _tool(
            "get_issues",
            [
                _param("repo", Form.LLM, required=True),
                _param("state", Form.FORM, default="open"),
                _param("spec", Form.SCHEMA),
            ],
        )
    ],
    plugin_id="langgenius/github",
    plugin_unique_identifier="langgenius/github:0.1.0@abc",
    is_team_authorization=False,
)


def test_parameters_split_by_form() -> None:
    [row] = tool_rows([GITHUB], words="", provider=None, language=None, row_of=tool_row)
    data = row.node_data
    assert {k: (v.type, v.value) for k, v in data.tool_parameters.items()} == {"repo": ("constant", None)}
    assert {k: (v.type, v.value) for k, v in data.tool_configurations.items()} == {"state": ("constant", "open")}
    assert [p.name for p in row.parameters] == ["repo", "state", "spec"]
    assert data.tool_node_version == "2"
    assert (data.plugin_id, data.plugin_unique_identifier) == ("langgenius/github", "langgenius/github:0.1.0@abc")
    assert (data.provider_id, data.provider_name, data.provider_type) == (
        "langgenius/github/github",
        "langgenius/github/github",
        "builtin",
    )
    assert row.configured is False


def test_mcp_provider_id_is_the_server_identifier_and_no_plugin_fields() -> None:
    mcp = _provider("uuid-1", ToolProviderType.MCP, [_tool("search", [])], server_identifier="my-server")
    [row] = tool_rows([mcp], words="", provider=None, language=None, row_of=tool_row)
    assert row.node_data.provider_id == "my-server"
    assert row.node_data.plugin_id is None
    assert row.node_data.plugin_unique_identifier is None


def test_tool_without_parameters() -> None:
    wf = _provider("wf-uuid", ToolProviderType.WORKFLOW, [_tool("summarize", None)])
    [row] = tool_rows([wf], words="", provider=None, language=None, row_of=tool_row)
    assert row.parameters == []
    assert row.node_data.tool_parameters == {}
    assert row.node_data.tool_configurations == {}
    assert row.node_data.tool_name == "summarize"


def test_label_falls_back_to_name() -> None:
    p = _provider("x/y/z", ToolProviderType.API, [_tool("ping", [], label="")])
    [row] = tool_rows([p], words="", provider=None, language=None, row_of=tool_row)
    assert row.label == "ping"
    assert row.node_data.title == "ping"
    assert row.node_data.tool_label == "ping"


def test_rows_are_flattened_sorted_and_filtered() -> None:
    other = _provider("acme/slack/slack", ToolProviderType.BUILT_IN, [_tool("send", []), _tool("list", [])])

    def rows(*, words: str = "", provider: str | None = None) -> list[tuple[str, str]]:
        found = tool_rows([GITHUB, other], words=words, provider=provider, language=None, row_of=tool_row)
        return [(row.provider, row.name) for row in found]

    slack = [("acme/slack/slack", "list"), ("acme/slack/slack", "send")]
    github = [("langgenius/github/github", "get_issues")]
    assert rows() == slack + github
    assert rows(words="GITHUB") == github
    assert rows(provider="acme/slack/slack") == slack
    assert rows(provider="Slack") == slack
    assert rows(provider="no/such/provider") == []


def test_page_past_the_end() -> None:
    rows = tool_rows([GITHUB], words="", provider=None, language=None, row_of=tool_row)
    page = ToolListResponse.page_of([*rows], query=PageQuery(page=99, limit=20))
    assert (page.data, page.total, page.has_more) == ([], 1, False)


def test_unknown_provider_type_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ToolListQuery.model_validate({"provider_type": "plugin"})


_PROVIDER = "langgenius/tavily/tavily"


def _context(session: Session) -> Context:
    subject = AccountSubject(
        AuthContext(
            subject_email="caller@example.com",
            subject_issuer="dify:account",
            account_id=uuid.uuid4(),
            client_id="difyctl",
            token_id=uuid.uuid4(),
            token_type=TokenType.OAUTH_ACCOUNT,
            expires_at=None,
        )
    )
    ctx = Context(subject, session, {"workspace_id": "ws"}, grant_scopes=frozenset())
    ctx._workspace = make_tenant(tenant_id="ws")
    ctx._caller = make_account(interface_language="en-US")
    return ctx


def _credential(credential_id: str) -> ToolProviderCredentialApiEntity:
    return ToolProviderCredentialApiEntity(
        id=credential_id, name="main", provider=_PROVIDER, credential_type=CredentialType.API_KEY
    )


def _handler(view: Callable[..., object]) -> Callable[..., object]:
    """Return the bare view ``@endpoint`` attaches as ``__handler__``."""
    handler = vars(view).get("__handler__")
    assert callable(handler)
    return handler


def test_delete_removes_a_visible_credential(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    account_application_services: ApplicationServices,
) -> None:
    deleted: list[tuple[str, str, str]] = []

    def credentials(**_kwargs: object) -> list[ToolProviderCredentialApiEntity]:
        return [_credential("cred-1")]

    def delete(tenant_id: str, provider: str, credential_id: str) -> dict[str, str]:
        deleted.append((tenant_id, provider, credential_id))
        return {"result": "success"}

    monkeypatch.setattr(BuiltinToolManageService, "get_builtin_tool_provider_credentials", credentials)
    monkeypatch.setattr(BuiltinToolManageService, "delete_builtin_tool_provider", delete)
    monkeypatch.setattr(tool_providers, "application_services", lambda: account_application_services)

    api = ToolProviderCredentialApi()
    with app.test_request_context(
        f"/openapi/v1/workspaces/ws/tool-providers/{_PROVIDER}/credentials/cred-1", method="DELETE"
    ):
        result = _handler(api.delete)(api, _context(sqlite_session), "ws", _PROVIDER, "cred-1")

    assert result == SimpleResultResponse(result="success")
    assert deleted == [("ws", _PROVIDER, "cred-1")]


def test_delete_answers_404_for_a_credential_the_list_does_not_show(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    account_application_services: ApplicationServices,
) -> None:
    deleted: list[object] = []

    def delete(*_args: object) -> dict[str, str]:
        deleted.append(None)
        return {"result": "success"}

    monkeypatch.setattr(
        BuiltinToolManageService,
        "get_builtin_tool_provider_credentials",
        lambda **_kwargs: [],
    )
    monkeypatch.setattr(BuiltinToolManageService, "delete_builtin_tool_provider", delete)
    monkeypatch.setattr(tool_providers, "application_services", lambda: account_application_services)

    api = ToolProviderCredentialApi()
    with (
        app.test_request_context(
            f"/openapi/v1/workspaces/ws/tool-providers/{_PROVIDER}/credentials/missing", method="DELETE"
        ),
        pytest.raises(CredentialNotFound),
    ):
        _handler(api.delete)(api, _context(sqlite_session), "ws", _PROVIDER, "missing")

    assert deleted == []


def _describable() -> ToolProviderApiEntity:
    tool = _tool(
        "get_issues",
        [
            _param("repo", Form.LLM, required=True),
            _param("cursor", Form.LLM),
            _param("limit", Form.LLM, default="5"),
            _param("state", Form.FORM, default="open"),
            _param("spec", Form.SCHEMA),
        ],
    )
    tool.description = I18nObject(en_US="List issues\nNewest first")
    tool.output_schema = {"type": "object", "properties": {"issues": {"type": "array", "description": "Found"}}}
    return GITHUB.model_copy(update={"tools": [tool]})


@pytest.fixture
def workspace_tools(monkeypatch: pytest.MonkeyPatch) -> list[ToolProviderApiEntity]:
    """The providers installed in workspace ``ws``; a test may add more."""
    installed = [_describable()]

    def providers(
        *, account_id: str, workspace_id: str, sources: Collection[ToolSource] = ()
    ) -> list[ToolProviderApiEntity]:
        assert account_id
        assert workspace_id == "ws"
        return [provider for provider in installed if not sources or provider.type.value in sources]

    monkeypatch.setattr(tool_providers, "list_tool_providers", providers)
    return installed


def _describe(session: Session, provider: str, name: str) -> ToolDetailResponse:
    api = ToolApi()
    result = _handler(api.get)(api, _context(session), "ws", provider, name)
    assert isinstance(result, ToolDetailResponse)
    return result


def _list(session: Session, query: ToolListQuery) -> ToolListResponse:
    api = ToolsApi()
    result = _handler(api.get)(api, _context(session), "ws", query=query)
    assert isinstance(result, ToolListResponse)
    return result


@pytest.mark.usefixtures("workspace_tools")
def test_describe_gives_inputs_outputs_and_a_step_to_paste(sqlite_session: Session) -> None:
    tool = _describe(sqlite_session, "github", "get_issues")

    assert (tool.provider, tool.name, tool.configured) == ("langgenius/github/github", "get_issues", False)
    assert [(row.name, row.required, row.default, row.set_in) for row in tool.inputs] == [
        ("repo", True, None, "tool_parameters"),
        ("cursor", False, None, "tool_parameters"),
        ("limit", False, "5", "tool_parameters"),
        ("state", False, "open", "tool_configurations"),
    ]
    assert [(row.name, row.type) for row in tool.outputs] == [
        ("text", "string"),
        ("files", "array[file]"),
        ("json", "array[object]"),
        ("issues", "array"),
    ]
    assert {name: value.value for name, value in tool.step.tool_parameters.items()} == {"repo": None, "limit": "5"}
    assert {name: value.value for name, value in tool.step.tool_configurations.items()} == {"state": "open"}
    assert (tool.step.provider_id, tool.step.plugin_id) == ("langgenius/github/github", "langgenius/github")
    assert [hint.op for hint in tool.hints] == ["describe.tool_provider"]


@pytest.mark.usefixtures("workspace_tools")
def test_describe_names_the_providers_tools_when_the_name_is_wrong(sqlite_session: Session) -> None:
    with pytest.raises(ToolNotFound, match="get_issues"):
        _describe(sqlite_session, "github", "list_issues")


def test_describe_asks_for_the_full_id_when_a_short_name_fits_two(
    sqlite_session: Session, workspace_tools: list[ToolProviderApiEntity]
) -> None:
    workspace_tools.append(_provider("acme/github/github", ToolProviderType.BUILT_IN, [_tool("get_issues", [])]))

    with pytest.raises(BadRequest, match="acme/github/github, langgenius/github/github"):
        _describe(sqlite_session, "github", "get_issues")
    assert _describe(sqlite_session, "acme/github/github", "get_issues").provider == "acme/github/github"


def _search_answer(**_kwargs: object) -> MarketplaceSearchPage:
    plugin = {
        "plugin_id": "langgenius/wikipedia",
        "latest_package_identifier": "langgenius/wikipedia:1.0.0@abc",
        "latest_version": "1.0.0",
        "category": "tool",
        "label": {"en_US": "Wikipedia"},
        "brief": {"en_US": "Look things up"},
        "install_count": 9,
    }
    return MarketplaceSearchPage.model_validate({"plugins": [plugin], "total": 1})


def _search_down(**_kwargs: object) -> MarketplaceSearchPage:
    raise MarketplaceSearchUnavailableError("no route")


@pytest.mark.usefixtures("workspace_tools")
@pytest.mark.parametrize(
    ("enabled", "search", "hinted"),
    [
        (
            True,
            _search_answer,
            [("install.plugin", {"workspace_id": "ws", "identifiers": ["langgenius/wikipedia:1.0.0@abc"]})],
        ),
        (
            True,
            _search_down,
            [("get.marketplace.plugin", {"workspace_id": "ws", "query": "wikipedia", "category": "tool"})],
        ),
        (False, _search_down, []),
    ],
)
def test_describe_suggests_plugins_for_a_provider_that_is_not_installed(
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    enabled: bool,
    search: Callable[..., MarketplaceSearchPage],
    hinted: list[tuple[str, dict[str, object]]],
) -> None:
    config_overrides(MARKETPLACE_ENABLED=enabled)
    monkeypatch.setattr(tool_providers, "search_plugins", search)

    with pytest.raises(ToolNotFound) as caught:
        _describe(sqlite_session, "langgenius/wikipedia/wikipedia", "search")

    assert [(hint.op, hint.input) for hint in caught.value.hints or []] == hinted


@pytest.mark.usefixtures("workspace_tools")
def test_brief_lists_names_and_one_line_and_leaves_the_rest_out(sqlite_session: Session) -> None:
    page = _list(sqlite_session, ToolListQuery(brief=True)).model_dump(mode="json")

    assert page["data"] == [
        {
            "provider": "langgenius/github/github",
            "provider_type": "builtin",
            "provider_label": "Github",
            "configured": False,
            "name": "get_issues",
            "label": "Get_Issues",
            "description": "List issues",
        }
    ]


@pytest.mark.usefixtures("workspace_tools")
def test_the_normal_list_still_carries_the_whole_tool(sqlite_session: Session) -> None:
    [row] = _list(sqlite_session, ToolListQuery(provider="github")).model_dump(mode="json")["data"]

    assert row["description"] == "List issues\nNewest first"
    assert row["node_data"]["tool_parameters"]["cursor"] == {"type": "constant", "value": None}
    assert len(row["parameters"]) == 5


@pytest.mark.usefixtures("workspace_tools")
def test_an_empty_list_points_at_the_marketplace(
    sqlite_session: Session, config_overrides: Callable[..., None]
) -> None:
    config_overrides(MARKETPLACE_ENABLED=True)

    [hint] = _list(sqlite_session, ToolListQuery(query="wikipedia")).hints

    assert (hint.op, hint.input["query"]) == ("get.marketplace.plugin", "wikipedia")
