"""What one step of an edited app becomes: what the editor wrote, completed from its saved version or as a new step.

Invariants:
- A step sent as it was shown comes back exactly as it was saved, so nothing filled in reads as an edit.
- A value the editor wrote is never replaced, and a choice only the editor can make (a model, a branch, a prompt) is
  never guessed; the graph check reports it.
"""

import copy
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any, Final, Protocol

from domain.app_folder.agent_job import with_settings_once
from domain.app_folder.document import JsonMapping
from domain.workflow.canvas import is_canvas_note
from domain.workflow.containers import INSIDE_MARKS, START_CANVAS_TYPES
from domain.workflow.http_keys import TypedKey, with_blank_key, without_saved_key
from graphon.enums import BuiltinNodeTypes
from libs.canonical_json import same_value

type Node = dict[str, Any]
# The defaults of a tool's inputs, by the part of the step they are written in.
type ToolDefaults = Mapping[str, Mapping[str, Any]]

CANVAS_TYPE: Final = "custom"
TOOL_NODE_VERSION: Final = "2"

# What makes a saved step the same configuration, with what a step that does not say it has.
CONFIGURATION: Final = {"type": "", "version": "1", "agent_node_kind": ""}
WHERE_IT_RUNS: Final = frozenset({*INSIDE_MARKS, "container_id"})
_PROVIDER_KEYS: Final = ("provider_type", "provider_id")
_TOOL_KEYS: Final = (*_PROVIDER_KEYS, "tool_name", "tool_node_version")
# What a tool step says about the one tool, or the one provider, it calls; another one has its own.
_ABOUT_THE_TOOL: Final = frozenset(
    {
        "tool_label",
        "tool_description",
        "tool_parameters",
        "tool_configurations",
        "output_schema",
        "paramSchemas",
        "params",
    }
)
_ABOUT_THE_PROVIDER: Final = frozenset(
    {
        "provider_name",
        "provider_icon",
        "provider_icon_dark",
        "plugin_id",
        "plugin_unique_identifier",
        "is_team_authorization",
    }
)


class StepSchema(Protocol):
    """What the step types of this server say about a step's settings. No method changes its argument."""

    @property
    def account_keys(self) -> frozenset[str]:
        """The settings that say whose account a tool step uses."""
        ...

    def current_shape(self, data: JsonMapping) -> JsonMapping:
        """``data`` under the names the editor uses today."""
        ...

    def filled(self, data: JsonMapping) -> dict[str, Any]:
        """``data`` with what its type defaults; what it says wins."""
        ...

    def filled_as_new(self, data: JsonMapping) -> dict[str, Any]:
        """``filled``, with the settings a new step gets on the canvas."""
        ...

    def branches(self, data: JsonMapping) -> Collection[str] | None:
        """The handles a step chooses one of when it runs; None for a step that follows every connection."""
        ...

    def outputs_read(self, task: str) -> list[dict[str, Any]]:
        """The outputs of other steps an Agent step's task names, as its job lists them."""
        ...


@dataclass(frozen=True)
class PreparedStep:
    """A completed step. ``calls_tool`` when the inputs it leaves out may have defaults only the tool knows."""

    node: Node
    calls_tool: bool = False
    # The settings that stay exactly as saved.
    untouched: Collection[str] = field(default_factory=frozenset)

    def with_tool_defaults(self, defaults: ToolDefaults) -> Node:
        """The step with each input it leaves out that its tool has a default for; a run would pass the tool nothing."""
        data = self.node["data"]
        filled = {
            place: {**{name: {"type": "constant", "value": value} for name, value in values.items()}, **written}
            for place, values in defaults.items()
            if place not in self.untouched and isinstance(written := data.get(place, {}), Mapping)
        }
        return {**self.node, "data": {**data, **filled}}


@dataclass(frozen=True)
class StepEdit:
    """A step as it was sent beside its saved version, if it has one.

    ``moved`` when it runs in another container than before; it then keeps neither its place nor the marks of where it
    was. ``saved_key`` is the API key the saved step holds.
    """

    written: Node
    saved: JsonMapping | None = None
    moved: bool = False
    saved_key: TypedKey | None = None

    def prepare(self, schema: StepSchema) -> PreparedStep:
        """The step with everything it leaves out, except a tool's own defaults."""
        if self.saved is not None and not self.moved and self._is_as_shown(self.saved, schema):
            return PreparedStep(copy.deepcopy(dict(self.saved)))
        kept = self._kept_settings(schema)
        if is_canvas_note(self._wrapper):
            return PreparedStep({**self._wrapper, "data": {**(kept or {}), **self._data}})
        if kept is None:
            data, untouched = schema.filled_as_new(with_blank_key(self._data)), dict[str, object]()
        else:
            written = with_blank_key({**kept, **schema.current_shape(self._data)})
            # A setting still as shown stays as it is: filling inside it would hide that the save must keep its secrets.
            untouched = {key: value for key, value in kept.items() if same_value(written[key], value)}
            data = {**schema.filled(written), **untouched}
        canvas_type = START_CANVAS_TYPES.get(str(data.get("type", "")), CANVAS_TYPE)
        return PreparedStep(
            {"type": canvas_type, **self._wrapper, "data": data},
            data.get("type") == BuiltinNodeTypes.TOOL and data.get("tool_node_version") == TOOL_NODE_VERSION,
            frozenset(untouched),
        )

    @cached_property
    def _data(self) -> dict[str, Any]:
        """What the editor wrote, in the form a folder shows, with the type a step has when it does not say it."""
        shown = {} if self.saved is None else self.saved["data"]
        data = with_settings_once(without_saved_key(self.written["data"], self.saved_key, shown=shown), shown)
        return {**{key: value for key, value in shown.items() if key == "type"}, **data}

    @cached_property
    def _wrapper(self) -> Node:
        """The step around its settings."""
        dropped = {"data", "parentId", "position", "positionAbsolute"} if self.moved else {"data"}
        saved = {key: copy.deepcopy(value) for key, value in (self.saved or {}).items() if key not in dropped}
        return {**saved, **self.written}

    def _is_as_shown(self, saved: JsonMapping, schema: StepSchema) -> bool:
        known = schema.current_shape(saved["data"])
        data = with_blank_key({**known, **schema.current_shape(self._data)})
        return same_value({**self._wrapper, "data": data}, {**saved, "data": with_blank_key(known)})

    def _kept_settings(self, schema: StepSchema) -> dict[str, Any] | None:
        """The saved settings that count where the step leaves them out; None for a new step or another kind of one."""
        if self.saved is None or self._says_another(CONFIGURATION, CONFIGURATION):
            return None
        saved = self.saved["data"]
        is_tool = saved.get("type") == BuiltinNodeTypes.TOOL
        dropped = {
            *(WHERE_IT_RUNS if self.moved else ()),
            *(_ABOUT_THE_TOOL if is_tool and self._says_another(_TOOL_KEYS) else ()),
            *(_ABOUT_THE_PROVIDER | schema.account_keys if is_tool and self._says_another(_PROVIDER_KEYS) else ()),
        }
        return {key: copy.deepcopy(value) for key, value in schema.current_shape(saved).items() if key not in dropped}

    def _says_another(self, keys: Iterable[str], unsaid: Mapping[str, str] | None = None) -> bool:
        """Whether the step says something else than saved about any of ``keys``; leaving one out says the same."""
        saved, default = (self.saved or {}).get("data", {}), unsaid or {}
        return any(key in self._data and self._data[key] != saved.get(key, default.get(key)) for key in keys)
