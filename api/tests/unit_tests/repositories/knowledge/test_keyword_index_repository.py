from __future__ import annotations

from sqlalchemy import Table, create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from models.base import TypeBase
from models.dataset import DatasetKeywordIndex
from repositories.knowledge.keyword_index_repository import (
    backfill_keyword_index_from_legacy_table,
    delete_keyword_index_by_dataset,
    delete_keyword_index_by_node_ids,
    has_keyword_index_rows,
    insert_keyword_index_rows,
    node_exists_in_keyword_index,
    search_keyword_index,
)


def _make_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    tables = [t for t in (DatasetKeywordIndex.__table__,) if isinstance(t, Table)]
    TypeBase.metadata.create_all(engine, tables=tables)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_insert_and_deduplicate_keyword_index_rows() -> None:
    with _make_session() as session:
        assert has_keyword_index_rows(session, dataset_id="ds-1") is False

        inserted = insert_keyword_index_rows(
            session,
            dataset_id="ds-1",
            node_keywords={
                "node-1": ["alpha", "alpha", "  ", "beta"],
                "node-2": ["beta", "gamma"],
                "": ["ignored"],
            },
        )
        assert inserted == 4
        assert has_keyword_index_rows(session, dataset_id="ds-1") is True
        assert node_exists_in_keyword_index(session, dataset_id="ds-1", node_id="node-1") is True
        assert node_exists_in_keyword_index(session, dataset_id="ds-1", node_id="node-3") is False

        # Re-inserting existing pairs is idempotent
        inserted_again = insert_keyword_index_rows(
            session,
            dataset_id="ds-1",
            node_keywords={"node-1": ["alpha", "delta"]},
        )
        assert inserted_again == 1


def test_search_keyword_index_filters_keywords_and_candidates() -> None:
    with _make_session() as session:
        insert_keyword_index_rows(
            session,
            dataset_id="ds-1",
            node_keywords={
                "node-1": ["python", "rag"],
                "node-2": ["python", "sql"],
                "node-3": ["rust"],
            },
        )
        insert_keyword_index_rows(
            session,
            dataset_id="ds-2",
            node_keywords={"node-other": ["python"]},
        )

        postings = search_keyword_index(session, dataset_id="ds-1", keywords=["python", "rust"])
        assert postings == {"python": {"node-1", "node-2"}, "rust": {"node-3"}}

        filtered = search_keyword_index(
            session,
            dataset_id="ds-1",
            keywords=["python", "rust"],
            candidate_ids={"node-2"},
        )
        assert filtered == {"python": {"node-2"}}
        assert search_keyword_index(session, dataset_id="ds-1", keywords=[]) == {}
        assert search_keyword_index(session, dataset_id="ds-1", keywords=["python"], candidate_ids=set()) == {}


def test_delete_keyword_index_by_node_ids_and_dataset() -> None:
    with _make_session() as session:
        insert_keyword_index_rows(
            session,
            dataset_id="ds-1",
            node_keywords={"node-1": ["a", "b"], "node-2": ["b", "c"]},
        )
        insert_keyword_index_rows(
            session,
            dataset_id="ds-2",
            node_keywords={"node-1": ["a"]},
        )

        deleted = delete_keyword_index_by_node_ids(session, dataset_id="ds-1", node_ids=["node-1", "missing"])
        assert deleted == 2
        assert node_exists_in_keyword_index(session, dataset_id="ds-1", node_id="node-1") is False
        assert node_exists_in_keyword_index(session, dataset_id="ds-1", node_id="node-2") is True
        assert node_exists_in_keyword_index(session, dataset_id="ds-2", node_id="node-1") is True

        assert delete_keyword_index_by_node_ids(session, dataset_id="ds-1", node_ids=[]) == 0

        dataset_deleted = delete_keyword_index_by_dataset(session, dataset_id="ds-1")
        assert dataset_deleted == 2
        assert has_keyword_index_rows(session, dataset_id="ds-1") is False
        assert has_keyword_index_rows(session, dataset_id="ds-2") is True


def test_backfill_keyword_index_from_legacy_table() -> None:
    with _make_session() as session:
        count = backfill_keyword_index_from_legacy_table(
            session,
            dataset_id="ds-1",
            legacy_table={"alpha": ["node-1", "node-2"], "beta": {"node-2"}},
        )
        assert count == 3
        rows = session.scalars(select(DatasetKeywordIndex).where(DatasetKeywordIndex.dataset_id == "ds-1")).all()
        assert len(rows) == 3
        assert backfill_keyword_index_from_legacy_table(session, dataset_id="ds-1", legacy_table={}) == 0
