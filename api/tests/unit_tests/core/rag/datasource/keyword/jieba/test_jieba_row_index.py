from __future__ import annotations

import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock

from pytest_mock import MockerFixture
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from core.rag.datasource.keyword.jieba.jieba import Jieba
from core.rag.models.document import Document
from models.dataset import Dataset, DatasetKeywordIndex, DatasetKeywordTable, DocumentSegment
from repositories.knowledge.keyword_index_repository import has_keyword_index_rows, search_keyword_index


def _make_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Dataset.__table__.create(engine)
    DatasetKeywordIndex.__table__.create(engine)
    DatasetKeywordTable.__table__.create(engine)
    DocumentSegment.__table__.create(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def _make_dataset(dataset_id: str = "ds-1", tenant_id: str = "tenant-1") -> Dataset:
    return SimpleNamespace(id=dataset_id, tenant_id=tenant_id, keyword_number=10)  # type: ignore[return-value]


def _patch_lock(mocker: MockerFixture) -> None:
    mocker.patch("core.rag.datasource.keyword.jieba.jieba.redis_client.lock", return_value=nullcontext())


def test_jieba_add_texts_search_exists_and_delete_uses_rows(mocker: MockerFixture) -> None:
    _patch_lock(mocker)
    jieba = Jieba(_make_dataset())

    with _make_session() as session:
        doc1 = Document(page_content="alpha beta", metadata={"doc_id": "node-1"})
        doc2 = Document(page_content="beta gamma", metadata={"doc_id": "node-2"})
        jieba.create([doc1, doc2], session, keywords_list=[["alpha", "beta"], ["beta", "gamma"]])

        assert has_keyword_index_rows(session, dataset_id="ds-1") is True
        assert jieba.text_exists("node-1", session=session) is True
        assert jieba.text_exists("missing", session=session) is False

        seg1 = MagicMock(spec=DocumentSegment)
        seg1.index_node_id = "node-1"
        seg1.index_node_hash = "h1"
        seg1.document_id = "d1"
        seg1.dataset_id = "ds-1"
        seg1.content = "alpha beta"
        session.add(
            DocumentSegment(
                tenant_id="tenant-1",
                dataset_id="ds-1",
                document_id="d1",
                position=1,
                content="alpha beta",
                word_count=2,
                tokens=2,
                index_node_id="node-1",
                index_node_hash="h1",
                created_by="u1",
            )
        )
        session.commit()

        results = jieba.search("alpha", session=session, top_k=4)
        assert len(results) == 1
        assert results[0].metadata["doc_id"] == "node-1"

        jieba.delete_by_ids(["node-1"], session)
        assert jieba.text_exists("node-1", session=session) is False
        assert jieba.text_exists("node-2", session=session) is True

        jieba.delete(session=session)
        assert has_keyword_index_rows(session, dataset_id="ds-1") is False


def test_jieba_add_texts_backfills_legacy_keyword_table(mocker: MockerFixture) -> None:
    _patch_lock(mocker)
    jieba = Jieba(_make_dataset())

    with _make_session() as session:
        legacy_json = json.dumps({"__data__": {"table": {"legacykw": ["legacy-node"]}}})
        session.add(
            DatasetKeywordTable(
                dataset_id="ds-1",
                keyword_table=legacy_json,
                data_source_type="database",
            )
        )
        session.commit()

        mocker.patch.object(
            jieba,
            "_load_current_keyword_table",
            return_value={"__data__": {"table": {"legacykw": {"legacy-node"}}}},
        )

        doc = Document(page_content="newkw", metadata={"doc_id": "new-node"})
        jieba.add_texts([doc], session, keywords_list=[["newkw"]])

        postings = search_keyword_index(session, dataset_id="ds-1", keywords=["legacykw", "newkw"])
        assert postings == {"legacykw": {"legacy-node"}, "newkw": {"new-node"}}
