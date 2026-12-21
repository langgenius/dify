"""Container integration coverage for the document-enable indexing task."""

from unittest.mock import patch
from uuid import uuid4

from sqlalchemy.orm import Session

from extensions.ext_redis import redis_client
from tasks.add_document_to_index_task import add_document_to_index_task
from tests.e2e_tests.containers.helpers.segment_state import create_graph, create_segment, create_summary


def test_add_document_indexes_completed_segments_and_enables_them(
    db_session_with_containers: Session,
) -> None:
    """Publish the completed segments and restore their disabled summary before clearing the marker."""
    session = db_session_with_containers
    graph = create_graph(session)
    segments = [create_segment(session, graph, position=position, enabled=False) for position in range(1, 4)]
    summary = create_summary(session, graph, segments[0], enabled=False)
    cache_key = f"document_{graph.document.id}_indexing"
    redis_client.set(cache_key, "processing", ex=300)

    with (
        patch("services.knowledge.segments.indexing.Vector") as vector,
        patch("services.knowledge.summaries.adapters.Vector") as summary_vector,
        patch("services.knowledge.summaries.adapters.SummaryVectorGateway.count_tokens", return_value=2),
    ):
        vector.return_value.initial_index_struct = None
        add_document_to_index_task(graph.document.id)

    vector.return_value.create.assert_called_once()
    [chunks] = vector.return_value.create.call_args.args
    session.expire_all()
    assert [chunk.metadata["doc_id"] for chunk in chunks] == [segment.index_node_id for segment in segments]
    assert all(segment.enabled for segment in segments)
    summary_vector.return_value.add_texts.assert_called_once()
    [published] = summary_vector.return_value.add_texts.call_args.args[0]
    assert summary.enabled
    assert summary.summary_index_node_id == published.metadata["doc_id"]
    assert redis_client.exists(cache_key) == 0


def test_add_document_missing_document_is_a_noop() -> None:
    """A missing document must not open a vector backend."""
    with patch("services.knowledge.segments.indexing.Vector") as vector:
        add_document_to_index_task(str(uuid4()))
    vector.assert_not_called()
