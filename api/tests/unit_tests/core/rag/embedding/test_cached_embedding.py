"""Tests for :class:`CacheEmbedding`.

The document caches run against SQLite, so hits, misses, cache identity, unique constraint races and rollbacks
execute real SQL. Model providers and Redis are external I/O and stay mocked.

Provider vectors are chosen so that their normalized form is exact: [3, 4] has length 5 and becomes [0.6, 0.8].
"""

import base64
import logging
import math
from collections.abc import Callable
from decimal import Decimal
from unittest.mock import Mock, call, patch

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
LOGGER = "core.rag.embedding.cached_embedding"


def _text_key(text: str) -> tuple[str, str, str]:
    return PROVIDER, MODEL, helper.generate_text_hash(text)


def _file_key(file_id: str) -> tuple[str, str, str]:
    return PROVIDER, MODEL, file_id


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


def _redis_value(vector: list[float]) -> str:
    return base64.b64encode(np.array(vector, dtype=float).tobytes()).decode()


@pytest.fixture
def model_instance() -> Mock:
    instance = Mock()
    instance.model_name = MODEL
    instance.provider = PROVIDER
    instance.credentials = {"api_key": "test-key"}
    schema = Mock(model_properties={ModelPropertyKey.MAX_CHUNKS: 10})
    instance.model_type_instance.get_model_schema.return_value = schema
    return instance


class TestEmbedDocuments:
    def test_cache_miss_normalizes_and_persists(self, sqlite_session: Session, model_instance: Mock) -> None:
        model_instance.invoke_text_embedding.return_value = _result([3.0, 4.0])

        result = CacheEmbedding(model_instance).embed_documents(["new text"])

        assert result == [[0.6, 0.8]]
        model_instance.invoke_text_embedding.assert_called_once_with(
            texts=["new text"], input_type=EmbeddingInputType.DOCUMENT
        )
        assert _saved_rows(sqlite_session) == {_text_key("new text"): [0.6, 0.8]}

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
        model_instance.invoke_text_embedding.assert_called_once()
        assert _saved_rows(sqlite_session) == {_text_key("first"): [0.6, 0.8], _text_key("second"): [0.8, 0.6]}

    def test_cache_hit_uses_persisted_vector(self, sqlite_session: Session, model_instance: Mock) -> None:
        _save_row(sqlite_session, _text_key("cached"), [0.25, 0.75])

        result = CacheEmbedding(model_instance).embed_documents(["cached"])

        assert result == [[0.25, 0.75]]
        model_instance.invoke_text_embedding.assert_not_called()
        assert _saved_rows(sqlite_session) == {_text_key("cached"): [0.25, 0.75]}

    def test_partial_hit_preserves_input_order(self, sqlite_session: Session, model_instance: Mock) -> None:
        _save_row(sqlite_session, _text_key("cached one"), [0.25, 0.75])
        _save_row(sqlite_session, _text_key("cached two"), [0.75, 0.25])
        model_instance.invoke_text_embedding.return_value = _result([3.0, 4.0], [4.0, 3.0])

        result = CacheEmbedding(model_instance).embed_documents(["cached one", "new one", "cached two", "new two"])

        assert result == [[0.25, 0.75], [0.6, 0.8], [0.75, 0.25], [0.8, 0.6]]
        model_instance.invoke_text_embedding.assert_called_once_with(
            texts=["new one", "new two"], input_type=EmbeddingInputType.DOCUMENT
        )
        assert _saved_rows(sqlite_session) == {
            _text_key("cached one"): [0.25, 0.75],
            _text_key("cached two"): [0.75, 0.25],
            _text_key("new one"): [0.6, 0.8],
            _text_key("new two"): [0.8, 0.6],
        }

    def test_large_batch_respects_model_chunk_limit(self, sqlite_session: Session, model_instance: Mock) -> None:
        texts = [f"text-{index}" for index in range(25)]
        vectors: list[list[float]] = np.eye(25).tolist()
        model_instance.invoke_text_embedding.side_effect = [
            _result(*vectors[:10]),
            _result(*vectors[10:20]),
            _result(*vectors[20:]),
        ]

        result = CacheEmbedding(model_instance).embed_documents(texts)

        assert result == vectors
        assert model_instance.invoke_text_embedding.call_args_list == [
            call(texts=texts[:10], input_type=EmbeddingInputType.DOCUMENT),
            call(texts=texts[10:20], input_type=EmbeddingInputType.DOCUMENT),
            call(texts=texts[20:], input_type=EmbeddingInputType.DOCUMENT),
        ]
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
        def save_same_text_elsewhere(**_kwargs: object) -> EmbeddingResult:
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
        model_instance.invoke_text_embedding.return_value = _result([math.nan, 1.0])

        with caplog.at_level(logging.WARNING, logger=LOGGER):
            result = CacheEmbedding(model_instance).embed_documents(["invalid"])

        assert result == [None]
        assert "Normalized embedding is nan" in caplog.text
        assert _saved_rows(sqlite_session) == {}

    def test_nan_vector_does_not_shift_the_vectors_after_it(
        self, sqlite_session: Session, model_instance: Mock
    ) -> None:
        """A dropped vector must not be handed to the next text in the batch."""
        model_instance.invoke_text_embedding.return_value = _result([3.0, 4.0], [math.nan, math.nan], [4.0, 3.0])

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
        model_instance.invoke_text_embedding.side_effect = [
            _result(*vectors[:5], [math.nan] * 12, *vectors[6:10]),
            _result(*vectors[10:]),
        ]

        result = CacheEmbedding(model_instance).embed_documents(texts)

        assert result == [*vectors[:5], None, *vectors[6:]]
        assert _saved_rows(sqlite_session) == {
            _text_key(text): vectors[index] for index, text in enumerate(texts) if index != 5
        }

    def test_duplicate_text_is_cached_once(self, sqlite_session: Session, model_instance: Mock) -> None:
        model_instance.invoke_text_embedding.return_value = _result([3.0, 4.0], [3.0, 4.0])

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
        other_key = (other_provider, other_model, helper.generate_text_hash("same text"))
        _save_row(sqlite_session, other_key, [1.0, 0.0])
        model_instance.invoke_text_embedding.return_value = _result([3.0, 4.0])

        result = CacheEmbedding(model_instance).embed_documents(["same text"])

        assert result == [[0.6, 0.8]]
        assert _saved_rows(sqlite_session) == {other_key: [1.0, 0.0], _text_key("same text"): [0.6, 0.8]}

    def test_empty_input_does_not_touch_provider(self, model_instance: Mock) -> None:
        assert CacheEmbedding(model_instance).embed_documents([]) == []
        model_instance.invoke_text_embedding.assert_not_called()


class TestEmbedMultimodalDocuments:
    def test_miss_normalizes_and_persists_and_hit_reuses(self, sqlite_session: Session, model_instance: Mock) -> None:
        document = {"file_id": "file-1", "content": "test content"}
        model_instance.invoke_multimodal_embedding.return_value = _result([3.0, 4.0])
        cache = CacheEmbedding(model_instance)

        generated = cache.embed_multimodal_documents([document])
        cached = cache.embed_multimodal_documents([document])

        assert generated == [[0.6, 0.8]]
        assert cached == [[0.6, 0.8]]
        model_instance.invoke_multimodal_embedding.assert_called_once_with(
            multimodel_documents=[document], input_type=EmbeddingInputType.DOCUMENT
        )
        assert _saved_rows(sqlite_session) == {_file_key("file-1"): [0.6, 0.8]}

    def test_cache_hit_uses_persisted_vector(self, sqlite_session: Session, model_instance: Mock) -> None:
        _save_row(sqlite_session, _file_key("file-1"), [0.25, 0.75])

        result = CacheEmbedding(model_instance).embed_multimodal_documents([{"file_id": "file-1"}])

        assert result == [[0.25, 0.75]]
        model_instance.invoke_multimodal_embedding.assert_not_called()

    def test_partial_hit_preserves_input_order(self, sqlite_session: Session, model_instance: Mock) -> None:
        _save_row(sqlite_session, _file_key("cached-1"), [0.25, 0.75])
        _save_row(sqlite_session, _file_key("cached-2"), [0.75, 0.25])
        documents = [{"file_id": "cached-1"}, {"file_id": "new-1"}, {"file_id": "cached-2"}, {"file_id": "new-2"}]
        model_instance.invoke_multimodal_embedding.return_value = _result([3.0, 4.0], [4.0, 3.0])

        result = CacheEmbedding(model_instance).embed_multimodal_documents(documents)

        assert result == [[0.25, 0.75], [0.6, 0.8], [0.75, 0.25], [0.8, 0.6]]
        model_instance.invoke_multimodal_embedding.assert_called_once_with(
            multimodel_documents=[{"file_id": "new-1"}, {"file_id": "new-2"}], input_type=EmbeddingInputType.DOCUMENT
        )
        assert _saved_rows(sqlite_session) == {
            _file_key("cached-1"): [0.25, 0.75],
            _file_key("cached-2"): [0.75, 0.25],
            _file_key("new-1"): [0.6, 0.8],
            _file_key("new-2"): [0.8, 0.6],
        }

    def test_nan_vector_is_logged_and_does_not_shift_the_files_after_it(
        self, sqlite_session: Session, model_instance: Mock, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A dropped multimodal vector must not be handed to the next file."""
        documents = [{"file_id": "alpha"}, {"file_id": "beta"}, {"file_id": "gamma"}]
        model_instance.invoke_multimodal_embedding.return_value = _result([3.0, 4.0], [math.nan, math.nan], [4.0, 3.0])

        with caplog.at_level(logging.WARNING, logger=LOGGER):
            result = CacheEmbedding(model_instance).embed_multimodal_documents(documents)

        assert result == [[0.6, 0.8], None, [0.8, 0.6]]
        assert "Normalized embedding is nan" in caplog.text
        assert _saved_rows(sqlite_session) == {_file_key("alpha"): [0.6, 0.8], _file_key("gamma"): [0.8, 0.6]}

    def test_large_batch_respects_model_chunk_limit(self, sqlite_session: Session, model_instance: Mock) -> None:
        documents = [{"file_id": f"file-{index}"} for index in range(25)]
        vectors: list[list[float]] = np.eye(25).tolist()
        model_instance.invoke_multimodal_embedding.side_effect = [
            _result(*vectors[:10]),
            _result(*vectors[10:20]),
            _result(*vectors[20:]),
        ]

        result = CacheEmbedding(model_instance).embed_multimodal_documents(documents)

        assert result == vectors
        assert model_instance.invoke_multimodal_embedding.call_args_list == [
            call(multimodel_documents=documents[:10], input_type=EmbeddingInputType.DOCUMENT),
            call(multimodel_documents=documents[10:20], input_type=EmbeddingInputType.DOCUMENT),
            call(multimodel_documents=documents[20:], input_type=EmbeddingInputType.DOCUMENT),
        ]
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
        def save_same_file_elsewhere(**_kwargs: object) -> EmbeddingResult:
            _save_row(sqlite_session, _file_key("file-1"), [1.0, 0.0])
            return _result([3.0, 4.0])

        model_instance.invoke_multimodal_embedding.side_effect = save_same_file_elsewhere

        result = CacheEmbedding(model_instance).embed_multimodal_documents([{"file_id": "file-1"}])

        assert result == [[0.6, 0.8]]
        _assert_no_checked_out_connection(sqlite_engine)
        assert _saved_rows(sqlite_session) == {_file_key("file-1"): [1.0, 0.0]}


@patch("core.rag.embedding.cached_embedding.redis_client")
class TestEmbedQuery:
    QUERY = "a longer query"
    CACHE_KEY = f"{PROVIDER}_{MODEL}_{helper.generate_text_hash(QUERY)}"

    def test_cached_query_can_be_read_without_model_instance(self, redis: Mock) -> None:
        redis.get.return_value = _redis_value([0.25, 0.75]).encode()

        result = CacheEmbedding.get_cached_query_embedding(PROVIDER, MODEL, self.QUERY)

        assert result == [0.25, 0.75]
        redis.get.assert_called_once_with(self.CACHE_KEY)
        redis.expire.assert_called_once_with(self.CACHE_KEY, 600)

    def test_cache_miss_normalizes_and_stores(self, redis: Mock, model_instance: Mock) -> None:
        redis.get.return_value = None
        model_instance.invoke_text_embedding.return_value = _result([3.0, 4.0])

        result = CacheEmbedding(model_instance).embed_query(self.QUERY)

        assert result == [0.6, 0.8]
        model_instance.invoke_text_embedding.assert_called_once_with(
            texts=[self.QUERY], input_type=EmbeddingInputType.QUERY
        )
        redis.setex.assert_called_once_with(self.CACHE_KEY, 600, _redis_value([0.6, 0.8]))

    def test_cache_hit_refreshes_ttl(self, redis: Mock, model_instance: Mock) -> None:
        redis.get.return_value = _redis_value([0.25, 0.75]).encode()

        result = CacheEmbedding(model_instance).embed_query(self.QUERY)

        assert result == [0.25, 0.75]
        redis.expire.assert_called_once_with(self.CACHE_KEY, 600)
        model_instance.invoke_text_embedding.assert_not_called()

    def test_nan_is_rejected(self, redis: Mock, model_instance: Mock) -> None:
        redis.get.return_value = None
        model_instance.invoke_text_embedding.return_value = _result([math.nan, 1.0])

        with pytest.raises(ValueError, match="Normalized embedding is nan"):
            CacheEmbedding(model_instance).embed_query(self.QUERY)

        redis.setex.assert_not_called()

    @pytest.mark.parametrize(
        ("debug", "logged"), [(True, ["Failed to embed query text 'a longer q...(14 chars)'"]), (False, [])]
    )
    def test_provider_error_is_propagated_and_logged_in_debug(
        self,
        redis: Mock,
        model_instance: Mock,
        caplog: pytest.LogCaptureFixture,
        config_overrides: Callable[..., None],
        debug: bool,
        logged: list[str],
    ) -> None:
        config_overrides(DEBUG=debug)
        redis.get.return_value = None
        model_instance.invoke_text_embedding.side_effect = RuntimeError("API Error")

        with caplog.at_level(logging.ERROR, logger=LOGGER), pytest.raises(RuntimeError, match="API Error"):
            CacheEmbedding(model_instance).embed_query(self.QUERY)

        assert caplog.messages == logged
        redis.setex.assert_not_called()

    @pytest.mark.parametrize(
        ("debug", "logged"),
        [(True, ["Failed to add embedding to redis for the text 'a longer q...(14 chars)'"]), (False, [])],
    )
    def test_redis_write_error_is_propagated_and_logged_in_debug(
        self,
        redis: Mock,
        model_instance: Mock,
        caplog: pytest.LogCaptureFixture,
        config_overrides: Callable[..., None],
        debug: bool,
        logged: list[str],
    ) -> None:
        config_overrides(DEBUG=debug)
        redis.get.return_value = None
        redis.setex.side_effect = ConnectionError("redis unavailable")
        model_instance.invoke_text_embedding.return_value = _result([3.0, 4.0])

        with caplog.at_level(logging.ERROR, logger=LOGGER), pytest.raises(ConnectionError, match="redis unavailable"):
            CacheEmbedding(model_instance).embed_query(self.QUERY)

        assert caplog.messages == logged


@patch("core.rag.embedding.cached_embedding.redis_client")
class TestEmbedMultimodalQuery:
    DOCUMENT = {"file_id": "file-1"}
    CACHE_KEY = "openai_text-embedding-ada-002_file-1"

    def test_cache_miss_normalizes_and_stores(self, redis: Mock, model_instance: Mock) -> None:
        redis.get.return_value = None
        model_instance.invoke_multimodal_embedding.return_value = _result([3.0, 4.0])

        result = CacheEmbedding(model_instance).embed_multimodal_query(self.DOCUMENT)

        assert result == [0.6, 0.8]
        model_instance.invoke_multimodal_embedding.assert_called_once_with(
            multimodel_documents=[self.DOCUMENT], input_type=EmbeddingInputType.QUERY
        )
        redis.setex.assert_called_once_with(self.CACHE_KEY, 600, _redis_value([0.6, 0.8]))

    def test_cache_hit_refreshes_ttl(self, redis: Mock, model_instance: Mock) -> None:
        redis.get.return_value = _redis_value([0.25, 0.75]).encode()

        result = CacheEmbedding(model_instance).embed_multimodal_query(self.DOCUMENT)

        assert result == [0.25, 0.75]
        redis.get.assert_called_once_with(self.CACHE_KEY)
        redis.expire.assert_called_once_with(self.CACHE_KEY, 600)
        model_instance.invoke_multimodal_embedding.assert_not_called()

    def test_nan_is_rejected(self, redis: Mock, model_instance: Mock) -> None:
        redis.get.return_value = None
        model_instance.invoke_multimodal_embedding.return_value = _result([math.nan, math.nan])

        with pytest.raises(ValueError, match="Normalized embedding is nan please try again"):
            CacheEmbedding(model_instance).embed_multimodal_query(self.DOCUMENT)

        redis.setex.assert_not_called()

    @pytest.mark.parametrize(
        ("debug", "logged"), [(True, ["Failed to embed multimodal document 'file-1'"]), (False, [])]
    )
    def test_provider_error_is_propagated_and_logged_in_debug(
        self,
        redis: Mock,
        model_instance: Mock,
        caplog: pytest.LogCaptureFixture,
        config_overrides: Callable[..., None],
        debug: bool,
        logged: list[str],
    ) -> None:
        config_overrides(DEBUG=debug)
        redis.get.return_value = None
        model_instance.invoke_multimodal_embedding.side_effect = RuntimeError("API Error")

        with caplog.at_level(logging.ERROR, logger=LOGGER), pytest.raises(RuntimeError, match="API Error"):
            CacheEmbedding(model_instance).embed_multimodal_query(self.DOCUMENT)

        assert caplog.messages == logged
        redis.setex.assert_not_called()

    @pytest.mark.parametrize(
        ("debug", "logged"),
        [(True, ["Failed to add embedding to redis for the multimodal document 'file-1'"]), (False, [])],
    )
    def test_redis_write_error_is_propagated_and_logged_in_debug(
        self,
        redis: Mock,
        model_instance: Mock,
        caplog: pytest.LogCaptureFixture,
        config_overrides: Callable[..., None],
        debug: bool,
        logged: list[str],
    ) -> None:
        config_overrides(DEBUG=debug)
        redis.get.return_value = None
        redis.setex.side_effect = RuntimeError("Redis Error")
        model_instance.invoke_multimodal_embedding.return_value = _result([3.0, 4.0])

        with caplog.at_level(logging.ERROR, logger=LOGGER), pytest.raises(RuntimeError, match="Redis Error"):
            CacheEmbedding(model_instance).embed_multimodal_query(self.DOCUMENT)

        assert caplog.messages == logged
