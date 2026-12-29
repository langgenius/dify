from collections.abc import Collection

import pytest

from machinery.context import RequestContext
from services.app.package_folder_plugins import plugin_report

_CONTEXT = RequestContext("request-1", None, "account-1", "workspace-1")
_LLM: dict[str, object] = {
    "type": "llm",
    "title": "Ask",
    "model": {"provider": "acme/chat/chat", "name": "m", "mode": "chat"},
    "prompt_template": [{"role": "system", "text": "x"}],
    "context": {"enabled": False, "variable_selector": []},
}


_TOOL: dict[str, object] = {
    "type": "tool",
    "title": "Search",
    "provider_type": "builtin",
    "provider_id": "acme/search/search",
    "provider_name": "search",
    "tool_name": "find",
    "tool_label": "Find",
    "tool_configurations": dict[str, object](),
    "tool_parameters": dict[str, object](),
}
_RETRIEVAL: dict[str, object] = {
    "type": "knowledge-retrieval",
    "title": "Look up",
    "dataset_ids": ["d-1"],
    "retrieval_mode": "multiple",
}
_SHARED = {
    "name": "shared",
    "value_type": "llm",
    "value": {"provider": "acme/other/other", "name": "o", "mode": "chat"},
}


class _EmptyWorkspace:
    def ships(self, tool_provider: str) -> bool:
        return tool_provider == "time"

    def missing(self, context: RequestContext, plugin_ids: Collection[str]) -> Collection[str]:
        assert context == _CONTEXT
        assert plugin_ids
        return plugin_ids


def _missing(data: dict[str, object], *, canvas_type: str = "custom") -> tuple[str, ...]:
    node = {"id": "step", "type": canvas_type, "data": data}
    app = {"workflow": {"graph": {"nodes": [node]}, "environment_variables": [_SHARED]}}
    return plugin_report(_CONTEXT, app, _EmptyWorkspace()).missing


def _agent_missing(*tools: dict[str, object]) -> tuple[str, ...]:
    package = {"soul": {"schema_version": 1, "tools": {"dify_tools": [*tools]}}}
    app = {"workflow": {"graph": {"nodes": list[object]()}}, "agent_packages": {"helper": package}}
    return plugin_report(_CONTEXT, app, _EmptyWorkspace()).missing


def _reranking(*, enabled: bool) -> dict[str, object]:
    config = {
        "top_k": 3,
        "reranking_enable": enabled,
        "reranking_mode": "reranking_model",
        "reranking_model": {"provider": "acme/rank/rank", "model": "r"},
    }
    return {**_RETRIEVAL, "multiple_retrieval_config": config}


@pytest.mark.parametrize(
    ("data", "plugin"),
    [
        pytest.param(_LLM, "acme/chat", id="model"),
        pytest.param({**_LLM, "model_selector": ["env", "shared"]}, "acme/other", id="model a variable chooses"),
        pytest.param(_TOOL, "acme/search", id="tool"),
        pytest.param({**_TOOL, "plugin_id": "acme/old"}, "acme/search", id="tool with an old plugin id"),
        pytest.param({**_TOOL, "model_selector": ["env", "gone"]}, "acme/search", id="tool with a stray setting"),
        pytest.param(_reranking(enabled=True), "acme/rank", id="reranker"),
    ],
)
def test_a_step_needs_the_plugin_its_run_uses(data: dict[str, object], plugin: str) -> None:
    assert _missing(data) == (plugin,)


@pytest.mark.parametrize(
    "data",
    [
        pytest.param({**_LLM, "model_selector": ["env", "gone"]}, id="a variable that is not there chooses"),
        pytest.param({**_LLM, "model_selector": ["env"]}, id="a broken choice"),
        pytest.param({"type": "llm"}, id="unfinished step"),
        pytest.param({**_LLM, "model": {"provider": "", "name": "", "mode": "chat"}}, id="no model chosen"),
        pytest.param({**_TOOL, "provider_type": "workflow", "provider_id": "w-1"}, id="workflow as a tool"),
        pytest.param({**_TOOL, "provider_id": "time"}, id="tool Dify ships"),
        pytest.param(_reranking(enabled=False), id="reranker while reranking is off"),
        pytest.param({"type": "trigger-plugin", "plugin_id": 42}, id="odd plugin id"),
        pytest.param({"type": "trigger-plugin", "plugin_id": "a private note"}, id="text that names no plugin"),
        pytest.param({"type": "parameter-extractor", "parameters": [{"name": "a", "type": []}]}, id="unreadable"),
        pytest.param({}, id="no type"),
    ],
)
def test_a_step_whose_plugin_is_not_certain_asks_nothing(data: dict[str, object]) -> None:
    assert _missing(data) == ()


@pytest.mark.parametrize("variables", [None, 3, [None], [{"name": "M", "value_type": "llm"}]])
def test_malformed_variables_choose_no_model(variables: object) -> None:
    no_steps: list[object] = []
    app = {"workflow": {"graph": {"nodes": no_steps}, "environment_variables": variables}}

    assert plugin_report(_CONTEXT, app, _EmptyWorkspace()).missing == ()


def test_a_canvas_note_needs_no_plugin() -> None:
    assert _missing(_TOOL, canvas_type="custom-note") == ()


def test_a_model_plugin_that_shares_the_name_of_a_shipped_tool_is_still_needed() -> None:
    assert _missing({**_LLM, "model": {"provider": "langgenius/time/m", "name": "m", "mode": "chat"}}) == (
        "langgenius/time",
    )


def test_an_agent_needs_the_plugins_of_the_tools_it_may_call() -> None:
    # Export marks every tool of an Agent as not connected.
    tool: dict[str, object] = {
        "provider_type": "plugin",
        "provider_id": "acme/search/search",
        "tool_name": "find",
        "credential_type": "unauthorized",
    }

    assert _agent_missing(tool) == ("acme/search",)
    assert _agent_missing({**tool, "enabled": False}) == ()
    assert _agent_missing({**tool, "provider_type": "builtin", "provider_id": "time"}) == ()
    workspace_tool = "1135b489-c451-4c28-be2a-866c613a08f8"
    for kind in ("api", "workflow", "mcp"):
        assert _agent_missing({**tool, "provider_type": kind, "provider_id": workspace_tool}) == ()
