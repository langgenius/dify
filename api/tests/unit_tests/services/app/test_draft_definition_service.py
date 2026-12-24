"""Definition edits of an app draft over in-memory ports."""

from collections.abc import Sequence
from typing import override

import pytest

from machinery.context import RequestContext
from services.app.console_service import ConsoleAppNotFoundError
from services.app.draft_definition_contracts import (
    AppDraftDefinitionStore,
    DraftDefinitionApps,
    DraftDefinitionTarget,
    VariableDefinition,
)
from services.app.draft_definition_service import AppDraftDefinitionService

CONTEXT = RequestContext("request", None, "editor-1", "workspace-1")
TARGET = DraftDefinitionTarget(workspace_id="workspace-1", app_id="app-1", editor_id="editor-1")
DEFINITIONS: list[VariableDefinition] = [{"id": "variable-1", "name": "topic", "value_type": "string", "value": "a"}]


class InMemoryDefinitionApps(DraftDefinitionApps):
    """Apps keyed by workspace and identifier, with the kinds of definition each one holds."""

    def __init__(self, *, conversation: set[tuple[str, str]], environment: set[tuple[str, str]]) -> None:
        self._conversation = conversation
        self._environment = environment

    @override
    def find_conversation_variable_app(self, *, workspace_id: str, app_id: str) -> str:
        return self._find(self._conversation, workspace_id, app_id)

    @override
    def find_environment_variable_app(self, *, workspace_id: str, app_id: str) -> str:
        return self._find(self._environment, workspace_id, app_id)

    @staticmethod
    def _find(apps: set[tuple[str, str]], workspace_id: str, app_id: str) -> str:
        if (workspace_id, app_id) not in apps:
            raise ConsoleAppNotFoundError("App not found.")
        return app_id


class RecordingDefinitions(AppDraftDefinitionStore):
    def __init__(self) -> None:
        self.conversation: list[tuple[DraftDefinitionTarget, Sequence[VariableDefinition]]] = []
        self.environment: list[tuple[DraftDefinitionTarget, Sequence[VariableDefinition]]] = []
        self.patches: list[tuple[DraftDefinitionTarget, Sequence[VariableDefinition], Sequence[str]]] = []

    @override
    def replace_conversation_variables(
        self, target: DraftDefinitionTarget, definitions: Sequence[VariableDefinition]
    ) -> None:
        self.conversation.append((target, definitions))

    @override
    def replace_environment_variables(
        self, target: DraftDefinitionTarget, definitions: Sequence[VariableDefinition]
    ) -> None:
        self.environment.append((target, definitions))

    @override
    def patch_environment_variables(
        self, target: DraftDefinitionTarget, upserts: Sequence[VariableDefinition], deleted_ids: Sequence[str]
    ) -> None:
        self.patches.append((target, upserts, deleted_ids))


def _service(
    *, conversation: bool = True, environment: bool = True
) -> tuple[AppDraftDefinitionService, RecordingDefinitions]:
    app = ("workspace-1", "app-1")
    definitions = RecordingDefinitions()
    apps = InMemoryDefinitionApps(
        conversation={app} if conversation else set(), environment={app} if environment else set()
    )
    return AppDraftDefinitionService(apps=apps, definitions=definitions), definitions


def test_conversation_variables_are_replaced_on_the_editors_app() -> None:
    service, definitions = _service()

    service.replace_conversation_variables(CONTEXT, "app-1", DEFINITIONS)

    assert definitions.conversation == [(TARGET, DEFINITIONS)]


def test_environment_variables_are_replaced_on_the_editors_app() -> None:
    service, definitions = _service()

    service.replace_environment_variables(CONTEXT, "app-1", DEFINITIONS)

    assert definitions.environment == [(TARGET, DEFINITIONS)]


def test_an_environment_patch_carries_upserts_and_deleted_identifiers() -> None:
    service, definitions = _service()

    service.patch_environment_variables(CONTEXT, "app-1", upserts=DEFINITIONS, deleted_ids=["variable-2"])

    assert definitions.patches == [(TARGET, DEFINITIONS, ["variable-2"])]


def test_an_app_that_holds_no_conversation_variables_is_not_found_and_nothing_is_written() -> None:
    service, definitions = _service(conversation=False)

    with pytest.raises(ConsoleAppNotFoundError):
        service.replace_conversation_variables(CONTEXT, "app-1", DEFINITIONS)
    assert definitions.conversation == []


def test_an_app_that_holds_no_environment_variables_is_not_found_and_nothing_is_written() -> None:
    service, definitions = _service(environment=False)

    with pytest.raises(ConsoleAppNotFoundError):
        service.replace_environment_variables(CONTEXT, "app-1", DEFINITIONS)
    with pytest.raises(ConsoleAppNotFoundError):
        service.patch_environment_variables(CONTEXT, "app-1", upserts=DEFINITIONS, deleted_ids=[])
    assert definitions.environment == []
    assert definitions.patches == []


def test_an_app_of_another_workspace_is_not_found() -> None:
    service, definitions = _service()

    with pytest.raises(ConsoleAppNotFoundError):
        service.replace_environment_variables(
            RequestContext("request", None, "editor-1", "workspace-2"), "app-1", DEFINITIONS
        )
    assert definitions.environment == []
