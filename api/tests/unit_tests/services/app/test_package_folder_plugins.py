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


class _EmptyWorkspace:
    def missing(self, context: RequestContext, plugin_ids: Collection[str]) -> Collection[str]:
        assert context == _CONTEXT
        assert plugin_ids
        return plugin_ids


def _missing(data: dict[str, object]) -> tuple[str, ...]:
    app = {"workflow": {"graph": {"nodes": [{"id": "step", "data": data}]}}}
    return plugin_report(_CONTEXT, app, _EmptyWorkspace()).missing


def test_a_model_step_needs_its_providers_plugin() -> None:
    assert _missing(_LLM) == ("acme/chat",)


@pytest.mark.parametrize(
    "data",
    [
        pytest.param({**_LLM, "model_selector": ["env", "shared_model"]}, id="an environment variable chooses"),
        pytest.param({"type": "llm"}, id="unfinished step"),
        pytest.param({**_LLM, "model": {"provider": "", "name": "", "mode": "chat"}}, id="no model chosen"),
        pytest.param({"type": "tool", "provider_type": "workflow", "provider_id": "w-1"}, id="workflow as a tool"),
        pytest.param({"type": "trigger-plugin", "plugin_id": 42}, id="odd plugin id"),
        pytest.param({}, id="no type"),
    ],
)
def test_a_step_whose_plugin_is_not_certain_asks_nothing(data: dict[str, object]) -> None:
    assert _missing(data) == ()
