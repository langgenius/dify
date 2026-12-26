"""Which standalone Agent an Agent step of an edited app uses.

A folder writes ``agent: {app_id, name}`` where the app stores the Agent's id. ``app_id`` decides and ``name`` is there
to be read. A link nobody touched stays as stored, also to an Agent the caller may not see.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from enum import StrEnum, auto
from typing import Any, Final, Protocol, Self

from domain.app_folder.document import JsonMapping, mapping
from domain.workflow.agent_node import AGENT_NODE_JOB_DSL_KEY, AGENT_PACKAGE_REF_KEY
from libs.uuid_utils import uuid_value

BINDING_KEY: Final = "agent_binding"
_BINDING_TYPE_KEY: Final = "binding_type"
_LINK_TYPE: Final = "roster_agent"
_AGENT_ID_KEY: Final = "agent_id"
_AGENT_KEY: Final = "agent"
_APP_ID_KEY: Final = "app_id"
_NAME_KEY: Final = "name"


class LinkableAgent(Protocol):
    @property
    def agent_id(self) -> str: ...
    @property
    def app_id(self) -> str: ...
    @property
    def name(self) -> str: ...
    @property
    def published(self) -> bool: ...


class LinkProblem(StrEnum):
    # The step also has an Agent of its own.
    TWO_AGENTS = auto()
    # The Agent of a link nobody touched can no longer run.
    LOST = auto()
    UNPUBLISHED = auto()
    UNUSABLE = auto()
    # It has a name but no ``app_id``.
    ONLY_NAMED = auto()
    NOT_CHOSEN = auto()


def linked_agent_id(step_data: JsonMapping) -> str | None:
    """The Agent id of a stored link; None for a step with an Agent of its own or none."""
    binding = mapping(step_data.get(BINDING_KEY))
    agent_id = binding.get(_AGENT_ID_KEY)
    return agent_id if binding.get(_BINDING_TYPE_KEY) == _LINK_TYPE and isinstance(agent_id, str) else None


def with_shown_link(step_data: JsonMapping, agent: LinkableAgent) -> JsonMapping:
    """A step linked to ``agent`` as a folder shows it."""
    shown = {_BINDING_TYPE_KEY: _LINK_TYPE, _AGENT_KEY: {_APP_ID_KEY: agent.app_id, _NAME_KEY: agent.name}}
    return {**step_data, BINDING_KEY: shown}


@dataclass(frozen=True)
class AgentChoice:
    """What an Agent step was sent with, beside the stored link it had, if any, and how the folder showed that."""

    step_data: JsonMapping
    saved_link: JsonMapping | None
    shown: JsonMapping

    @classmethod
    def of(cls, sent: JsonMapping, *, saved: JsonMapping, shown: JsonMapping) -> Self:
        """The choice in the data ``sent`` for a step. ``saved`` and ``shown`` are empty for a new step."""
        link = mapping(saved.get(BINDING_KEY)) if linked_agent_id(saved) is not None else None
        return cls(sent, link, mapping(shown.get(BINDING_KEY)))

    @property
    def kept_agent_id(self) -> str | None:
        """The Agent of the stored link, when the step still has that link."""
        return self.saved_link[_AGENT_ID_KEY] if self.saved_link is not None and self._keeps(self.saved_link) else None

    @property
    def app_id(self) -> str | None:
        """The app id the step newly chose, as the database writes it; None for none and for text that is no id."""
        app_id = self._named.get(_APP_ID_KEY)
        if self._has_its_own or self.kept_agent_id is not None or not isinstance(app_id, str):
            return None
        try:
            return uuid_value(app_id)
        except ValueError:
            return None

    def stored(self, agent: LinkableAgent | None) -> JsonMapping:
        """The step as the app stores it. ``agent`` is the one behind ``app_id``, None when the caller cannot use it."""
        if self._has_its_own:
            return self.step_data
        if self.kept_agent_id is not None:
            return {**self.step_data, BINDING_KEY: self.saved_link}
        if agent is not None:
            return {**self.step_data, BINDING_KEY: {_BINDING_TYPE_KEY: _LINK_TYPE, _AGENT_ID_KEY: agent.agent_id}}
        dropped = (BINDING_KEY, AGENT_NODE_JOB_DSL_KEY)
        return {key: value for key, value in self.step_data.items() if key not in dropped}

    def problem(self, agent: LinkableAgent | None, *, callable_ids: Collection[str]) -> LinkProblem | None:
        """Why the step cannot run with what it chose. ``callable_ids`` are the Agents a step can run now."""
        if self._has_its_own:
            return LinkProblem.TWO_AGENTS if _AGENT_KEY in self._binding else None
        if self.kept_agent_id is not None:
            return None if self.kept_agent_id in callable_ids else LinkProblem.LOST
        if agent is not None:
            return None if agent.published else LinkProblem.UNPUBLISHED
        if self._named.get(_APP_ID_KEY) or self._binding.get(_AGENT_ID_KEY):
            return LinkProblem.UNUSABLE
        return LinkProblem.ONLY_NAMED if self.name else LinkProblem.NOT_CHOSEN

    @property
    def name(self) -> object:
        return self._named.get(_NAME_KEY)

    @property
    def _binding(self) -> Mapping[str, Any]:
        return mapping(self.step_data.get(BINDING_KEY))

    @property
    def _named(self) -> Mapping[str, Any]:
        return mapping(self._binding.get(_AGENT_KEY))

    @property
    def _has_its_own(self) -> bool:
        return AGENT_PACKAGE_REF_KEY in self._binding

    def _keeps(self, link: JsonMapping) -> bool:
        """Whether the step still has its stored ``link``. Leaving a part out changes nothing, and a new name alone is
        another Agent."""
        if self._has_its_own:
            return False
        shown_agent = self.shown.get(_AGENT_KEY)
        if not isinstance(self._binding.get(_AGENT_KEY), Mapping) or not isinstance(shown_agent, Mapping):
            # The stored form itself comes from a folder exported before this Agent was shared with the caller.
            is_stored_form = _AGENT_KEY not in self._binding and self._binding.get(_AGENT_ID_KEY) == link[_AGENT_ID_KEY]
            return self._binding == self.shown or is_stored_form
        if self._named.get(_APP_ID_KEY):
            return self._named[_APP_ID_KEY] == shown_agent[_APP_ID_KEY]
        return bool(self._named) and self.name == shown_agent[_NAME_KEY]
