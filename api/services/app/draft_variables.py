"""Draft-variable use cases of chatflow and workflow apps.

The owner reader raises ``ConsoleAppNotFoundError`` for an app outside the workspace or of a
mode without a workflow draft.
"""

from typing import Protocol, override

from domain.workflow.draft_variables import DraftVariableGroup
from machinery.context import RequestContext
from services.workflow.draft_variables.contracts import DraftVariableDetail, DraftVariableScope
from services.workflow.draft_variables.editing import DraftVariableEditing
from services.workflow.draft_variables.owner_use_cases import (
    DraftOwnerReader,
    OwnerDraftVariables,
    require_draft_workflow,
)


class ConversationDefaults(Protocol):
    """Creates a member's missing conversation draft variables from the draft's defined defaults.

    Existing draft values are kept. The write commits before the call returns.
    """

    def prefill(self, scope: DraftVariableScope, *, workflow_id: str) -> None: ...


class AppDraftVariables(OwnerDraftVariables):
    """Entry point of the app transport layer."""

    def __init__(
        self, *, owners: DraftOwnerReader, variables: DraftVariableEditing, conversation_defaults: ConversationDefaults
    ) -> None:
        super().__init__(owners=owners, variables=variables)
        self._conversation_defaults = conversation_defaults

    @override
    def list_conversation(self, context: RequestContext, owner_id: str) -> tuple[DraftVariableDetail, ...]:
        """List conversation variables, first giving every defined variable a draft value.

        The inspector addresses variables by draft identifier, so a defined variable the member
        has not run yet still needs a draft row.
        """
        owner = self._owners.find(context, owner_id)
        workflow_id = require_draft_workflow(owner)
        scope = self._scope(context, owner)
        self._conversation_defaults.prefill(scope, workflow_id=workflow_id)
        return self._variables.list_group(scope, DraftVariableGroup.CONVERSATION)
