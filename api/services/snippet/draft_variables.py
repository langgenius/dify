"""Draft-variable use cases of snippets.

A snippet is a reusable group of canvas nodes without a conversation or a run of its own, so
its system and conversation variables are never exposed.
"""

from typing import ClassVar

from domain.workflow.draft_variables import DraftVariableGroup
from services.workflow.draft_variables.owner_use_cases import OwnerDraftVariables


class SnippetDraftVariables(OwnerDraftVariables):
    """Entry point of the snippet transport layer."""

    hidden_groups: ClassVar[frozenset[DraftVariableGroup]] = frozenset(
        {DraftVariableGroup.SYSTEM, DraftVariableGroup.CONVERSATION}
    )
