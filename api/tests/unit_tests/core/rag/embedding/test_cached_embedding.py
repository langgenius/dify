"""Tests for :class:`CacheEmbedding`.

The document caches run against SQLite, so hits, misses, cache identity, unique constraint races and rollbacks
execute real SQL. Model providers and Redis are external I/O: providers answer only the inputs a test expects, and
Redis is an in-memory dictionary.

Provider vectors are chosen so that their normalized form is exact: [3, 4] has length 5 and becomes [0.6, 0.8].
[-33, 56] has length 65; its signed, repeating decimals also reveal a lost sign or lost precision.
"""

import base64
import logging
import math
from collections.abc import Callable
from decimal import Decimal
from unittest.mock import Mock

import numpy as np
import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import QueuePool

from core.entities.embedding_type import EmbeddingInputType
from core.rag.embedding.cached_embedding import CacheEmbedding
from graphon.model_runtime.entities.model_entities import ModelPropertyKey
from graphon.model_runtime.entities.text_embedding_entities import EmbeddingResult, EmbeddingUsage
from graphon.model_runtime.errors.invoke import (
    InvokeAuthorizationError,
    InvokeConnectionError,
    InvokeRateLimitError,
)
from libs import helper
from models.dataset import Embedding

PROVIDER = "openai"
MODEL = "text-embedding-ada-002"
TENANT_ID = "tenant-id"
LOGGER = "core.rag.embedding.cached_embedding"
NAN_WARNING = (LOGGER, logging.WARNING, "Normalized embedding is nan: [nan, nan]")


def _text_key(text: str) -> tuple[str, str, str]:
    return PROVIDER, MODEL, CacheEmbedding._document_cache_hash(TENANT_ID, text)


def _file_key(file_id: str) -> tuple[str, str, str]:
    return PROVIDER, MODEL, CacheEmbedding._document_cache_hash(TENANT_ID, file_id, image=True)


def _save_row(session: Session, key: tuple[str, str, str], vector: list[float]) -> None:
    provider_name, model_name, cache_hash = key
    row = Embedding(model_name=model_name, hash=cache_hash, provider_name=provider_name, embedding=b"")
    row.set_embedding(vector)
    session.add(row)
    session.commit()


def _saved_rows(session: Session) -> dict[tuple[str, str, str], list[float]]:
    """Read every cached vector. The table is unique on these key columns, so no row can hide another."""
    rows = session.scalars(select(Embedding).execution_options(populate_existing=True)).all()
    return {(row.provider_name, row.model_name, row.hash): row.get_embedding() for row in rows}


def _assert_no_checked_out_connection(engine: Engine) -> None:
    """Assert that no session or transaction is open on the engine."""
    pool = engine.pool
    assert isinstance(pool, QueuePool)
    assert pool.checkedout() == 0


def _result(*vectors: list[float]) -> EmbeddingResult:
    return EmbeddingResult(
        model=MODEL,
        embeddings=list(vectors),
        usage=EmbeddingUsage(
            tokens=len(vectors),
            total_tokens=len(vectors),
            unit_price=Decimal("0.0001"),
            price_unit=Decimal(1000),
            total_price=Decimal("0.000001"),
            currency="USD",
            latency=0.1,
        ),
    )


def _build_model_instance(provider: str = PROVIDER, model: str = MODEL, tenant_id: str = TENANT_ID) -> Mock:
    """Build a model that rejects every provider call until a test serves vectors."""
    instance = Mock()
    instance.provider_model_bundle.configuration.tenant_id = tenant_id
    instance.model_name = model
    instance.provider = provider
    instance.credentials = {"api_key": "test-key"}
    schema = Mock(model_properties={ModelPropertyKey.MAX_CHUNKS: 10})
    instance.model_type_instance.get_model_schema.return_value = schema
    instance.invoke_text_embedding.side_effect = AssertionError("unexpected text provider call")
    instance.invoke_multimodal_embedding.side_effect = AssertionError("unexpected multimodal provider call")
    return instance


def _serve_texts(model_instance: Mock, vectors: dict[str, list[float]]) -> None:
    """Return the vector of each document text once. A repeated or other text, or another input type, fails."""
    pending = dict(vectors)

    def invoke_text_embedding(*, texts: list[str], input_type: EmbeddingInputType) -> EmbeddingResult:
        assert input_type == EmbeddingInputType.DOCUMENT
        return _result(*(pending.pop(text) for text in texts))

    model_instance.invoke_text_embedding.side_effect = invoke_text_embedding


def _serve_files(model_instance: Mock, documents: list[dict[str, str]], vectors: list[list[float]]) -> None:
    """Return the vector at the position of each document once. A repeated or other document fails."""
    pending = list(documents)

    def invoke_multimodal_embedding(
        *, multimodel_documents: list[dict[str, str]], input_type: EmbeddingInputType
    ) -> EmbeddingResult:
        assert input_type == EmbeddingInputType.DOCUMENT
        for document in multimodel_documents:
            pending.remove(document)
        return _result(*(vectors[documents.index(document)] for document in multimodel_documents))

    model_instance.invoke_multimodal_embedding.side_effect = invoke_multimodal_embedding


def _serve_query(model_instance: Mock, query: str, vector: list[float]) -> None:
    """Answer one provider call for exactly this query. Any further call fails."""
    results = [_result(vector)]

    def invoke_text_embedding(*, texts: list[str], input_type: EmbeddingInputType) -> EmbeddingResult:
        assert texts == [query]
        assert input_type == EmbeddingInputType.QUERY
        return results.pop()

    model_instance.invoke_text_embedding.side_effect = invoke_text_embedding


def _serve_file_query(model_instance: Mock, document: dict[str, str], vector: list[float]) -> None:
    """Answer one provider call for exactly this document. Any further call fails."""
    results = [_result(vector)]

    def invoke_multimodal_embedding(
        *, multimodel_documents: list[dict[str, str]], input_type: EmbeddingInputType
    ) -> EmbeddingResult:
        assert multimodel_documents == [document]
        assert input_type == EmbeddingInputType.QUERY
        return results.pop()

    model_instance.invoke_multimodal_embedding.side_effect = invoke_multimodal_embedding


def _batch_vector(index: int, position: int, batch_size: int) -> list[float]:
    """Return a vector that identifies an input, its place in the provider call and the size of that call."""
    return [index + 1.0, position + 1.0, float(batch_size)]


def _expected_batch_vectors(batch_sizes: list[int]) -> list[list[float]]:
    """Return the normalized vectors when the inputs are sent in order in calls of exactly these sizes."""
    expected: list[list[float]] = []
    for batch_size in batch_sizes:
        for position in range(batch_size):
            vector = np.array(_batch_vector(len(expected), position, batch_size))
            expected.append((vector / np.linalg.norm(vector)).tolist())
    return expected


def _redis_value(vector: list[float]) -> bytes:
    return base64.b64encode(np.array(vector, dtype=float).tobytes())


class _QueryCache:
    """In-memory version of the Redis commands used by the query caches. Like Redis, it returns bytes."""

    def __init__(self) -> None:
        self.entries: dict[str, tuple[bytes, int]] = {}
        self.write_error: Exception | None = None

    def get(self, name: str) -> bytes | None:
        entry = self.entries.get(name)
        return entry[0] if entry else None

    def expire(self, name: str, time: int) -> None:
        value, _ = self.entries[name]
        self.entries[name] = (value, time)

    def setex(self, name: str, time: int, value: str) -> None:
        if self.write_error:
            raise self.write_error
        self.entries[name] = (value.encode(), time)


@pytest.fixture
def model_instance() -> Mock:
    return _build_model_instance()


@pytest.fixture
def query_cache(monkeypatch: pytest.MonkeyPatch) -> _QueryCache:
    cache = _QueryCache()
    monkeypatch.setattr("core.rag.embedding.cached_embedding.redis_client", cache)
    return cache


# Workspaces can share a provider and model name even when the underlying vector spaces differ.
_WORKSPACE_VECTORS = (
    ("workspace-a", [1.0, 0.0], [0.0, 1.0]),
    ("workspace-b", [0.0, 1.0], [1.0, 0.0]),
    ("workspace-c", [0.0, 0.0, 1.0], [0.0, 1.0, 0.0]),
)


def test_document_cache_isolates_workspaces_and_modalities(sqlite_session: Session) -> None:
    """Identical text and file IDs must hit only their own workspace and modality on a second read."""
    text = "shared-input"
    image = {"file_id": text}
    caches = []
    for tenant_id, text_vector, image_vector in _WORKSPACE_VECTORS:
        instance = _build_model_instance(tenant_id=tenant_id)
        _serve_texts(instance, {text: text_vector})
        _serve_files(instance, [image], [image_vector])
        caches.append((CacheEmbedding(instance), text_vector, image_vector))

    # Each provider serves its input once. Revisit A after B and C populated their caches.
    for _ in range(2):
        for cache, text_vector, image_vector in caches:
            assert cache.embed_documents([text]) == [text_vector]
            assert cache.embed_multimodal_documents([image]) == [image_vector]
    assert len(_saved_rows(sqlite_session)) == 2 * len(caches)


def test_query_cache_isolates_workspaces_and_modalities(query_cache: _QueryCache) -> None:
    """An image ID matching the text hash must not reuse the text vector, even within one workspace."""
    text = "shared query"
    image = {"file_id": helper.generate_text_hash(text)}
    caches = []
    for tenant_id, text_vector, image_vector in _WORKSPACE_VECTORS:
        instance = _build_model_instance(tenant_id=tenant_id)
        _serve_query(instance, text, text_vector)
        _serve_file_query(instance, image, image_vector)
        caches.append((CacheEmbedding(instance), text_vector, image_vector))

    for _ in range(2):
        for cache, text_vector, image_vector in caches:
            assert cache.embed_query(text) == text_vector
            assert cache.embed_multimodal_query(image) == image_vector
    assert len(query_cache.entries) == 2 * len(caches)


def test_unscoped_document_rows_are_not_adopted_by_a_workspace(sqlite_session: Session, model_instance: Mock) -> None:
    """Ignore legacy text and image rows whose original workspace is unknown."""
    text = "old document"
    image = {"file_id": "old-image"}
    legacy_keys = [(PROVIDER, MODEL, helper.generate_text_hash(text)), (PROVIDER, MODEL, image["file_id"])]
    for key in legacy_keys:
        _save_row(sqlite_session, key, [-1.0, 0.0])
    _serve_texts(model_instance, {text: [1.0, 0.0]})
    _serve_files(model_instance, [image], [[0.0, 1.0]])
    cache = CacheEmbedding(model_instance)

    assert cache.embed_documents([text]) == [[1.0, 0.0]]
    assert cache.embed_multimodal_documents([image]) == [[0.0, 1.0]]
    rows = _saved_rows(sqlite_session)
    assert len(rows) == 4
    assert all(rows[key] == [-1.0, 0.0] for key in legacy_keys)


def test_unscoped_query_entries_are_not_adopted_by_a_workspace(query_cache: _QueryCache, model_instance: Mock) -> None:
    """Ignore legacy query entries without refreshing their TTL or overwriting their contents."""
    text = "old query"
    image = {"file_id": "old-image"}
    legacy_keys = [f"{PROVIDER}_{MODEL}_{helper.generate_text_hash(text)}", f"{PROVIDER}_{MODEL}_old-image"]
    legacy = (_redis_value([-1.0, 0.0]), 30)
    for key in legacy_keys:
        query_cache.entries[key] = legacy
    _serve_query(model_instance, text, [1.0, 0.0])
    _serve_file_query(model_instance, image, [0.0, 1.0])
    cache = CacheEmbedding(model_instance)

    assert cache.embed_query(text) == [1.0, 0.0]
    assert cache.embed_multimodal_query(image) == [0.0, 1.0]
    assert all(query_cache.entries[key] == legacy for key in legacy_keys)


class TestEmbedDocuments:
    def test_cache_miss_normalizes_and_persists(self, sqlite_session: Session, model_instance: Mock) -> None:
        _serve_texts(model_instance, {"new text": [-33.0, 56.0]})

        result = CacheEmbedding(model_instance).embed_documents(["new text"])

        assert result == [[-33 / 65, 56 / 65]]
        assert _saved_rows(sqlite_session) == {_text_key("new text"): [-33 / 65, 56 / 65]}

    def test_model_call_holds_no_database_connection(
        self, sqlite_session: Session, sqlite_engine: Engine, model_instance: Mock
    ) -> None:
        def invoke_text_embedding(*, texts: list[str], input_type: EmbeddingInputType) -> EmbeddingResult:
            assert texts == ["first", "second"]
            assert input_type == EmbeddingInputType.DOCUMENT
            _assert_no_checked_out_connection(sqlite_engine)
            return _result([3.0, 4.0], [4.0, 3.0])

        model_instance.invoke_text_embedding.side_effect = invoke_text_embedding

        result = CacheEmbedding(model_instance).embed_documents(["first", "second"])

        assert result == [[0.6, 0.8], [0.8, 0.6]]
        assert _saved_rows(sqlite_session) == {_text_key("first"): [0.6, 0.8], _text_key("second"): [0.8, 0.6]}

    def test_cache_hit_uses_persisted_vector(self, sqlite_session: Session, model_instance: Mock) -> None:
        _save_row(sqlite_session, _text_key("cached"), [-0.123456789, 0.987654321])

        result = CacheEmbedding(model_instance).embed_documents(["cached"])

        assert result == [[-0.123456789, 0.987654321]]
        assert _saved_rows(sqlite_session) == {_text_key("cached"): [-0.123456789, 0.987654321]}

    def test_partial_hit_preserves_input_order(self, sqlite_session: Session, model_instance: Mock) -> None:
        _save_row(sqlite_session, _text_key("cached one"), [-0.123456789, 0.987654321])
        _save_row(sqlite_session, _text_key("cached two"), [0.987654321, -0.123456789])
        _serve_texts(model_instance, {"new one": [3.0, 4.0], "new two": [4.0, 3.0]})

        result = CacheEmbedding(model_instance).embed_documents(["cached one", "new one", "cached two", "new two"])

        assert result == [[-0.123456789, 0.987654321], [0.6, 0.8], [0.987654321, -0.123456789], [0.8, 0.6]]
        assert _saved_rows(sqlite_session) == {
            _text_key("cached one"): [-0.123456789, 0.987654321],
            _text_key("cached two"): [0.987654321, -0.123456789],
            _text_key("new one"): [0.6, 0.8],
            _text_key("new two"): [0.8, 0.6],
        }

    def test_large_batch_respects_model_chunk_limit(self, sqlite_session: Session, model_instance: Mock) -> None:
        texts = [f"text-{index}" for index in range(25)]
        all_texts = tuple(texts)
        pending = list(texts)

        def invoke_text_embedding(*, texts: list[str], input_type: EmbeddingInputType) -> EmbeddingResult:
            assert input_type == EmbeddingInputType.DOCUMENT
            for text in texts:
                pending.remove(text)
            return _result(
                *(_batch_vector(all_texts.index(text), position, len(texts)) for position, text in enumerate(texts))
            )

        model_instance.invoke_text_embedding.side_effect = invoke_text_embedding

        result = CacheEmbedding(model_instance).embed_documents(texts)

        vectors = _expected_batch_vectors([10, 10, 5])
        assert result == vectors
        assert _saved_rows(sqlite_session) == {
            _text_key(text): vector for text, vector in zip(texts, vectors, strict=True)
        }

    @pytest.mark.parametrize(
        "provider_error",
        [InvokeConnectionError("offline"), InvokeRateLimitError("limited"), InvokeAuthorizationError("denied")],
    )
    def test_provider_error_is_propagated_and_caches_nothing(
        self, sqlite_session: Session, sqlite_engine: Engine, model_instance: Mock, provider_error: Exception
    ) -> None:
        model_instance.invoke_text_embedding.side_effect = provider_error

        with pytest.raises(type(provider_error)) as exc_info:
            CacheEmbedding(model_instance).embed_documents(["failure"])

        assert exc_info.value is provider_error
        _assert_no_checked_out_connection(sqlite_engine)
        assert _saved_rows(sqlite_session) == {}

    def test_integrity_race_rolls_back_without_losing_result(
        self, sqlite_session: Session, sqlite_engine: Engine, model_instance: Mock
    ) -> None:
        def save_same_text_elsewhere(*, texts: list[str], input_type: EmbeddingInputType) -> EmbeddingResult:
            assert texts == ["racing insert"]
            assert input_type == EmbeddingInputType.DOCUMENT
            _save_row(sqlite_session, _text_key("racing insert"), [1.0, 0.0])
            return _result([3.0, 4.0])

        model_instance.invoke_text_embedding.side_effect = save_same_text_elsewhere

        result = CacheEmbedding(model_instance).embed_documents(["racing insert"])

        assert result == [[0.6, 0.8]]
        _assert_no_checked_out_connection(sqlite_engine)
        assert _saved_rows(sqlite_session) == {_text_key("racing insert"): [1.0, 0.0]}

    def test_nan_vector_is_skipped_and_logged(
        self, sqlite_session: Session, model_instance: Mock, caplog: pytest.LogCaptureFixture
    ) -> None:
        _serve_texts(model_instance, {"invalid": [math.nan, 1.0]})

        with caplog.at_level(logging.WARNING, logger=LOGGER):
            result = CacheEmbedding(model_instance).embed_documents(["invalid"])

        assert result == [None]
        assert caplog.record_tuples == [NAN_WARNING]
        assert _saved_rows(sqlite_session) == {}

    def test_nan_vector_does_not_shift_the_vectors_after_it(
        self, sqlite_session: Session, model_instance: Mock
    ) -> None:
        """A dropped vector must not be handed to the next text in the batch."""
        _serve_texts(model_instance, {"alpha": [3.0, 4.0], "beta": [math.nan, math.nan], "gamma": [4.0, 3.0]})

        result = CacheEmbedding(model_instance).embed_documents(["alpha", "beta", "gamma"])

        assert result == [[0.6, 0.8], None, [0.8, 0.6]]
        assert _saved_rows(sqlite_session) == {_text_key("alpha"): [0.6, 0.8], _text_key("gamma"): [0.8, 0.6]}

    def test_nan_vector_does_not_shift_later_provider_batches(
        self, sqlite_session: Session, model_instance: Mock
    ) -> None:
        """A vector dropped in one provider batch must not shift the next batch.

        MAX_CHUNKS is 10 in the fixture, so 12 texts span two provider calls.
        """
        texts = [f"doc{index:02d}" for index in range(12)]
        vectors: list[list[float]] = np.eye(12).tolist()
        provider_vectors = [*vectors[:5], [math.nan] * 12, *vectors[6:]]
        _serve_texts(model_instance, dict(zip(texts, provider_vectors, strict=True)))

        result = CacheEmbedding(model_instance).embed_documents(texts)

        assert result == [*vectors[:5], None, *vectors[6:]]
        assert _saved_rows(sqlite_session) == {
            _text_key(text): vectors[index] for index, text in enumerate(texts) if index != 5
        }

    def test_duplicate_text_is_cached_once(self, sqlite_session: Session, model_instance: Mock) -> None:
        calls: list[list[str]] = []

        def invoke_text_embedding(*, texts: list[str], input_type: EmbeddingInputType) -> EmbeddingResult:
            assert input_type == EmbeddingInputType.DOCUMENT
            assert set(texts) == {"same"}
            assert not calls, "the text must be embedded in one provider call"
            calls.append(texts)
            return _result(*([3.0, 4.0] for _ in texts))

        model_instance.invoke_text_embedding.side_effect = invoke_text_embedding

        result = CacheEmbedding(model_instance).embed_documents(["same", "same"])

        assert result == [[0.6, 0.8], [0.6, 0.8]]
        assert _saved_rows(sqlite_session) == {_text_key("same"): [0.6, 0.8]}

    @pytest.mark.parametrize(
        ("other_provider", "other_model"),
        [("other-provider", MODEL), (PROVIDER, "other-model")],
        ids=["provider", "model"],
    )
    def test_provider_and_model_are_part_of_cache_identity(
        self, sqlite_session: Session, model_instance: Mock, other_provider: str, other_model: str
    ) -> None:
        other_instance = _build_model_instance(other_provider, other_model)
        _serve_texts(model_instance, {"same text": [3.0, 4.0]})
        _serve_texts(other_instance, {"same text": [4.0, 3.0]})

        result = CacheEmbedding(model_instance).embed_documents(["same text"])
        other_result = CacheEmbedding(other_instance).embed_documents(["same text"])

        assert result == [[0.6, 0.8]]
        assert other_result == [[0.8, 0.6]]
        assert _saved_rows(sqlite_session) == {
            _text_key("same text"): [0.6, 0.8],
            (other_provider, other_model, CacheEmbedding._document_cache_hash(TENANT_ID, "same text")): [0.8, 0.6],
        }

    def test_empty_input_does_not_touch_provider(self, model_instance: Mock) -> None:
        assert CacheEmbedding(model_instance).embed_documents([]) == []


class TestEmbedMultimodalDocuments:
    def test_miss_normalizes_and_persists_and_hit_reuses(self, sqlite_session: Session, model_instance: Mock) -> None:
        document = {"file_id": "file-1", "content": "test content"}
        _serve_files(model_instance, [document], [[0.0, -33.0, 0.0, 56.0]])
        cache = CacheEmbedding(model_instance)

        generated = cache.embed_multimodal_documents([document])
        model_instance.invoke_multimodal_embedding.side_effect = AssertionError("the saved vector must be reused")
        cached = cache.embed_multimodal_documents([document])

        vector = [0.0, -33 / 65, 0.0, 56 / 65]
        assert generated == [vector]
        assert cached == [vector]
        assert _saved_rows(sqlite_session) == {_file_key("file-1"): vector}

    def test_cache_hit_uses_persisted_vector(self, sqlite_session: Session, model_instance: Mock) -> None:
        _save_row(sqlite_session, _file_key("file-1"), [-0.123456789, 0.987654321])

        result = CacheEmbedding(model_instance).embed_multimodal_documents([{"file_id": "file-1"}])

        assert result == [[-0.123456789, 0.987654321]]

    def test_partial_hit_preserves_input_order(self, sqlite_session: Session, model_instance: Mock) -> None:
        _save_row(sqlite_session, _file_key("cached-1"), [-0.123456789, 0.987654321])
        _save_row(sqlite_session, _file_key("cached-2"), [0.987654321, -0.123456789])
        documents = [{"file_id": "cached-1"}, {"file_id": "new-1"}, {"file_id": "cached-2"}, {"file_id": "new-2"}]
        _serve_files(model_instance, [{"file_id": "new-1"}, {"file_id": "new-2"}], [[3.0, 4.0], [4.0, 3.0]])

        result = CacheEmbedding(model_instance).embed_multimodal_documents(documents)

        assert result == [[-0.123456789, 0.987654321], [0.6, 0.8], [0.987654321, -0.123456789], [0.8, 0.6]]
        assert _saved_rows(sqlite_session) == {
            _file_key("cached-1"): [-0.123456789, 0.987654321],
            _file_key("cached-2"): [0.987654321, -0.123456789],
            _file_key("new-1"): [0.6, 0.8],
            _file_key("new-2"): [0.8, 0.6],
        }

    def test_nan_vector_is_logged_and_does_not_shift_the_files_after_it(
        self, sqlite_session: Session, model_instance: Mock, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A dropped multimodal vector must not be handed to the next file."""
        documents = [{"file_id": "alpha"}, {"file_id": "beta"}, {"file_id": "gamma"}]
        _serve_files(model_instance, documents, [[3.0, 4.0], [math.nan, math.nan], [4.0, 3.0]])

        with caplog.at_level(logging.WARNING, logger=LOGGER):
            result = CacheEmbedding(model_instance).embed_multimodal_documents(documents)

        assert result == [[0.6, 0.8], None, [0.8, 0.6]]
        assert caplog.record_tuples == [NAN_WARNING]
        assert _saved_rows(sqlite_session) == {_file_key("alpha"): [0.6, 0.8], _file_key("gamma"): [0.8, 0.6]}

    def test_large_batch_respects_model_chunk_limit(self, sqlite_session: Session, model_instance: Mock) -> None:
        documents = [{"file_id": f"file-{index}"} for index in range(25)]
        pending = list(documents)

        def invoke_multimodal_embedding(
            *, multimodel_documents: list[dict[str, str]], input_type: EmbeddingInputType
        ) -> EmbeddingResult:
            assert input_type == EmbeddingInputType.DOCUMENT
            for document in multimodel_documents:
                pending.remove(document)
            batch_size = len(multimodel_documents)
            return _result(
                *(
                    _batch_vector(documents.index(document), position, batch_size)
                    for position, document in enumerate(multimodel_documents)
                )
            )

        model_instance.invoke_multimodal_embedding.side_effect = invoke_multimodal_embedding

        result = CacheEmbedding(model_instance).embed_multimodal_documents(documents)

        vectors = _expected_batch_vectors([10, 10, 5])
        assert result == vectors
        assert _saved_rows(sqlite_session) == {
            _file_key(document["file_id"]): vector for document, vector in zip(documents, vectors, strict=True)
        }

    def test_provider_error_is_propagated_and_caches_nothing(
        self, sqlite_session: Session, sqlite_engine: Engine, model_instance: Mock
    ) -> None:
        model_instance.invoke_multimodal_embedding.side_effect = RuntimeError("API Error")

        with pytest.raises(RuntimeError, match="API Error"):
            CacheEmbedding(model_instance).embed_multimodal_documents([{"file_id": "file-1"}])

        _assert_no_checked_out_connection(sqlite_engine)
        assert _saved_rows(sqlite_session) == {}

    def test_integrity_race_rolls_back_without_losing_result(
        self, sqlite_session: Session, sqlite_engine: Engine, model_instance: Mock
    ) -> None:
        def save_same_file_elsewhere(
            *, multimodel_documents: list[dict[str, str]], input_type: EmbeddingInputType
        ) -> EmbeddingResult:
            assert multimodel_documents == [{"file_id": "file-1"}]
            assert input_type == EmbeddingInputType.DOCUMENT
            _save_row(sqlite_session, _file_key("file-1"), [1.0, 0.0])
            return _result([3.0, 4.0])

        model_instance.invoke_multimodal_embedding.side_effect = save_same_file_elsewhere

        result = CacheEmbedding(model_instance).embed_multimodal_documents([{"file_id": "file-1"}])

        assert result == [[0.6, 0.8]]
        _assert_no_checked_out_connection(sqlite_engine)
        assert _saved_rows(sqlite_session) == {_file_key("file-1"): [1.0, 0.0]}

    @pytest.mark.parametrize(
        ("other_provider", "other_model"),
        [("other-provider", MODEL), (PROVIDER, "other-model")],
        ids=["provider", "model"],
    )
    def test_provider_and_model_are_part_of_cache_identity(
        self, sqlite_session: Session, model_instance: Mock, other_provider: str, other_model: str
    ) -> None:
        document = {"file_id": "file-1"}
        other_instance = _build_model_instance(other_provider, other_model)
        _serve_files(model_instance, [document], [[3.0, 4.0]])
        _serve_files(other_instance, [document], [[4.0, 3.0]])

        result = CacheEmbedding(model_instance).embed_multimodal_documents([document])
        other_result = CacheEmbedding(other_instance).embed_multimodal_documents([document])

        assert result == [[0.6, 0.8]]
        assert other_result == [[0.8, 0.6]]
        assert _saved_rows(sqlite_session) == {
            _file_key("file-1"): [0.6, 0.8],
            (other_provider, other_model, CacheEmbedding._document_cache_hash(TENANT_ID, "file-1", image=True)): [
                0.8,
                0.6,
            ],
        }


class TestEmbedQuery:
    QUERY = "a longer query"
    CACHE_KEY = CacheEmbedding._query_cache_key(PROVIDER, MODEL, helper.generate_text_hash(QUERY), tenant_id=TENANT_ID)

    def test_cached_query_can_be_read_without_model_instance(self, query_cache: _QueryCache) -> None:
        query_cache.entries[self.CACHE_KEY] = (_redis_value([-0.123456789, 0.987654321]), 30)

        result = CacheEmbedding.get_cached_query_embedding(PROVIDER, MODEL, self.QUERY, tenant_id=TENANT_ID)

        assert result == [-0.123456789, 0.987654321]
        assert query_cache.entries == {self.CACHE_KEY: (_redis_value([-0.123456789, 0.987654321]), 600)}

    @pytest.mark.parametrize(("provider", "model"), [(PROVIDER, MODEL), ("other-provider", "other-model")])
    def test_cache_miss_normalizes_and_stores(self, query_cache: _QueryCache, provider: str, model: str) -> None:
        model_instance = _build_model_instance(provider, model)
        _serve_query(model_instance, self.QUERY, [-33.0, 56.0])

        result = CacheEmbedding(model_instance).embed_query(self.QUERY)

        assert result == [-33 / 65, 56 / 65]
        cache_key = CacheEmbedding._query_cache_key(
            provider, model, helper.generate_text_hash(self.QUERY), tenant_id=TENANT_ID
        )
        assert query_cache.entries == {cache_key: (_redis_value([-33 / 65, 56 / 65]), 600)}

    def test_cache_hit_refreshes_ttl(self, query_cache: _QueryCache, model_instance: Mock) -> None:
        query_cache.entries[self.CACHE_KEY] = (_redis_value([-0.123456789, 0.987654321]), 30)

        result = CacheEmbedding(model_instance).embed_query(self.QUERY)

        assert result == [-0.123456789, 0.987654321]
        assert query_cache.entries == {self.CACHE_KEY: (_redis_value([-0.123456789, 0.987654321]), 600)}

    def test_nan_is_rejected(self, query_cache: _QueryCache, model_instance: Mock) -> None:
        _serve_query(model_instance, self.QUERY, [math.nan, 1.0])

        with pytest.raises(ValueError, match="Normalized embedding is nan"):
            CacheEmbedding(model_instance).embed_query(self.QUERY)

        assert query_cache.entries == {}

    @pytest.mark.parametrize(
        ("debug", "logged"),
        [
            (True, [(LOGGER, logging.ERROR, "Failed to embed query text 'a longer q...(14 chars)'")]),
            (False, []),
        ],
    )
    def test_provider_error_is_propagated_and_logged_in_debug(
        self,
        query_cache: _QueryCache,
        model_instance: Mock,
        caplog: pytest.LogCaptureFixture,
        config_overrides: Callable[..., None],
        debug: bool,
        logged: list[tuple[str, int, str]],
    ) -> None:
        config_overrides(DEBUG=debug)
        model_instance.invoke_text_embedding.side_effect = RuntimeError("API Error")

        with caplog.at_level(logging.ERROR, logger=LOGGER), pytest.raises(RuntimeError, match="API Error"):
            CacheEmbedding(model_instance).embed_query(self.QUERY)

        assert caplog.record_tuples == logged
        assert query_cache.entries == {}

    @pytest.mark.parametrize(
        ("debug", "redis_error", "logged"),
        [
            (
                True,
                RuntimeError("Redis Error"),
                [(LOGGER, logging.ERROR, "Failed to add embedding to redis for the text 'a longer q...(14 chars)'")],
            ),
            (False, ConnectionError("redis unavailable"), []),
        ],
    )
    def test_redis_write_error_is_propagated_and_logged_in_debug(
        self,
        query_cache: _QueryCache,
        model_instance: Mock,
        caplog: pytest.LogCaptureFixture,
        config_overrides: Callable[..., None],
        debug: bool,
        redis_error: Exception,
        logged: list[tuple[str, int, str]],
    ) -> None:
        config_overrides(DEBUG=debug)
        query_cache.write_error = redis_error
        _serve_query(model_instance, self.QUERY, [3.0, 4.0])

        with caplog.at_level(logging.ERROR, logger=LOGGER), pytest.raises(type(redis_error)) as exc_info:
            CacheEmbedding(model_instance).embed_query(self.QUERY)

        assert exc_info.value is redis_error
        assert caplog.record_tuples == logged


class TestEmbedMultimodalQuery:
    DOCUMENT = {"file_id": "file-1"}
    CACHE_KEY = CacheEmbedding._query_cache_key(PROVIDER, MODEL, "file-1", tenant_id=TENANT_ID, image=True)

    @pytest.mark.parametrize(
        ("provider", "model", "cache_key"),
        [
            (PROVIDER, MODEL, CACHE_KEY),
            (
                "other-provider",
                "other-model",
                CacheEmbedding._query_cache_key(
                    "other-provider", "other-model", "file-1", tenant_id=TENANT_ID, image=True
                ),
            ),
        ],
    )
    def test_cache_miss_normalizes_and_stores(
        self, query_cache: _QueryCache, provider: str, model: str, cache_key: str
    ) -> None:
        model_instance = _build_model_instance(provider, model)
        _serve_file_query(model_instance, self.DOCUMENT, [-33.0, 56.0])

        result = CacheEmbedding(model_instance).embed_multimodal_query(self.DOCUMENT)

        assert result == [-33 / 65, 56 / 65]
        assert query_cache.entries == {cache_key: (_redis_value([-33 / 65, 56 / 65]), 600)}

    def test_cache_hit_refreshes_ttl(self, query_cache: _QueryCache, model_instance: Mock) -> None:
        query_cache.entries[self.CACHE_KEY] = (_redis_value([-0.123456789, 0.987654321]), 30)

        result = CacheEmbedding(model_instance).embed_multimodal_query(self.DOCUMENT)

        assert result == [-0.123456789, 0.987654321]
        assert query_cache.entries == {self.CACHE_KEY: (_redis_value([-0.123456789, 0.987654321]), 600)}

    def test_nan_is_rejected(self, query_cache: _QueryCache, model_instance: Mock) -> None:
        _serve_file_query(model_instance, self.DOCUMENT, [math.nan, math.nan])

        with pytest.raises(ValueError, match="Normalized embedding is nan please try again"):
            CacheEmbedding(model_instance).embed_multimodal_query(self.DOCUMENT)

        assert query_cache.entries == {}

    @pytest.mark.parametrize(
        ("debug", "logged"),
        [
            (True, [(LOGGER, logging.ERROR, "Failed to embed multimodal document 'file-1'")]),
            (False, []),
        ],
    )
    def test_provider_error_is_propagated_and_logged_in_debug(
        self,
        query_cache: _QueryCache,
        model_instance: Mock,
        caplog: pytest.LogCaptureFixture,
        config_overrides: Callable[..., None],
        debug: bool,
        logged: list[tuple[str, int, str]],
    ) -> None:
        config_overrides(DEBUG=debug)
        model_instance.invoke_multimodal_embedding.side_effect = RuntimeError("API Error")

        with caplog.at_level(logging.ERROR, logger=LOGGER), pytest.raises(RuntimeError, match="API Error"):
            CacheEmbedding(model_instance).embed_multimodal_query(self.DOCUMENT)

        assert caplog.record_tuples == logged
        assert query_cache.entries == {}

    @pytest.mark.parametrize(
        ("debug", "logged"),
        [
            (True, [(LOGGER, logging.ERROR, "Failed to add embedding to redis for the multimodal document 'file-1'")]),
            (False, []),
        ],
    )
    def test_redis_write_error_is_propagated_and_logged_in_debug(
        self,
        query_cache: _QueryCache,
        model_instance: Mock,
        caplog: pytest.LogCaptureFixture,
        config_overrides: Callable[..., None],
        debug: bool,
        logged: list[tuple[str, int, str]],
    ) -> None:
        config_overrides(DEBUG=debug)
        query_cache.write_error = RuntimeError("Redis Error")
        _serve_file_query(model_instance, self.DOCUMENT, [3.0, 4.0])

        with caplog.at_level(logging.ERROR, logger=LOGGER), pytest.raises(RuntimeError, match="Redis Error"):
            CacheEmbedding(model_instance).embed_multimodal_query(self.DOCUMENT)

        assert caplog.record_tuples == logged
