"""Business vocabulary of workflow draft variables.

A draft variable is a value kept for one member and one workflow owner while a draft is
debugged. It belongs to exactly one group: the output of a canvas node, a system variable,
or a conversation variable. System and conversation variables are stored under a reserved
node identifier, which is also the value of their group.
"""

from enum import StrEnum


class DraftVariableGroup(StrEnum):
    NODE = "node"
    SYSTEM = "sys"
    CONVERSATION = "conversation"

    @property
    def reserved_node_id(self) -> str | None:
        """Node identifier that stores this group, or None when the group spans canvas nodes."""
        return None if self is DraftVariableGroup.NODE else self.value

    @classmethod
    def of_node_id(cls, node_id: str) -> "DraftVariableGroup":
        """Group of the variables stored under ``node_id``."""
        reserved = {group.reserved_node_id: group for group in cls if group.reserved_node_id is not None}
        return reserved.get(node_id, cls.NODE)


class DraftOwnerKind(StrEnum):
    """What a draft workflow belongs to."""

    APP = "app"
    SNIPPET = "snippet"
    PIPELINE = "pipeline"

    @property
    def hidden_groups(self) -> frozenset[DraftVariableGroup]:
        """Groups this kind of owner never exposes.

        A snippet is a reusable group of canvas nodes without a conversation or a run of its
        own, so it has neither system nor conversation variables.
        """
        if self is DraftOwnerKind.SNIPPET:
            return frozenset({DraftVariableGroup.SYSTEM, DraftVariableGroup.CONVERSATION})
        return frozenset()

    @property
    def lists_defined_conversation_variables(self) -> bool:
        """Whether every conversation variable defined on the draft is listed, run or not.

        An app's inspector addresses conversation variables by draft identifier, so a defined
        variable the member has not run yet still needs a draft value.
        """
        return self is DraftOwnerKind.APP

    @property
    def reports_stored_number_types(self) -> bool:
        """Whether a numeric environment variable reports its stored type instead of ``number``.

        A knowledge pipeline's editor distinguishes ``integer`` from ``float``; apps and snippets
        show both as ``number``.
        """
        return self is DraftOwnerKind.PIPELINE
