"""The connected accounts a workflow step names by id, which only the workspace that owns them may see or choose."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Final

from constants.trigger import TRIGGER_PLUGIN_NODE_TYPE
from graphon.enums import BuiltinNodeTypes

_TOOL_ACCOUNT: Final = "credential_id"
_TOOL_KEYS: Final = frozenset({_TOOL_ACCOUNT, "test_credential_id"})
_SUBSCRIPTION: Final = "subscription_id"

# The setting that holds the id of the account a step runs with, by step type.
STEP_ACCOUNT_KEYS: Final[Mapping[str, str]] = {
    BuiltinNodeTypes.TOOL: _TOOL_ACCOUNT,
    TRIGGER_PLUGIN_NODE_TYPE: _SUBSCRIPTION,
}


def _without(data: Mapping[str, Any], names: frozenset[str]) -> dict[str, Any]:
    return {key: value for key, value in data.items() if key not in names}


def _tool(data: Mapping[str, Any]) -> dict[str, Any]:
    return _without(data, _TOOL_KEYS)


def _agent(data: Mapping[str, Any]) -> dict[str, Any]:
    """An unfinished strategy Agent step may hold anything where its tools go."""
    parameters = data.get("agent_parameters")
    tools = parameters.get("tools") if isinstance(parameters, Mapping) else None
    given = tools.get("value") if isinstance(tools, Mapping) else None
    if not isinstance(parameters, Mapping) or not isinstance(tools, Mapping) or not isinstance(given, list):
        return dict(data)
    bare = [_without(tool, frozenset({_TOOL_ACCOUNT})) if isinstance(tool, Mapping) else tool for tool in given]
    return {**data, "agent_parameters": {**parameters, "tools": {**tools, "value": bare}}}


def _trigger(data: Mapping[str, Any]) -> dict[str, Any]:
    return {**data, _SUBSCRIPTION: ""}


_WITHOUT_ACCOUNTS: Final[Mapping[str, Callable[[Mapping[str, Any]], dict[str, Any]]]] = {
    BuiltinNodeTypes.TOOL: _tool,
    BuiltinNodeTypes.AGENT: _agent,
    TRIGGER_PLUGIN_NODE_TYPE: _trigger,
}


def without_accounts(data: Mapping[str, Any], step_type: object = None) -> dict[str, Any]:
    """The step's data as others see it. ``step_type`` is for data that does not say its own type."""
    hide = _WITHOUT_ACCOUNTS.get(str(data.get("type") or step_type))
    return dict(data) if hide is None else hide(data)


def account_of(data: Mapping[str, Any]) -> object:
    """The id of the account the step runs with; None when none was chosen or its type has none."""
    key = STEP_ACCOUNT_KEYS.get(str(data.get("type")))
    return None if key is None else data.get(key)


def with_account(data: Mapping[str, Any], account_id: str | None) -> dict[str, Any]:
    """The step running with ``account_id``, or with none chosen. Its type must be one of ``STEP_ACCOUNT_KEYS``."""
    bare = without_accounts(data)
    return bare if account_id is None else {**bare, STEP_ACCOUNT_KEYS[data["type"]]: account_id}
