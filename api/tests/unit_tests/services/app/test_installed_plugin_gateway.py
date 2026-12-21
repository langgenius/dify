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


def _workspace(monkeypatch: pytest.MonkeyPatch, *installed: str, down: bool = False) -> list[list[str]]:
    asked: list[list[str]] = []

    def list_installations(tenant_id: str, ids: Sequence[str]) -> list[_Installed]:
        assert tenant_id == "workspace-1"
        asked.append([*ids])
        if down:
            raise PluginDaemonInternalServerError("down")
        return [_Installed(plugin_id) for plugin_id in installed if plugin_id in ids]

    monkeypatch.setattr(installed_plugin_gateway.PluginService, "list_installations_from_ids", list_installations)
    return asked


def test_only_what_the_workspace_lacks_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    _workspace(monkeypatch, "acme/chat")

    assert InstalledPluginGateway().missing(_CONTEXT, ["acme/chat", "acme/search"]) == {"acme/search"}


def test_a_tool_dify_ships_itself_is_not_asked_about(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = _workspace(monkeypatch)

    assert InstalledPluginGateway().missing(_CONTEXT, ["langgenius/time"]) == frozenset()
    assert asked == []


def test_a_daemon_that_does_not_answer_leaves_it_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    _workspace(monkeypatch, down=True)

    assert InstalledPluginGateway().missing(_CONTEXT, ["acme/chat"]) is None
