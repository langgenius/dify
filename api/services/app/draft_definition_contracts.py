"""Contracts for editing the variable definitions stored on an app's draft workflow.

A definition is the description of one conversation or environment variable as the canvas
sends it: identifier, name, value type, value, and description.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from machinery.context import RequestContext
from services.entities.app_entities import AppReference

type VariableDefinition = Mapping[str, object]


class DraftDefinitionRejectedError(Exception):
    """The requested definitions cannot be stored on the draft."""


class AppDraftMissingError(DraftDefinitionRejectedError):
    def __init__(self) -> None:
        super().__init__("No draft workflow found.")


class InvalidVariableDefinitionError(DraftDefinitionRejectedError):
    """A definition is malformed, or a patch is ambiguous or leaves duplicate names."""


@dataclass(frozen=True, slots=True)
class DraftDefinitionTarget:
    """The app whose draft is edited, inside the editor's workspace."""

    tenant_id: str
    app_id: str
    editor_id: str


class DraftDefinitionApps(Protocol):
    """Raises ``ConsoleAppNotFoundError`` when the app is not visible in the caller's workspace."""

    def get_reference(self, context: RequestContext, app_id: str) -> AppReference: ...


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
