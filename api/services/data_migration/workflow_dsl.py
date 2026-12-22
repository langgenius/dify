from typing import Any


def agent_tool_configs(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Return tool dictionaries from a workflow node's data in their original order.

    A top-level list takes precedence even when empty. Ignore malformed entries
    and return the original dictionaries so import can rewrite provider IDs in place.
    """
    tools = data.get("tools")
    if not isinstance(tools, list):
        parameters = data.get("agent_parameters")
        if not isinstance(parameters, dict):
            return []
        parameter = parameters.get("tools")
        if not isinstance(parameter, dict):
            return []
        tools = parameter.get("value")
        if not isinstance(tools, list):
            return []
    return [tool for tool in tools if isinstance(tool, dict)]
