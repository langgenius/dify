"""What the canvas keeps in a workflow graph beside the steps a run reads."""

from collections.abc import Mapping
from typing import Any, Final

_NOTE_TYPE: Final = "custom-note"
# Where the canvas was left.
CANVAS_VIEW_KEY: Final = "viewport"
# The step settings that are only the canvas's state.
CANVAS_STATE_KEYS: Final = frozenset({"selected", "_connectedSourceHandleIds", "_connectedTargetHandleIds"})
# The handle a step without branches is left by.
SOURCE_HANDLE: Final = "source"


def is_canvas_note(node: Mapping[str, Any]) -> bool:
    """Canvas notes are persisted with the graph but have no executable data."""
    return node.get("type") == _NOTE_TYPE
