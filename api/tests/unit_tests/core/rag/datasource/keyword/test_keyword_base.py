from typing import override

import pytest
from sqlalchemy.orm import Session

from core.rag.datasource.keyword.keyword_base import BaseKeyword
from core.rag.models.document import Document
from models import Dataset
from tests.helpers.unit.model_factories import make_dataset


def _dataset() -> Dataset:
    return make_dataset()


class _KeywordForHelpers(BaseKeyword):
    def __init__(self, dataset: Dataset, existing_ids: set[str] | None = None) -> None:
        super().__init__(dataset)
        self._existing_ids = existing_ids or set()

    @override
    def create(self, texts: list[Document], session: Session, **kwargs: object) -> BaseKeyword:
        return self

    @override
    def add_texts(self, texts: list[Document], session: Session, **kwargs: object) -> None:
        return None

    @override
    def text_exists(self, id: str, *, session: Session) -> bool:
        return id in self._existing_ids

    @override
    def delete_by_ids(self, ids: list[str], session: Session, **kwargs: object) -> None:
        return None

    @override
    def delete(self, *, session: Session) -> None:
        return None

    @override
    def search(self, query: str, *, session: Session, **kwargs: object) -> list[Document]:
        return []


def test_abstract_methods_raise_not_implemented(unbound_session: Session) -> None:
    keyword = _KeywordForHelpers(_dataset())
    session = unbound_session

    with pytest.raises(NotImplementedError):
        BaseKeyword.create(keyword, [], session)

    with pytest.raises(NotImplementedError):
        BaseKeyword.add_texts(keyword, [], session)

    with pytest.raises(NotImplementedError):
        BaseKeyword.text_exists(keyword, "doc-1", session=session)

    with pytest.raises(NotImplementedError):
        BaseKeyword.delete_by_ids(keyword, ["doc-1"], session)

    with pytest.raises(NotImplementedError):
        BaseKeyword.delete(keyword, session=session)

    with pytest.raises(NotImplementedError):
        BaseKeyword.search(keyword, "query", session=session)


def test_filter_duplicate_texts_removes_existing_doc_ids(unbound_session: Session) -> None:
    """Given valid documents with existing and new IDs, remove only existing IDs."""
    keyword = _KeywordForHelpers(_dataset(), existing_ids={"duplicate"})
    texts = [
        Document(page_content="keep", metadata={"doc_id": "keep"}),
        Document(page_content="duplicate", metadata={"doc_id": "duplicate"}),
    ]

    filtered = keyword._filter_duplicate_texts(texts, session=unbound_session)

    assert [text.metadata["doc_id"] for text in filtered if text.metadata] == ["keep"]


def test_get_uuids_returns_only_docs_with_metadata() -> None:
    """Given valid documents with metadata, return their document IDs."""
    keyword = _KeywordForHelpers(_dataset())
    texts = [
        Document(page_content="doc-1", metadata={"doc_id": "doc-1"}),
        Document(page_content="doc-2", metadata={"doc_id": "doc-2"}),
    ]

    assert keyword._get_uuids(texts) == ["doc-1", "doc-2"]
