"""Vocabulary of draft-variable groups and owner kinds."""

import pytest

from domain.workflow.draft_variables import DraftOwnerKind, DraftVariableGroup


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


def test_a_snippet_hides_system_and_conversation_variables() -> None:
    assert DraftOwnerKind.SNIPPET.hidden_groups == {DraftVariableGroup.SYSTEM, DraftVariableGroup.CONVERSATION}
    assert DraftOwnerKind.APP.hidden_groups == frozenset()
    assert DraftOwnerKind.PIPELINE.hidden_groups == frozenset()


def test_only_apps_list_conversation_variables_that_were_never_run() -> None:
    assert DraftOwnerKind.APP.lists_defined_conversation_variables
    assert not DraftOwnerKind.SNIPPET.lists_defined_conversation_variables
    assert not DraftOwnerKind.PIPELINE.lists_defined_conversation_variables


def test_only_a_knowledge_pipeline_reports_stored_number_types() -> None:
    assert DraftOwnerKind.PIPELINE.reports_stored_number_types
    assert not DraftOwnerKind.APP.reports_stored_number_types
    assert not DraftOwnerKind.SNIPPET.reports_stored_number_types
