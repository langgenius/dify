"""Contracts for editing the variable definitions stored on an app's draft workflow.

A definition is the description of one conversation or environment variable as the canvas
sends it: identifier, name, value type, value, and description.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

type VariableDefinition = Mapping[str, object]


@dataclass(frozen=True, slots=True)
class DraftDefinitionTarget:
    """The app whose draft is edited, inside the editor's workspace."""

    workspace_id: str
    app_id: str
    editor_id: str


class DraftDefinitionApps(Protocol):
    """Finds the app that holds a kind of variable definition, inside a workspace.

    Only chatflows hold conversation variables; chatflows and workflows hold environment
    variables. Both methods return the app identifier and raise ``ConsoleAppNotFoundError``
    when the app does not exist in the workspace or is of a mode that does not hold that kind.
    """

    def find_conversation_variable_app(self, *, workspace_id: str, app_id: str) -> str: ...

    def find_environment_variable_app(self, *, workspace_id: str, app_id: str) -> str: ...


class AppDraftDefinitionStore(Protocol):
    """Writes definitions to the draft workflow of the target app.

    Every method raises ``AppDraftMissingError`` when the app has no draft workflow and
    ``InvalidVariableDefinitionError`` for definitions that cannot be stored.
    """

    def replace_conversation_variables(
        self, target: DraftDefinitionTarget, definitions: Sequence[VariableDefinition]
    ) -> None: ...

    def replace_environment_variables(
        self, target: DraftDefinitionTarget, definitions: Sequence[VariableDefinition]
    ) -> None: ...

    def patch_environment_variables(
        self, target: DraftDefinitionTarget, upserts: Sequence[VariableDefinition], deleted_ids: Sequence[str]
    ) -> None:
        """Upsert by identifier and delete by identifier; untouched variables keep their value and order."""
        ...
