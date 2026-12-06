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
