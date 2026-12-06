"""Records of the draft-variable capability."""

import pytest

from services.workflow.draft_variables.contracts import DraftVariablePatch


@pytest.mark.parametrize(
    ("patch", "empty"),
    [
        (DraftVariablePatch(name=None, value=None), True),
        (DraftVariablePatch(name="renamed", value=None), False),
        (DraftVariablePatch(name=None, value=0), False),
        (DraftVariablePatch(name=None, value=""), False),
    ],
)
def test_a_patch_is_empty_only_when_it_changes_nothing(patch: DraftVariablePatch, empty: bool) -> None:
    assert patch.is_empty is empty
