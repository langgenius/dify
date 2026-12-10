"""Use cases that edit the variable definitions of an app's draft workflow."""

from collections.abc import Sequence

from machinery.context import RequestContext
from services.app.draft_definition_contracts import (
    AppDraftDefinitionStore,
    DraftDefinitionApps,
    DraftDefinitionTarget,
    VariableDefinition,
)


class AppDraftDefinitionService:
    """Entry point of the app transport layer for definition edits."""

    def __init__(self, *, apps: DraftDefinitionApps, definitions: AppDraftDefinitionStore) -> None:
        self._apps = apps
        self._definitions = definitions

    def replace_conversation_variables(
        self, context: RequestContext, app_id: str, definitions: Sequence[VariableDefinition]
    ) -> None:
        target = _target(
            context, self._apps.find_conversation_variable_app(workspace_id=context.active_workspace_id, app_id=app_id)
        )
        self._definitions.replace_conversation_variables(target, definitions)

    def replace_environment_variables(
        self, context: RequestContext, app_id: str, definitions: Sequence[VariableDefinition]
    ) -> None:
        target = _target(
            context, self._apps.find_environment_variable_app(workspace_id=context.active_workspace_id, app_id=app_id)
        )
        self._definitions.replace_environment_variables(target, definitions)

    def patch_environment_variables(
        self,
        context: RequestContext,
        app_id: str,
        *,
        upserts: Sequence[VariableDefinition],
        deleted_ids: Sequence[str],
    ) -> None:
        target = _target(
            context, self._apps.find_environment_variable_app(workspace_id=context.active_workspace_id, app_id=app_id)
        )
        self._definitions.patch_environment_variables(target, upserts, deleted_ids)


def _target(context: RequestContext, app_id: str) -> DraftDefinitionTarget:
    return DraftDefinitionTarget(workspace_id=context.active_workspace_id, app_id=app_id, editor_id=context.account_id)
