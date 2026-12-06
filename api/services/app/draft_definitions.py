"""Use cases that edit the variable definitions of an app's draft workflow."""

from collections.abc import Sequence

from machinery.context import RequestContext
from models.model import AppMode
from services.app.console_service import ConsoleAppNotFoundError
from services.app.draft_definition_contracts import (
    AppDraftDefinitionStore,
    DraftDefinitionApps,
    DraftDefinitionTarget,
    VariableDefinition,
)

_CONVERSATION_VARIABLE_MODES = frozenset({AppMode.ADVANCED_CHAT})
_ENVIRONMENT_VARIABLE_MODES = frozenset({AppMode.ADVANCED_CHAT, AppMode.WORKFLOW})


class AppDraftDefinitions:
    """Entry point of the app transport layer for definition edits.

    Only chatflows hold conversation variables; chatflows and workflows hold environment
    variables. An app of another mode is reported as not found.
    """

    def __init__(self, *, apps: DraftDefinitionApps, definitions: AppDraftDefinitionStore) -> None:
        self._apps = apps
        self._definitions = definitions

    def replace_conversation_variables(
        self, context: RequestContext, app_id: str, definitions: Sequence[VariableDefinition]
    ) -> None:
        target = self._target(context, app_id, _CONVERSATION_VARIABLE_MODES)
        self._definitions.replace_conversation_variables(target, definitions)

    def replace_environment_variables(
        self, context: RequestContext, app_id: str, definitions: Sequence[VariableDefinition]
    ) -> None:
        target = self._target(context, app_id, _ENVIRONMENT_VARIABLE_MODES)
        self._definitions.replace_environment_variables(target, definitions)

    def patch_environment_variables(
        self,
        context: RequestContext,
        app_id: str,
        *,
        upserts: Sequence[VariableDefinition],
        deleted_ids: Sequence[str],
    ) -> None:
        target = self._target(context, app_id, _ENVIRONMENT_VARIABLE_MODES)
        self._definitions.patch_environment_variables(target, upserts, deleted_ids)

    def _target(self, context: RequestContext, app_id: str, modes: frozenset[AppMode]) -> DraftDefinitionTarget:
        app = self._apps.get_reference(context, app_id)
        if app.mode not in modes:
            supported = {mode.value for mode in modes}
            raise ConsoleAppNotFoundError(f"App mode is not in the supported list: {supported}")
        return DraftDefinitionTarget(tenant_id=context.active_workspace_id, app_id=app.id, editor_id=context.account_id)
