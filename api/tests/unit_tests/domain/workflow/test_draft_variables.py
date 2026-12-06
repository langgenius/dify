"""Vocabulary of draft-variable groups."""

import pytest

from domain.workflow.draft_variables import DraftVariableGroup


@pytest.mark.parametrize(
    ("node_id", "group"),
    [
        ("sys", DraftVariableGroup.SYSTEM),
        ("conversation", DraftVariableGroup.CONVERSATION),
        ("llm", DraftVariableGroup.NODE),
        ("node", DraftVariableGroup.NODE),
    ],
)
def test_a_node_identifier_belongs_to_its_reserved_group_or_to_the_canvas(
    node_id: str, group: DraftVariableGroup
) -> None:
    assert DraftVariableGroup.of_node_id(node_id) is group


def test_only_reserved_groups_have_a_node_identifier() -> None:
    assert DraftVariableGroup.NODE.reserved_node_id is None
    assert DraftVariableGroup.SYSTEM.reserved_node_id == "sys"
    assert DraftVariableGroup.CONVERSATION.reserved_node_id == "conversation"
