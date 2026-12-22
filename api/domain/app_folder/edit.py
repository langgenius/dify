"""An edited app folder beside the app it edits.

``current`` is the saved app without what a folder hides. ``shown`` is ``current`` with each reference, such as the
standalone Agent a step uses, as an agent reads it. An edit starts from ``shown`` and ends as something to save, so what
is compared must have the same form.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from domain.app_folder.document import AppFolder
from domain.app_folder.graph import PreparedGraph, kept_settings, prepare_graph
from domain.app_folder.steps import StepSchema
from domain.workflow.http_keys import TypedKey, keys_after


@dataclass(frozen=True, kw_only=True)
class AppEdit:
    """``sent`` has the settings it leaves out and names no account. ``typed_keys`` are the API keys of saved steps."""

    current: AppFolder
    shown: AppFolder
    sent: AppFolder
    typed_keys: Mapping[str, TypedKey]

    def prepare(self, schema: StepSchema) -> PreparedGraph:
        """The steps completed, still without the defaults only their tools know.

        Precondition: the graph of ``sent`` is well formed.
        """
        keys = keys_after(self.typed_keys, shown=self.shown.app, sent=self.sent.app)
        return prepare_graph(self.sent.graph, shown=self.shown.graph, schema=schema, saved_keys=keys)

    def kept_settings(self, completed: AppFolder, schema: StepSchema) -> dict[str, list[str]]:
        """By step, the settings a changed step left out and kept."""
        return kept_settings(self.sent.graph, completed=completed.graph, shown=self.shown.graph, schema=schema)

    def keys_after(self, stored: AppFolder) -> dict[str, TypedKey]:
        """The saved API keys, where each one that would go somewhere else now fits no step.

        ``stored`` is the edited app complete, with references as the app stores them and what its Agents leave out.
        """
        return keys_after(self.typed_keys, shown=self.current.app, sent=stored.app)
