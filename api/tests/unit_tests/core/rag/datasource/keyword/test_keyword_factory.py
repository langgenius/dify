from collections.abc import Mapping, Sequence
from contextlib import nullcontext
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from core.rag.datasource.keyword.jieba import jieba
from core.rag.datasource.keyword.keyword_factory import Keyword
from core.rag.datasource.keyword.keyword_type import KeyWordType
from core.rag.models.document import Document
from extensions.storage.opendal_storage import OpenDALStorage
from models.dataset import DocumentSegment
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_dataset


def test_unsupported_keyword_store_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="Keyword store unsupported is not supported"):
        Keyword.get_keyword_factory("unsupported")

    apply_config_overrides(monkeypatch, KEYWORD_STORE="configured-store")
    with pytest.raises(ValueError, match="Keyword store configured-store is not supported"):
        Keyword(make_dataset())


@pytest.mark.parametrize("storage_type", ["database", "file"])
def test_keyword_methods_forward_to_processor(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session, tmp_path: Path, storage_type: str
) -> None:
    """Index, rank and delete two uncommitted segments through the wrapper in the caller's session."""
    apply_config_overrides(monkeypatch, KEYWORD_STORE=KeyWordType.JIEBA, KEYWORD_DATA_SOURCE_TYPE=storage_type)
    monkeypatch.setattr(jieba, "storage", OpenDALStorage(scheme="fs", root=str(tmp_path)))
    dataset = make_dataset()
    keyword = Keyword(dataset)
    processor = keyword._keyword_processor
    assert isinstance(processor, jieba.Jieba)
    assert processor.dataset is dataset

    first = Document(page_content="alpha", metadata={"doc_id": "node-1"})
    second = Document(page_content="manual keywords", metadata={"doc_id": "node-2"})
    sqlite_session.add(dataset)
    for position, doc in enumerate((first, second), start=1):
        sqlite_session.add(
            DocumentSegment(
                tenant_id=dataset.tenant_id,
                dataset_id=dataset.id,
                document_id="document-1",
                position=position,
                content=doc.page_content,
                word_count=len(doc.page_content.split()),
                tokens=0,
                created_by=dataset.created_by,
                index_node_id=doc.metadata["doc_id"],
            )
        )
    sqlite_session.flush()

    keyword.create([first], sqlite_session)
    keyword.add_texts([second], sqlite_session, keywords_list=[["alpha", "beta"]])
    assert keyword.text_exists("node-1", session=sqlite_session) is True
    assert keyword.text_exists("missing", session=sqlite_session) is False

    matches = keyword.search("alpha beta", session=sqlite_session, top_k=1)
    assert [(doc.metadata["doc_id"], doc.page_content) for doc in matches] == [("node-2", "manual keywords")]

    keyword.delete_by_ids(["node-2"], sqlite_session)
    assert keyword.text_exists("node-2", session=sqlite_session) is False
    assert keyword.text_exists("node-1", session=sqlite_session) is True
    keyword.delete(session=sqlite_session)
    assert keyword.text_exists("node-1", session=sqlite_session) is False
    assert list(tmp_path.rglob("*.txt")) == []


def test_keyword_getattr_returns_callable_and_raises_for_invalid_attributes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Call Jieba's index update through the wrapper and reject data and missing attributes with AttributeError."""
    apply_config_overrides(monkeypatch, KEYWORD_STORE=KeyWordType.JIEBA)
    keyword = Keyword(make_dataset())
    writes: list[Mapping[str, Sequence[str]]] = []

    def record_write(_storage_type: str, _data: str, keywords: Mapping[str, Sequence[str]]) -> None:
        """Collect the keyword assignments produced by the index update."""
        writes.append(keywords)

    keyword.update_texts(
        [Document(page_content="doc", metadata={"doc_id": "node-1"})],
        read=lambda: ("database", None),
        write=record_write,
        lock=nullcontext(),
        keywords_list=[["alpha"]],
    )
    assert writes == [{"node-1": ["alpha"]}]

    with pytest.raises(AttributeError):
        _ = keyword.dataset

    with pytest.raises(AttributeError):
        _ = keyword.missing_method
