import sys
import types
from typing import override
from unittest.mock import MagicMock

import pytest
from sqlalchemy.orm import Session

from core.rag.datasource.keyword.keyword_base import BaseKeyword
from core.rag.datasource.keyword.keyword_factory import Keyword
from core.rag.datasource.keyword.keyword_type import KeyWordType
from core.rag.models.document import Document
from models.dataset import Dataset
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_dataset


def test_get_keyword_factory_returns_jieba_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_module = types.ModuleType("core.rag.datasource.keyword.jieba.jieba")

    class FakeJieba:
        pass

    vars(fake_module)["Jieba"] = FakeJieba
    monkeypatch.setitem(sys.modules, "core.rag.datasource.keyword.jieba.jieba", fake_module)

    assert Keyword.get_keyword_factory(KeyWordType.JIEBA) is FakeJieba


def test_get_keyword_factory_raises_for_unsupported_type() -> None:
    with pytest.raises(ValueError, match="Keyword store unsupported is not supported"):
        Keyword.get_keyword_factory("unsupported")


def test_keyword_initialization_uses_configured_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    dataset = Dataset(
        id="dataset-1",
        tenant_id="tenant-1",
        name="Test Dataset",
        description="",
        created_by="account-1",
    )
    fake_processor = MagicMock()

    apply_config_overrides(monkeypatch, KEYWORD_STORE=KeyWordType.JIEBA)
    monkeypatch.setattr(Keyword, "get_keyword_factory", staticmethod(lambda _keyword_type: lambda _: fake_processor))

    keyword = Keyword(dataset)

    assert keyword._keyword_processor is fake_processor


class _RecordingKeyword(BaseKeyword):
    """Record the calls received by the processor selected for a dataset."""

    def __init__(self, dataset: Dataset) -> None:
        """Bind the supplied dataset and start with no recorded calls."""
        super().__init__(dataset)
        self.create_calls: list[tuple[list[Document], Session, dict[str, object]]] = []
        self.add_texts_calls: list[tuple[list[Document], Session, dict[str, object]]] = []
        self.text_exists_calls: list[tuple[str, Session]] = []
        self.delete_by_ids_calls: list[tuple[list[str], Session, dict[str, object]]] = []
        self.delete_calls: list[Session] = []
        self.search_calls: list[tuple[str, Session, dict[str, object]]] = []

    @override
    def create(self, texts: list[Document], session: Session, **kwargs: object) -> BaseKeyword:
        """Record the index creation inputs and return this processor."""
        self.create_calls.append((texts, session, kwargs))
        return self

    @override
    def add_texts(self, texts: list[Document], session: Session, **kwargs: object) -> None:
        """Record the texts, session and indexing options."""
        self.add_texts_calls.append((texts, session, kwargs))

    @override
    def text_exists(self, id: str, *, session: Session) -> bool:
        """Record the lookup and report whether the sample document matches."""
        self.text_exists_calls.append((id, session))
        return id == "doc-1"

    @override
    def delete_by_ids(self, ids: list[str], session: Session, **kwargs: object) -> None:
        """Record the IDs and options passed for deletion."""
        self.delete_by_ids_calls.append((ids, session, kwargs))

    @override
    def delete(self, *, session: Session) -> None:
        """Record the session supplied for deleting the index."""
        self.delete_calls.append(session)

    @override
    def search(self, query: str, *, session: Session, **kwargs: object) -> list[Document]:
        """Record the query inputs and return a fresh sample result."""
        self.search_calls.append((query, session, kwargs))
        return [Document(page_content="matched", metadata={"doc_id": "doc-1"})]

    def custom(self) -> str:
        """Return a known result from a method defined only on the processor."""
        return "ok"


@pytest.fixture
def created_processors(monkeypatch: pytest.MonkeyPatch) -> list[_RecordingKeyword]:
    """Configure the Jieba factory and collect the instances it constructs in this test."""
    from core.rag.datasource.keyword.jieba import jieba as jieba_module

    created: list[_RecordingKeyword] = []

    class RecordingJieba(_RecordingKeyword):
        def __init__(self, dataset: Dataset) -> None:
            """Record this instance after binding the dataset passed by the factory."""
            super().__init__(dataset)
            created.append(self)

    apply_config_overrides(monkeypatch, KEYWORD_STORE=KeyWordType.JIEBA)
    monkeypatch.setattr(jieba_module, "Jieba", RecordingJieba)
    return created


def test_keyword_methods_forward_to_processor(
    created_processors: list[_RecordingKeyword], unbound_session: Session
) -> None:
    """Construct one processor for the caller's dataset and forward each method's inputs and results."""
    dataset = make_dataset()
    keyword = Keyword(dataset)
    assert len(created_processors) == 1
    processor = created_processors[0]
    assert processor.dataset is dataset

    docs = [Document(page_content="doc", metadata={"doc_id": "doc-1"})]
    session = unbound_session
    keyword.create(docs, session, foo="bar")
    keyword.add_texts(docs, session, batch=True, keywords_list=[["kw"]])
    assert keyword.text_exists("doc-1", session=session) is True
    assert keyword.text_exists("missing", session=session) is False
    keyword.delete_by_ids(["doc-1"], session)
    keyword.delete(session=session)
    assert keyword.search("query", session=session, top_k=1) == [
        Document(page_content="matched", metadata={"doc_id": "doc-1"})
    ]

    assert processor.create_calls == [(docs, session, {"foo": "bar"})]
    assert processor.add_texts_calls == [(docs, session, {"batch": True, "keywords_list": [["kw"]]})]
    assert processor.text_exists_calls == [("doc-1", session), ("missing", session)]
    assert processor.delete_by_ids_calls == [(["doc-1"], session, {})]
    assert processor.delete_calls == [session]
    assert processor.search_calls == [("query", session, {"top_k": 1})]


@pytest.mark.usefixtures("created_processors")
def test_keyword_getattr_returns_callable_and_raises_for_invalid_attributes() -> None:
    """Expose a configured processor's extension method and reject its data and missing attributes."""
    keyword = Keyword(make_dataset())

    assert keyword.custom() == "ok"

    with pytest.raises(AttributeError):
        _ = keyword.dataset

    with pytest.raises(AttributeError):
        _ = keyword.missing_method
