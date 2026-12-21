"""Container integration coverage for the batch segment-enable task."""

from unittest.mock import patch
from uuid import uuid4

from sqlalchemy.orm import Session

from tasks.enable_segments_to_index_task import enable_segments_to_index_task
from tests.e2e_tests.containers.helpers.segment_state import create_graph, create_segment, create_summary


def test_batch_enable_indexes_only_segments_owned_by_document(
    db_session_with_containers: Session,
) -> None:
    """A mixed delivery restores only the requested document's vectors and summaries."""
    session = db_session_with_containers
    graph = create_graph(session)
    segments = [create_segment(session, graph, position=position, enabled=True) for position in range(1, 4)]
    summary = create_summary(session, graph, segments[0], enabled=False)
    foreign_graph = create_graph(session)
    foreign = create_segment(session, foreign_graph, position=1, enabled=True)
    foreign_summary = create_summary(session, foreign_graph, foreign, enabled=False)

    with (
        patch("services.knowledge.segments.indexing.Vector") as vector,
        patch("services.knowledge.summaries.adapters.Vector") as summary_vector,
        patch("services.knowledge.summaries.adapters.SummaryVectorGateway.count_tokens", return_value=2),
    ):
        vector.return_value.initial_index_struct = None
        enable_segments_to_index_task(
            [*[segment.id for segment in segments], foreign.id],
            graph.dataset.id,
            graph.document.id,
        )

    vector.return_value.create.assert_called_once()
    [chunks] = vector.return_value.create.call_args.args
    session.expire_all()
    assert [chunk.metadata["doc_id"] for chunk in chunks] == [segment.index_node_id for segment in segments]
    summary_vector.return_value.add_texts.assert_called_once()
    [published] = summary_vector.return_value.add_texts.call_args.args[0]
    assert published.metadata["original_chunk_id"] == segments[0].id
    assert summary.enabled
    assert not foreign_summary.enabled


def test_batch_enable_missing_dataset_is_a_noop() -> None:
    """An unknown dataset must not open a vector backend."""
    with patch("services.knowledge.segments.indexing.Vector") as vector:
        enable_segments_to_index_task([str(uuid4())], str(uuid4()), str(uuid4()))
    vector.assert_not_called()
