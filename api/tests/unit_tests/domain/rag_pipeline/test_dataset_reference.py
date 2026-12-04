"""The exported form of knowledge base references must not change: existing documents depend on its bytes."""

import pytest

from domain.rag_pipeline.dataset_reference import export_dataset_reference, restore_dataset_reference

WORKSPACE_ID = "11111111-1111-1111-1111-111111111111"
DATASET_ID = "22222222-2222-2222-2222-222222222222"
# Produced by the implementation this module replaced.
EXPORTED_REFERENCE = "SBcsvtvAKthTeDGMGHNA4hW8NdUuvwkWLTKZsyUc1oS2tIDHEcBWqpWLQvzip0xo"


def test_export_matches_the_established_encoding() -> None:
    assert export_dataset_reference(dataset_id=DATASET_ID, workspace_id=WORKSPACE_ID) == EXPORTED_REFERENCE


def test_restore_reads_a_reference_exported_before_the_rewrite() -> None:
    assert restore_dataset_reference(reference=EXPORTED_REFERENCE, workspace_id=WORKSPACE_ID) == DATASET_ID


@pytest.mark.parametrize(
    "reference",
    [
        pytest.param("not-base64", id="not-base64"),
        pytest.param("AAAA", id="wrong-length"),
        pytest.param(DATASET_ID, id="plain-id"),
        pytest.param(None, id="not-text"),
        pytest.param(["x"], id="list"),
    ],
)
def test_restore_returns_none_for_a_value_this_workspace_did_not_export(reference: object) -> None:
    assert restore_dataset_reference(reference=reference, workspace_id=WORKSPACE_ID) is None


def test_restore_returns_none_in_another_workspace() -> None:
    assert (
        restore_dataset_reference(reference=EXPORTED_REFERENCE, workspace_id="33333333-3333-3333-3333-333333333333")
        is None
    )
