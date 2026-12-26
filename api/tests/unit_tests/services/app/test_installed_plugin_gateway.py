from collections.abc import Sequence
from dataclasses import dataclass

import pytest

from core.plugin.impl.exc import PluginDaemonInternalServerError
from machinery.context import RequestContext
from services.app import installed_plugin_gateway
from services.app.installed_plugin_gateway import InstalledPluginGateway

_CONTEXT = RequestContext("request-1", None, "account-1", "workspace-1")


@dataclass(frozen=True)
class _Installed:
    plugin_id: str


def _workspace(monkeypatch: pytest.MonkeyPatch, *installed: str, failure: Exception | None = None) -> None:
    def list_installations(tenant_id: str, ids: Sequence[str]) -> list[_Installed]:
        assert tenant_id == "workspace-1"
        if failure is not None:
            raise failure
        return [_Installed(plugin_id) for plugin_id in installed if plugin_id in ids]

    monkeypatch.setattr(installed_plugin_gateway.PluginService, "list_installations_from_ids", list_installations)


def test_only_what_the_workspace_lacks_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    _workspace(monkeypatch, "acme/chat")

    assert InstalledPluginGateway().missing(_CONTEXT, ["acme/chat", "acme/search"]) == {"acme/search"}


def test_only_the_short_name_is_a_tool_dify_ships_itself() -> None:
    gateway = InstalledPluginGateway()

    assert gateway.ships("time")
    assert not gateway.ships("langgenius/time/time")


@pytest.mark.parametrize(
    "failure", [PluginDaemonInternalServerError("down"), ValueError("Failed to request plugin daemon")]
)
def test_a_daemon_that_does_not_answer_leaves_it_unknown(monkeypatch: pytest.MonkeyPatch, failure: Exception) -> None:
    _workspace(monkeypatch, failure=failure)

    assert InstalledPluginGateway().missing(_CONTEXT, ["acme/chat"]) is None
