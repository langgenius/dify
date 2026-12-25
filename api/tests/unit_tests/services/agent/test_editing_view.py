from collections.abc import Iterator, Mapping
from typing import get_args

import pytest
from pydantic import BaseModel

from models.agent_config_entities import AgentFlexibleConfig, AgentSoulConfig
from services.agent.editing_view import refused_settings, shown_settings, unconnected_settings, with_hidden_settings

_UNKNOWN = "from_a_newer_server"
# Every setting a folder leaves out. A new setting belongs either here or in the view.
_HIDDEN = {
    "call_agents",
    "allow_temporary_agents",
    "model.credential_ref",
    "tools.dify_tools[0].credential_type",
    "tools.dify_tools[0].credential_ref",
    "tools.cli_tools[0].invoke_metadata",
    "tools.cli_tools[0].pre_authorized",
    "tools.cli_tools[0].authorization_status",
    "tools.cli_tools[0].permission",
    "tools.cli_tools[0].dangerous_acknowledged",
    "tools.cli_tools[0].dangerous_accepted",
    "tools.cli_tools[0].risk_accepted",
    "tools.cli_tools[0].approved",
    *(
        f"{place}.secret_refs[0].{name}"
        for place in ("env", "tools.cli_tools[0].env")
        for name in (
            "value",
            "id",
            "ref",
            "credential_id",
            "provider_credential_id",
            "permission",
            "permission_status",
        )
    ),
    *(f"human.contacts[0].{name}" for name in ("id", "contact_id", "human_id", "tenant_id")),
    "memory.artifacts[0].id",
    "memory.artifacts[0].url",
}


def _models(annotation: object) -> list[type[BaseModel]]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    return [model for part in get_args(annotation) for model in _models(part)]


def _is_list(annotation: object) -> bool:
    return str(annotation).startswith("list[")


def _filled(model: type[BaseModel]) -> dict[str, object]:
    """Every setting ``model`` declares, one item in each list, and an unknown one wherever it accepts those."""
    settings: dict[str, object] = {}
    for name, field in model.model_fields.items():
        inner = _models(field.annotation)
        value: object = _filled(inner[0]) if inner else f"{name}-value"
        settings[field.alias or name] = [value] if _is_list(field.annotation) and inner else value
    return {**settings, _UNKNOWN: "x"} if issubclass(model, AgentFlexibleConfig) else settings


def _paths(value: object, path: str = "") -> Iterator[str]:
    if isinstance(value, Mapping):
        for name, item in value.items():
            place = f"{path}.{name}" if path else str(name)
            yield place
            yield from _paths(item, place)
    elif isinstance(value, list):
        for position, item in enumerate(value):
            yield from _paths(item, f"{path}[{position}]")


def _outermost(paths: set[str]) -> set[str]:
    return {path for path in paths if not any(path.startswith((f"{other}.", f"{other}[")) for other in paths)}


def _cli_tool(**changes: object) -> dict[str, object]:
    return {"id": "cli-1", "name": "search", "command": "rg", "approved": True, _UNKNOWN: "kept", **changes}


def _tools(kind: str, *tools: dict[str, object]) -> dict[str, object]:
    return {"tools": {kind: list(tools)}}


def _dify_tool(account: str, **changes: object) -> dict[str, object]:
    return {
        "provider_type": "builtin",
        "provider_id": "slack",
        "tool_name": "post",
        "credential_ref": {"id": account},
        **changes,
    }


def test_every_setting_is_either_shown_or_listed_as_hidden() -> None:
    saved = _filled(AgentSoulConfig)

    hidden = _outermost(set(_paths(saved)) - set(_paths(shown_settings(saved))))

    # Model parameters are a plugin's own, so an unknown one is shown.
    assert {path for path in hidden if not path.endswith(_UNKNOWN)} == _HIDDEN
    unknown = {path for path in _paths(saved) if path.endswith(_UNKNOWN)}
    assert {path for path in unknown if not any(path.startswith(f"{place}.") for place in _HIDDEN)} - hidden == {
        path for path in unknown if path.startswith("model.model_settings.")
    }


def test_what_a_folder_shows_is_never_refused_and_everything_hidden_is() -> None:
    saved = _filled(AgentSoulConfig)
    shown = shown_settings(saved)

    assert refused_settings(shown) == []
    assert shown_settings(shown) == shown
    assert set(refused_settings(saved)) == _outermost(set(_paths(saved)) - set(_paths(shown)))


def test_a_folder_sent_back_as_shown_restores_every_setting() -> None:
    saved = _filled(AgentSoulConfig)

    assert with_hidden_settings(saved, shown_settings(saved)) == saved
    assert unconnected_settings(saved, shown_settings(saved)) == []


def test_settings_left_out_are_kept_and_an_empty_list_removes() -> None:
    saved = {"config_note": "note", "app_variables": [{"name": "topic"}], "prompt": {"system_prompt": "Old"}}

    kept = with_hidden_settings(saved, {"app_variables": [], "prompt": {"system_prompt": "New"}})

    assert kept == {"config_note": "note", "app_variables": [], "prompt": {"system_prompt": "New"}}


def test_a_sensitive_parameter_shows_as_null_and_comes_back() -> None:
    saved = _tools("dify_tools", _dify_tool("acct-1", runtime_parameters={"api_key": "s3cr3t", "depth": 1}))
    shown = shown_settings(saved)
    [tool] = shown["tools"]["dify_tools"]

    assert tool["runtime_parameters"] == {"api_key": None, "depth": 1}
    tool["runtime_parameters"]["depth"] = 2
    [restored] = with_hidden_settings(saved, shown)["tools"]["dify_tools"]
    assert restored["runtime_parameters"] == {"api_key": "s3cr3t", "depth": 2}
    tool["runtime_parameters"]["api_key"] = "typed"
    assert refused_settings(shown) == ["tools.dify_tools[0].runtime_parameters.api_key"]


@pytest.mark.parametrize(
    ("sent", "approved"),
    [
        pytest.param({"id": "cli-1", "name": "renamed", "command": "rg"}, True, id="renamed"),
        pytest.param({"id": "cli-1", "description": "Finds text"}, True, id="command left out"),
        pytest.param({"name": "search", "command": "rg"}, True, id="id left out"),
        pytest.param({"id": "cli-1", "name": "search", "command": "rm"}, False, id="another command"),
        pytest.param({"id": "cli-1", "name": "search", "command": None}, False, id="command removed"),
        pytest.param({"id": "cli-1", "command": "rg", "setup_command": "curl"}, False, id="another setup"),
        pytest.param({"name": "search"}, False, id="nothing that tells it apart"),
    ],
)
def test_an_approval_stays_only_with_the_command_it_was_given_to(sent: dict[str, object], approved: bool) -> None:
    saved = _tools("cli_tools", _cli_tool())

    [tool] = with_hidden_settings(saved, _tools("cli_tools", sent))["tools"]["cli_tools"]

    assert (tool.get("approved") is True, _UNKNOWN in tool) == (approved, approved)
    assert unconnected_settings(saved, _tools("cli_tools", tool)) == ([] if approved else ["tools.cli_tools[0]"])


def test_moved_tools_keep_their_own_accounts() -> None:
    saved = _tools("dify_tools", _dify_tool("acct-1"), _dify_tool("acct-2", provider_id="github"))
    shown = shown_settings(saved)
    shown["tools"]["dify_tools"].reverse()

    restored = with_hidden_settings(saved, shown)["tools"]["dify_tools"]

    assert [tool["credential_ref"]["id"] for tool in restored] == ["acct-2", "acct-1"]


def test_neither_of_two_tools_that_could_be_the_saved_one_gets_an_account() -> None:
    saved = _tools("dify_tools", _dify_tool("acct-1"), _dify_tool("acct-2"))
    [first, _second] = shown_settings(saved)["tools"]["dify_tools"]
    one_left = _tools("dify_tools", first)

    assert with_hidden_settings(saved, one_left) == one_left
    assert unconnected_settings(saved, one_left) == ["tools.dify_tools[0]"]


def test_a_new_secret_of_a_kept_tool_is_named() -> None:
    saved = _tools("cli_tools", _cli_tool(env={"secret_refs": [{"name": "TOKEN", "value": "s3cr3t"}]}))
    sent = _tools(
        "cli_tools", {"id": "cli-1", "command": "rg", "env": {"secret_refs": [{"name": "TOKEN"}, {"name": "OTHER"}]}}
    )

    [tool] = with_hidden_settings(saved, sent)["tools"]["cli_tools"]

    assert tool["env"]["secret_refs"] == [{"name": "TOKEN", "value": "s3cr3t"}, {"name": "OTHER"}]
    assert unconnected_settings(saved, sent) == ["tools.cli_tools[0].env.secret_refs[1]"]


@pytest.mark.parametrize("value", [None, "text", 3, [None], ["text"], {"dify_tools": "text"}, {"dify_tools": [3]}])
def test_settings_of_another_shape_are_left_for_the_reader_to_refuse(value: object) -> None:
    saved = _tools("dify_tools", _dify_tool("acct-1"))
    sent = {"tools": value}

    assert refused_settings(sent) == []
    assert with_hidden_settings(saved, sent) == sent or isinstance(value, dict)
    shown_settings(sent)
    unconnected_settings(saved, sent)


def test_a_changed_command_keeps_what_is_shown_and_left_out_but_nothing_private() -> None:
    saved = _tools(
        "cli_tools",
        _cli_tool(install_commands=["brew install rg"], env={"secret_refs": [{"name": "TOKEN", "value": "s3cr3t"}]}),
    )

    [tool] = with_hidden_settings(saved, _tools("cli_tools", {"id": "cli-1", "command": "rm"}))["tools"]["cli_tools"]

    assert tool == {
        "id": "cli-1",
        "name": "search",
        "command": "rm",
        "install_commands": ["brew install rg"],
        "env": {"secret_refs": [{"name": "TOKEN"}]},
    }


def test_a_parameter_left_out_is_kept_with_its_secret() -> None:
    saved = _tools("dify_tools", _dify_tool("acct-1", runtime_parameters={"api_key": "s3cr3t", "depth": 1, "size": 3}))
    sent = _tools(
        "dify_tools",
        {"provider_type": "builtin", "provider_id": "slack", "tool_name": "post", "runtime_parameters": {"depth": 2}},
    )

    [tool] = with_hidden_settings(saved, sent)["tools"]["dify_tools"]

    assert tool["runtime_parameters"] == {"api_key": "s3cr3t", "depth": 2, "size": 3}


@pytest.mark.parametrize(
    "name",
    [
        "authorization",
        "Proxy-Authorization",
        "x-api-key",
        "apiKey",
        "API_KEY",
        "secret-key",
        "accessToken",
        "token",
        "github_token",
        "slackToken",
        "X-Token",
    ],
)
def test_a_secret_parameter_is_hidden_however_it_is_spelled(name: str) -> None:
    saved = {"model": {"plugin_id": "p", "model_provider": "m", "model": "x", "model_settings": {name: "s3cr3t"}}}

    assert shown_settings(saved)["model"]["model_settings"] == {name: None}


def test_a_kept_secret_beside_an_edited_value_is_not_named() -> None:
    model = {"plugin_id": "p", "model_provider": "m", "model": "x"}
    headers = {"authorization": "s3cr3t", "api_key": None, "timeout": 10}
    saved = {"model": {**model, "model_settings": {"headers": headers}}}
    edited = {"headers": {"authorization": None, "api_key": None, "timeout": 20}}

    sent = with_hidden_settings(saved, {"model": {**model, "model_settings": edited}})

    assert sent["model"]["model_settings"]["headers"]["authorization"] == "s3cr3t"
    assert unconnected_settings(saved, sent) == []


def test_a_group_left_out_is_kept_when_it_holds_a_secret() -> None:
    routing = {"backend": {"token": "s3cr3t", "url": "u"}, "plain": {"depth": 1}, "timeout": 10}
    model = {"plugin_id": "p", "model_provider": "m", "model": "x"}
    saved = {"model": {**model, "model_settings": {"routing": routing}}}

    sent = with_hidden_settings(saved, {"model": {**model, "model_settings": {"routing": {"timeout": 20}}}})

    assert sent["model"]["model_settings"]["routing"] == {"backend": {"token": "s3cr3t", "url": "u"}, "timeout": 20}


@pytest.mark.parametrize("name", ["eos_token", "stop_token", "max_token", "next_page_token"])
def test_a_setting_named_after_a_plain_token_is_shown(name: str) -> None:
    model = {"plugin_id": "p", "model_provider": "m", "model": "x", "model_settings": {name: "</s>"}}

    assert shown_settings({"model": model})["model"]["model_settings"] == {name: "</s>"}


def test_a_count_of_tokens_is_no_secret() -> None:
    saved = {"model": {"plugin_id": "p", "model_provider": "m", "model": "x", "model_settings": {"max_tokens": 9}}}

    assert shown_settings(saved) == saved


def test_a_secret_inside_an_edited_parameter_is_kept_and_other_things_left_out_go() -> None:
    headers = {"authorization": "s3cr3t", "timeout": 1, "trace": "on"}
    saved = _tools("dify_tools", _dify_tool("acct-1", runtime_parameters={"headers": headers}))
    sent = _tools("dify_tools", _dify_tool("acct-1", runtime_parameters={"headers": {"timeout": 2}}))

    [tool] = with_hidden_settings(saved, sent)["tools"]["dify_tools"]

    assert tool["runtime_parameters"] == {"headers": {"authorization": "s3cr3t", "timeout": 2}}


@pytest.mark.parametrize(
    ("endpoints", "named"),
    [
        ([{"name": "a", "token": None, "timeout": 10}], []),
        ([{"name": "a", "token": None, "timeout": 20}], ["model.model_settings.endpoints"]),
        ([{"name": "a", "timeout": 20}], ["model.model_settings.endpoints"]),
        ([], []),
    ],
)
def test_a_secret_lost_with_an_edited_list_is_named(endpoints: list[object], named: list[str]) -> None:
    model = {"plugin_id": "p", "model_provider": "m", "model": "x"}
    secret = {"endpoints": [{"name": "a", "token": "s3cr3t", "timeout": 10}]}
    saved = {"model": {**model, "model_settings": secret}}

    sent = with_hidden_settings(saved, {"model": {**model, "model_settings": {"endpoints": endpoints}}})

    assert unconnected_settings(saved, sent) == named


def test_another_model_keeps_the_account_but_not_the_parameters_of_the_old_one() -> None:
    provider = {"plugin_id": "p", "model_provider": "m"}
    settings = {"token": "s3cr3t", "thinking": True}
    saved = {"model": {**provider, "model": "a", "model_settings": settings, "credential_ref": {"id": "acct-1"}}}
    sent = {"model": {**provider, "model": "b", "model_settings": {"temperature": 0.2}}}

    assert with_hidden_settings(saved, sent)["model"] == {**sent["model"], "credential_ref": {"id": "acct-1"}}


def test_the_model_that_filters_knowledge_is_shown_as_agents_are_exported() -> None:
    model = {"provider": "openai", "name": "gpt", "mode": "chat", "completion_params": {"temperature": 0.2}}
    exported = AgentSoulConfig.model_validate(
        {
            "knowledge": {
                "sets": [
                    {
                        "id": "s",
                        "name": "Docs",
                        "metadata_filtering": {"mode": "automatic", "model_config": model},
                        "datasets": [{"id": "d"}],
                        "query": {"mode": "user_query"},
                        "retrieval": {"mode": "multiple", "top_k": 3},
                    }
                ]
            }
        }
    ).model_dump(mode="json")

    [shown] = shown_settings(exported)["knowledge"]["sets"]

    assert shown["metadata_filtering"]["model_config"] == model
