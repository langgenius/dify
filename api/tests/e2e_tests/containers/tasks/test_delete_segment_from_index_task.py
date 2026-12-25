"""Exercise segment cleanup against committed owners and the real index processors."""

from collections.abc import Iterator
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from enums.knowledge import IndexStructureType
from models.dataset import DocumentSegmentSummary
from models.enums import IndexingStatus
from tasks.delete_segment_from_index_task import delete_segment_from_index_task
from tests.e2e_tests.containers.helpers.segment_state import create_graph, create_segment, create_summary


@pytest.fixture
def vector() -> Iterator[MagicMock]:
    """Keep the real processor and repository, and forbid collection deletion on every path."""
    with patch("extensions.application_services.knowledge.Vector") as factory:
        yield factory.return_value
        factory.return_value.delete.assert_not_called()


def test_delete_segment_from_index_task_success(db_session_with_containers: Session, vector: MagicMock) -> None:
    """Use the delivered node IDs after the segment rows are gone and confirm summary removal."""
    session = db_session_with_containers
    graph = create_graph(session)
    segments = [create_segment(session, graph, position=i, enabled=True) for i in range(1, 4)]
    summary = create_summary(session, graph, segments[0], enabled=True)
    node_ids = [segment.index_node_id for segment in segments]
    segment_ids = [segment.id for segment in segments]
    summary_id, summary_node = summary.id, summary.summary_index_node_id
    for segment in segments:
        session.delete(segment)
    session.commit()

    with patch("services.knowledge.summaries.adapters.Vector") as summary_vector:
        delete_segment_from_index_task(node_ids, graph.dataset.id, graph.document.id, segment_ids)

    vector.delete_by_ids.assert_called_once_with(node_ids)
    summary_vector.return_value.delete_by_ids.assert_called_once_with([summary_node])
    session.expire_all()
    assert session.get(DocumentSegmentSummary, summary_id) is None


@pytest.mark.parametrize("missing", ["dataset", "document"])
def test_delete_segment_skips_missing_owner(
    db_session_with_containers: Session, vector: MagicMock, missing: str
) -> None:
    """An unresolvable owner must not authorize vector deletion."""
    graph = create_graph(db_session_with_containers)
    dataset_id = str(uuid4()) if missing == "dataset" else graph.dataset.id
    document_id = str(uuid4()) if missing == "document" else graph.document.id
    delete_segment_from_index_task(["node"], dataset_id, document_id, [])
    vector.delete_by_ids.assert_not_called()


@pytest.mark.parametrize(
    ("enabled", "archived", "status"),
    [
        (False, False, IndexingStatus.COMPLETED),
        (True, True, IndexingStatus.COMPLETED),
        (True, False, IndexingStatus.INDEXING),
    ],
)
def test_delete_segment_uses_delivered_nodes_after_document_state_changes(
    db_session_with_containers: Session,
    vector: MagicMock,
    enabled: bool,
    archived: bool,
    status: IndexingStatus,
) -> None:
    """A later document status change must not strand the deleted segment's nodes."""
    session = db_session_with_containers
    graph = create_graph(session)
    graph.document.enabled = enabled
    graph.document.archived = archived
    graph.document.indexing_status = status
    session.commit()
    node_ids = [str(uuid4()) for _ in range(3)]
    delete_segment_from_index_task(node_ids, graph.dataset.id, graph.document.id, [str(uuid4()) for _ in node_ids])
    vector.delete_by_ids.assert_called_once_with(node_ids)


@pytest.mark.parametrize(
    "doc_form",
    [IndexStructureType.PARAGRAPH_INDEX, IndexStructureType.QA_INDEX, IndexStructureType.PARENT_CHILD_INDEX],
)
def test_delete_segment_cleans_nodes_for_each_document_form(
    db_session_with_containers: Session, vector: MagicMock, doc_form: IndexStructureType
) -> None:
    """Parent-child documents delete precomputed child nodes. Other forms delete the supplied segment nodes."""
    graph = create_graph(db_session_with_containers, doc_form=doc_form)
    node_ids = [str(uuid4()), str(uuid4())]
    child_ids = [str(uuid4())] if doc_form == IndexStructureType.PARENT_CHILD_INDEX else None
    delete_segment_from_index_task(
        node_ids, graph.dataset.id, graph.document.id, [str(uuid4()) for _ in node_ids], child_node_ids=child_ids
    )
    vector.delete_by_ids.assert_called_once_with(child_ids or node_ids)


def test_delete_segment_with_empty_nodes_skips_vector_deletion(
    db_session_with_containers: Session, vector: MagicMock
) -> None:
    """An empty delivery must leave all vectors intact."""
    graph = create_graph(db_session_with_containers)
    delete_segment_from_index_task([], graph.dataset.id, graph.document.id, [])
    vector.delete_by_ids.assert_not_called()


def test_delete_segment_cleans_large_node_batch(db_session_with_containers: Session, vector: MagicMock) -> None:
    """All delivered IDs reach the backend in a multi-segment cleanup."""
    graph = create_graph(db_session_with_containers)
    node_ids = [str(uuid4()) for _ in range(50)]
    delete_segment_from_index_task(node_ids, graph.dataset.id, graph.document.id, [str(uuid4()) for _ in node_ids])
    vector.delete_by_ids.assert_called_once_with(node_ids)
