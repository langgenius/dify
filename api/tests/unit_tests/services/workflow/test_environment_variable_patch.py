"""Merging a per-identifier patch into the environment variables of a draft."""

import pytest

from graphon.variables import StringVariable
from services.workflow.environment_variable_patch import merge_environment_variable_patch


def _env(variable_id: str, name: str, value: str = "v") -> StringVariable:
    return StringVariable(id=variable_id, name=name, value=value, selector=["env", name])


def test_untouched_variables_keep_their_value_and_order_and_new_ones_are_appended() -> None:
    current = [_env("a", "A"), _env("b", "B"), _env("c", "C")]

    merged = merge_environment_variable_patch(current, [_env("d", "D"), _env("b", "B", "changed")], ["c"])

    assert [(variable.id, variable.value) for variable in merged] == [("a", "v"), ("b", "changed"), ("d", "v")]


def test_deleting_an_unknown_identifier_changes_nothing() -> None:
    current = [_env("a", "A")]

    assert merge_environment_variable_patch(current, [], ["missing"]) == current


def test_a_deleted_name_can_be_reused_by_an_upsert_in_the_same_patch() -> None:
    merged = merge_environment_variable_patch([_env("a", "A")], [_env("b", "A")], ["a"])

    assert [variable.id for variable in merged] == ["b"]


@pytest.mark.parametrize(
    ("upserts", "deleted", "message"),
    [
        ([_env("", "A")], [], "Patched environment variables require an id."),
        ([_env("a", "A"), _env("a", "B")], [], "Duplicate patched environment variable id: a"),
        ([], ["a", "a"], "Deleted environment variable ids must be unique."),
        ([], [""], "Deleted environment variable ids must not be empty."),
        ([_env("a", "A")], ["a"], "Environment variable cannot be upserted and deleted in the same patch: a"),
    ],
    ids=["upsert without id", "duplicate upsert", "duplicate delete", "empty delete", "upsert and delete"],
)
def test_an_ambiguous_patch_is_rejected(upserts: list[StringVariable], deleted: list[str], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        merge_environment_variable_patch([_env("a", "A")], upserts, deleted)


@pytest.mark.parametrize(
    "upsert",
    [_env("new-id", "TAKEN"), _env("other-id", "TAKEN")],
    ids=["new id reuses a name", "rename onto another variable's name"],
)
def test_a_patch_that_leaves_two_variables_with_one_name_is_rejected(upsert: StringVariable) -> None:
    current = [_env("taken-id", "TAKEN"), _env("other-id", "OTHER")]

    with pytest.raises(ValueError, match="Environment variable names must be unique"):
        merge_environment_variable_patch(current, [upsert], [])
