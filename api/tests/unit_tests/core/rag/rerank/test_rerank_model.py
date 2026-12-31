from collections.abc import Iterator
from datetime import UTC, datetime
from unittest.mock import MagicMock, Mock, call, patch

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session, sessionmaker

from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.app.file_access import FileAccessScope, bind_file_access_scope
from core.entities.provider_configuration import ProviderModelBundle
from core.model_manager import ModelInstance
from core.plugin.impl.model_runtime_factory import create_plugin_model_runtime
from core.rag.index_processor.constant.doc_type import DocType
from core.rag.index_processor.constant.query_type import QueryType
from core.rag.models.document import SCORE_FROM_FULL_TEXT_METADATA_KEY, Document
from core.rag.rerank.entity.weight import KeywordSetting, VectorSetting, Weights
from core.rag.rerank.rerank_factory import RerankRunnerFactory
from core.rag.rerank.rerank_model import RerankModelRunner
from core.rag.rerank.weight_rerank import WeightRerankRunner
from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from graphon.model_runtime.entities.model_entities import ModelFeature, ModelType
from graphon.model_runtime.entities.rerank_entities import RerankDocument, RerankResult
from graphon.model_runtime.model_providers.base.rerank_model import RerankModel
from models.model import UploadFile
from tests.helpers.unit.core.model_fixtures import make_model_config

TENANT_ID = "00000000-0000-0000-0000-000000000001"
QUERY_FILE_ID = "00000000-0000-0000-0000-000000000003"
DATASET_DOCUMENT_FILTERS = {"dataset-id": None}


def _document(content: str, *, provider: str = "dify", **metadata: object) -> Document:
    return Document(page_content=content, metadata=metadata, provider=provider)


def _rerank_result(*docs: tuple[int, str, float]) -> RerankResult:
    return RerankResult(
        model="rerank-model",
        docs=[RerankDocument(index=index, text=text, score=score) for index, text, score in docs],
    )


def _add_query_file(
    session: Session,
    *,
    tenant_id: str = TENANT_ID,
    created_by_role: CreatorUserRole = CreatorUserRole.ACCOUNT,
) -> None:
    upload_file = UploadFile(
        tenant_id=tenant_id,
        storage_type=StorageType.LOCAL,
        key="query-image-key",
        name="query.png",
        size=10,
        extension="png",
        mime_type="image/png",
        created_by_role=created_by_role,
        created_by="00000000-0000-0000-0000-000000000002",
        created_at=datetime.now(UTC),
        used=True,
    )
    upload_file.id = QUERY_FILE_ID
    session.add(upload_file)
    session.commit()


@pytest.fixture
def mock_model_instance() -> ModelInstance:
    """Build a rerank model with isolated schema and plugin invocation boundaries."""
    config = make_model_config(provider="test-provider", model="test-model", mode="chat")
    configuration = config.provider_model_bundle.configuration
    configuration.provider.supported_model_types = [ModelType.RERANK]
    schema = config.model_schema.model_copy(update={"model_type": ModelType.RERANK, "features": []})
    instance = ModelInstance(
        provider_model_bundle=ProviderModelBundle(
            configuration=configuration,
            model_type_instance=RerankModel(
                provider_schema=configuration.provider,
                model_runtime=create_plugin_model_runtime(tenant_id=configuration.tenant_id),
            ),
        ),
        model=config.model,
        credentials={},
    )
    instance.get_model_schema = Mock(return_value=schema)
    instance.invoke_rerank = Mock()
    instance.invoke_multimodal_rerank = Mock()
    return instance


@pytest.fixture
def rerank_runner(mock_model_instance: MagicMock, sqlite_session: Session) -> RerankModelRunner:
    return RerankModelRunner(
        rerank_model_instance=mock_model_instance,
        tenant_id=TENANT_ID,
        session_factory=sessionmaker(bind=sqlite_session.get_bind()),
        dataset_document_filters=DATASET_DOCUMENT_FILTERS,
    )


class TestRerankModelRunner:
    def test_sorts_by_model_score_without_changing_source_documents(
        self, rerank_runner: RerankModelRunner, mock_model_instance: MagicMock
    ) -> None:
        documents = [
            _document("python", doc_id="doc1", tags=["wiki"]),
            _document("java", doc_id="doc2", doc_type=DocType.TEXT),
            _document("c++", provider="external", source="web"),
        ]
        mock_model_instance.invoke_rerank.return_value = _rerank_result(
            (0, "python text", 0.65), (2, "c++ text", 0.95), (1, "java text", 0.75)
        )

        result = rerank_runner.run("languages", documents, score_threshold=0.1, top_n=3)

        mock_model_instance.invoke_rerank.assert_called_once_with(
            query="languages", docs=["python", "java", "c++"], score_threshold=0.1, top_n=3
        )
        assert [(doc.page_content, doc.provider, doc.metadata) for doc in result] == [
            ("c++ text", "external", {"source": "web", "score": 0.95}),
            ("java text", "dify", {"doc_id": "doc2", "doc_type": DocType.TEXT, "score": 0.75}),
            ("python text", "dify", {"doc_id": "doc1", "tags": ["wiki"], "score": 0.65}),
        ]
        assert documents[0].page_content == "python"
        assert documents[0].metadata == {"doc_id": "doc1", "tags": ["wiki"]}

    def test_rerank_score_drops_full_text_score_flag(
        self, rerank_runner: RerankModelRunner, mock_model_instance: ModelInstance
    ) -> None:
        """The model score replaces a hybrid full-text score, so the flag must not outlive it."""
        documents = [
            Document(
                page_content="keyword match",
                metadata={"doc_id": "doc1", "score": 7.4, SCORE_FROM_FULL_TEXT_METADATA_KEY: True},
                provider="dify",
            )
        ]
        rerank_result = RerankResult(
            model="bge-reranker-base",
            docs=[RerankDocument(index=0, text="keyword match", score=0.7)],
        )

        with patch.object(mock_model_instance, "invoke_rerank", return_value=rerank_result):
            result = rerank_runner.run(query="python", documents=documents)

        assert result[0].metadata["score"] == 0.7
        assert SCORE_FROM_FULL_TEXT_METADATA_KEY not in result[0].metadata

    @pytest.mark.parametrize(
        ("score_threshold", "top_n", "expected"),
        [
            pytest.param(None, None, [0.9, 0.5, 0.0, -0.1], id="unlimited"),
            pytest.param(0.0, None, [0.9, 0.5, 0.0], id="zero-threshold-is-applied"),
            pytest.param(0.5, None, [0.9, 0.5], id="threshold-is-inclusive"),
            pytest.param(None, 1, [0.9], id="top-n"),
            pytest.param(0.0, 2, [0.9, 0.5], id="threshold-and-top-n"),
        ],
    )
    def test_threshold_and_top_n(
        self,
        rerank_runner: RerankModelRunner,
        mock_model_instance: MagicMock,
        score_threshold: float | None,
        top_n: int | None,
        expected: list[float],
    ) -> None:
        scores = [0.9, 0.5, 0.0, -0.1]
        documents = [_document(f"doc{index}", doc_id=f"doc{index}") for index in range(len(scores))]
        mock_model_instance.invoke_rerank.return_value = _rerank_result(
            *((index, f"doc{index}", score) for index, score in enumerate(scores))
        )

        result = rerank_runner.run("query", documents, score_threshold=score_threshold, top_n=top_n)

        assert [doc.metadata["score"] for doc in result] == expected

    def test_deduplicates_per_dataset_and_skips_images(
        self, rerank_runner: RerankModelRunner, mock_model_instance: MagicMock
    ) -> None:
        external = _document("external", provider="external", doc_id="shared")
        documents = [
            _document("first in A", doc_id="shared", dataset_id="dataset-a"),
            _document("duplicate in A", doc_id="shared", dataset_id="dataset-a"),
            _document("from B", doc_id="shared", dataset_id="dataset-a", _retrieval_source_dataset_id="dataset-b"),
            _document("from C", doc_id="shared", dataset_id="dataset-c"),
            _document("image", doc_id="image", doc_type=DocType.IMAGE),
            external,
            external,
        ]
        mock_model_instance.invoke_rerank.return_value = _rerank_result(
            (0, "first in A", 0.9), (1, "from B", 0.8), (2, "from C", 0.7), (3, "external", 0.6)
        )

        result = rerank_runner.run("query", documents)

        expected = ["first in A", "from B", "from C", "external"]
        assert mock_model_instance.invoke_rerank.call_args.kwargs["docs"] == expected
        assert [doc.page_content for doc in result] == expected


class TestRerankModelRunnerMultimodal:
    @pytest.fixture(autouse=True)
    def _enable_vision(self, mock_model_instance: MagicMock) -> None:
        mock_model_instance.get_model_schema.return_value.features = [ModelFeature.VISION]

    def test_image_query_without_vision_support_returns_original_documents(
        self, rerank_runner: RerankModelRunner, mock_model_instance: MagicMock
    ) -> None:
        mock_model_instance.get_model_schema.return_value.features = []
        documents = [_document("doc", doc_id="doc1")]

        result = rerank_runner.run(QUERY_FILE_ID, documents, query_type=QueryType.IMAGE_QUERY)

        assert result == documents
        mock_model_instance.invoke_rerank.assert_not_called()

    @pytest.mark.parametrize("include_text", [False, True])
    def test_vision_model_ranks_authorized_images_for_text_queries(
        self, rerank_runner: RerankModelRunner, mock_model_instance: MagicMock, include_text: bool
    ) -> None:
        text = _document("guide", doc_id="text")
        image = _document("diagram", doc_id="image", doc_type=DocType.IMAGE)
        unavailable = _document("diagram", doc_id="other", doc_type=DocType.IMAGE)
        documents = [text, unavailable, image, image] if include_text else [unavailable, image]
        mock_model_instance.invoke_multimodal_rerank.return_value = _rerank_result(
            (1 if include_text else 0, "diagram", 0.93)
        )

        with (
            patch(
                "core.rag.rerank.rerank_model.get_authorized_retrieval_attachment_file_keys",
                return_value={"image": "diagram.png"},
            ) as resolve,
            patch("core.rag.rerank.rerank_model.storage.load_once", return_value=b"png") as load,
        ):
            ranked = rerank_runner.run("show wiring", documents, score_threshold=0.7, top_n=1)

        assert [(doc.metadata["doc_id"], doc.metadata["score"]) for doc in ranked] == [("image", 0.93)]
        assert resolve.call_args.kwargs["tenant_id"] == TENANT_ID
        assert resolve.call_args.kwargs["dataset_document_filters"] == DATASET_DOCUMENT_FILTERS
        assert set(resolve.call_args.kwargs["attachment_ids"]) == {"image", "other"}
        load.assert_called_once_with("diagram.png")
        mock_model_instance.invoke_rerank.assert_not_called()
        text_inputs = [{"content": "guide", "content_type": DocType.TEXT}] if include_text else []
        mock_model_instance.invoke_multimodal_rerank.assert_called_once_with(
            query={"content": "show wiring", "content_type": DocType.TEXT},
            docs=[*text_inputs, {"content": "cG5n", "content_type": DocType.IMAGE}],
            score_threshold=0.7,
            top_n=1,
        )

    def test_text_query_falls_back_to_text_when_no_image_is_authorized(
        self, rerank_runner: RerankModelRunner, mock_model_instance: MagicMock
    ) -> None:
        documents = [
            _document("image", doc_id="unauthorized-image", doc_type=DocType.IMAGE),
            _document("text", doc_id="text", doc_type=DocType.TEXT),
        ]
        mock_model_instance.invoke_rerank.return_value = _rerank_result((0, "text", 0.8))

        with patch("core.rag.rerank.rerank_model.storage.load_once") as load_once:
            result = rerank_runner.run("python", documents, score_threshold=0.2, top_n=2)

        assert [doc.metadata["doc_id"] for doc in result] == ["text"]
        load_once.assert_not_called()
        mock_model_instance.invoke_rerank.assert_called_once_with(
            query="python", docs=["text"], score_threshold=0.2, top_n=2
        )
        mock_model_instance.invoke_multimodal_rerank.assert_not_called()

    def test_image_query_sends_deduplicated_text_and_external_candidates(
        self, rerank_runner: RerankModelRunner, mock_model_instance: MagicMock, sqlite_session: Session
    ) -> None:
        _add_query_file(sqlite_session)
        text = _document("text", doc_id="text", doc_type=DocType.TEXT)
        external = _document("external", provider="external")
        typed_external = _document("typed external", provider="external", doc_type=DocType.IMAGE)
        rerank_result = _rerank_result((0, "text", 0.77))
        mock_model_instance.invoke_multimodal_rerank.return_value = rerank_result

        with patch("core.rag.rerank.rerank_model.storage.load_once", return_value=b"png") as load_once:
            result, unique_documents = rerank_runner.fetch_multimodal_rerank(
                query=QUERY_FILE_ID,
                documents=[text, text, external, external, typed_external],
                score_threshold=0.2,
                top_n=2,
                query_type=QueryType.IMAGE_QUERY,
            )

        assert result == rerank_result
        assert unique_documents == [text, external, typed_external]
        load_once.assert_called_once_with("query-image-key")
        mock_model_instance.invoke_multimodal_rerank.assert_called_once_with(
            query={"content": "cG5n", "content_type": DocType.IMAGE},
            docs=[
                {"content": "text", "content_type": DocType.TEXT},
                {"content": "external", "content_type": DocType.TEXT},
                {"content": "typed external", "content_type": DocType.IMAGE},
            ],
            score_threshold=0.2,
            top_n=2,
        )

    def test_scores_every_dataset_source_for_a_shared_attachment(
        self, rerank_runner: RerankModelRunner, mock_model_instance: MagicMock, sqlite_session: Session
    ) -> None:
        _add_query_file(sqlite_session)
        documents = [
            _document(
                f"image {document_id}",
                doc_id="shared-attachment",
                doc_type=DocType.IMAGE,
                _retrieval_source_dataset_id=dataset_id,
                document_id=document_id,
            )
            for dataset_id, document_id in [
                ("dataset-a", "document-a"),
                ("dataset-a", "document-a-duplicate"),
                ("dataset-b", "document-b"),
            ]
        ]
        mock_model_instance.invoke_multimodal_rerank.return_value = _rerank_result((0, "shared image", 0.82))

        with (
            patch(
                "core.rag.rerank.rerank_model.get_authorized_retrieval_attachment_file_keys",
                return_value={"shared-attachment": "shared-image-key"},
            ) as resolve,
            patch(
                "core.rag.rerank.rerank_model.storage.load_once",
                side_effect=[b"shared-image-bytes", b"query-image-bytes"],
            ),
        ):
            result = rerank_runner.run(QUERY_FILE_ID, documents, query_type=QueryType.IMAGE_QUERY)

        assert resolve.call_args.kwargs["tenant_id"] == TENANT_ID
        assert resolve.call_args.kwargs["attachment_ids"] == ("shared-attachment",)
        assert resolve.call_args.kwargs["dataset_document_filters"] == DATASET_DOCUMENT_FILTERS
        assert len(mock_model_instance.invoke_multimodal_rerank.call_args.kwargs["docs"]) == 1
        assert [
            (doc.metadata["_retrieval_source_dataset_id"], doc.metadata["document_id"], doc.metadata["score"])
            for doc in result
        ] == [("dataset-a", "document-a", 0.82), ("dataset-b", "document-b", 0.82)]

    def test_closes_metadata_session_before_storage_and_provider_io(
        self, rerank_runner: RerankModelRunner, mock_model_instance: MagicMock, sqlite_session: Session
    ) -> None:
        _add_query_file(sqlite_session)
        session_closed = False

        def mark_session_closed(session: Session, transaction: object) -> None:
            del transaction
            nonlocal session_closed
            if session is not sqlite_session:
                session_closed = True

        rerank_result = _rerank_result()

        def load_after_session_close(_key: str) -> bytes:
            assert session_closed
            return b"query-image-bytes"

        def invoke_after_session_close(**_kwargs: object) -> RerankResult:
            assert session_closed
            return rerank_result

        mock_model_instance.invoke_multimodal_rerank.side_effect = invoke_after_session_close
        event.listen(Session, "after_transaction_end", mark_session_closed)
        try:
            with patch("core.rag.rerank.rerank_model.storage.load_once", side_effect=load_after_session_close):
                result, unique_documents = rerank_runner.fetch_multimodal_rerank(
                    query=QUERY_FILE_ID,
                    documents=[],
                    query_type=QueryType.IMAGE_QUERY,
                )
        finally:
            event.remove(Session, "after_transaction_end", mark_session_closed)

        assert result == rerank_result
        assert unique_documents == []

    def test_missing_query_image_is_rejected(self, rerank_runner: RerankModelRunner) -> None:
        with pytest.raises(ValueError, match="Upload file not found for query"):
            rerank_runner.run(QUERY_FILE_ID, [], query_type=QueryType.IMAGE_QUERY)

    def test_query_image_of_another_tenant_is_rejected_before_storage_io(
        self, rerank_runner: RerankModelRunner, sqlite_session: Session
    ) -> None:
        _add_query_file(sqlite_session, tenant_id="00000000-0000-0000-0000-000000000099")

        with (
            patch("core.rag.rerank.rerank_model.storage.load_once") as load_once,
            pytest.raises(ValueError, match="Upload file not found for query"),
        ):
            rerank_runner.run(QUERY_FILE_ID, [], query_type=QueryType.IMAGE_QUERY)

        load_once.assert_not_called()

    def test_query_image_of_another_end_user_is_rejected_before_storage_io(
        self, rerank_runner: RerankModelRunner, sqlite_session: Session
    ) -> None:
        _add_query_file(sqlite_session, created_by_role=CreatorUserRole.END_USER)
        scope = FileAccessScope(
            tenant_id=TENANT_ID,
            user_id="00000000-0000-0000-0000-000000000095",
            user_from=UserFrom.END_USER,
            invoke_from=InvokeFrom.SERVICE_API,
        )

        with (
            bind_file_access_scope(scope),
            patch("core.rag.rerank.rerank_model.storage.load_once") as load_once,
            pytest.raises(ValueError, match="Upload file not found for query"),
        ):
            rerank_runner.run(QUERY_FILE_ID, [], query_type=QueryType.IMAGE_QUERY)

        load_once.assert_not_called()

    def test_unsupported_query_type_is_rejected(self, rerank_runner: RerankModelRunner) -> None:
        with pytest.raises(ValueError, match="is not supported"):
            rerank_runner.fetch_multimodal_rerank(query="python", documents=[], query_type="unsupported_query_type")


class TestWeightRerankRunner:
    @pytest.fixture
    def mock_model_manager(self) -> Iterator[MagicMock]:
        with patch("core.rag.rerank.weight_rerank.ModelManager.for_tenant") as mock_manager:
            yield mock_manager

    @pytest.fixture
    def mock_cache_embedding(self) -> Iterator[MagicMock]:
        with patch("core.rag.rerank.weight_rerank.CacheEmbedding", autospec=True) as mock_cache:
            mock_cache.get_cached_query_embedding.return_value = None
            yield mock_cache

    @pytest.fixture
    def extract_keywords(self) -> Iterator[MagicMock]:
        """Treat each whitespace-separated word as a keyword."""
        with patch("core.rag.rerank.weight_rerank.JiebaKeywordTableHandler", autospec=True) as mock_jieba:
            extract = mock_jieba.return_value.extract_keywords
            extract.side_effect = lambda text, _: text.split()
            yield extract

    @pytest.fixture
    def weights(self) -> Weights:
        return Weights(
            vector_setting=VectorSetting(
                vector_weight=0.6,
                embedding_provider_name="openai",
                embedding_model_name="text-embedding-ada-002",
            ),
            keyword_setting=KeywordSetting(keyword_weight=0.4),
        )

    @pytest.fixture
    def runner(self, weights: Weights) -> WeightRerankRunner:
        return WeightRerankRunner(tenant_id="tenant123", weights=weights)

    @pytest.mark.parametrize("scores", [[], [0.0, 0.95, -0.2]])
    def test_cosine_skips_embedding_when_scores_are_available(
        self,
        scores: list[float],
        runner: WeightRerankRunner,
        weights: Weights,
        mock_model_manager: MagicMock,
        mock_cache_embedding: MagicMock,
    ) -> None:
        documents = [_document("content", score=score) for score in scores]

        result = runner._calculate_cosine("tenant123", "query", documents, weights.vector_setting)

        assert result == scores
        mock_model_manager.assert_not_called()
        mock_cache_embedding.assert_not_called()
        mock_cache_embedding.get_cached_query_embedding.assert_not_called()

    @pytest.mark.parametrize("cache_hit", [True, False])
    def test_cosine_resolves_query_vector_once_for_mixed_documents(
        self,
        cache_hit: bool,
        runner: WeightRerankRunner,
        weights: Weights,
        mock_model_manager: MagicMock,
        mock_cache_embedding: MagicMock,
    ) -> None:
        documents = [
            Document(page_content="scored", metadata={"score": 0.25}),
            Document(page_content="orthogonal", metadata={"doc_id": "doc1"}, vector=[0.0, 1.0]),
            Document(page_content="scaled", vector=[3.0, 4.0]),
        ]
        query_vector = [2.0, 0.0]
        mock_cache_embedding.get_cached_query_embedding.return_value = query_vector if cache_hit else None
        mock_cache_embedding.return_value.embed_query.return_value = query_vector

        result = runner._calculate_cosine("tenant123", "query", documents, weights.vector_setting)

        assert result == pytest.approx([0.25, 0.0, 0.6])
        mock_cache_embedding.get_cached_query_embedding.assert_called_once_with(
            "openai", "text-embedding-ada-002", "query"
        )
        if cache_hit:
            mock_model_manager.assert_not_called()
            mock_cache_embedding.assert_not_called()
        else:
            mock_model_manager.assert_called_once_with(tenant_id="tenant123")
            mock_model_manager.return_value.get_model_instance.assert_called_once_with(
                tenant_id="tenant123",
                provider="openai",
                model_type=ModelType.TEXT_EMBEDDING,
                model="text-embedding-ada-002",
            )
            mock_cache_embedding.assert_called_once_with(
                mock_model_manager.return_value.get_model_instance.return_value
            )
            mock_cache_embedding.return_value.embed_query.assert_called_once_with("query")

    def test_cosine_ignores_full_text_score_and_uses_stored_vector(
        self,
        runner: WeightRerankRunner,
        weights: Weights,
        mock_model_manager: MagicMock,
        mock_cache_embedding: MagicMock,
    ) -> None:
        """A full-text relevance score (here BM25, above 1) is not a cosine similarity."""
        documents = [
            Document(
                page_content="bm25 hit",
                metadata={"score": 7.4, SCORE_FROM_FULL_TEXT_METADATA_KEY: True},
                vector=[0.0, 1.0],
            )
        ]
        mock_cache_embedding.get_cached_query_embedding.return_value = [1.0, 0.0]

        result = runner._calculate_cosine("tenant123", "query", documents, weights.vector_setting)

        assert result == pytest.approx([0.0])
        mock_model_manager.assert_not_called()
        mock_cache_embedding.assert_not_called()

    def test_cosine_embeds_full_text_hits_without_vectors_in_one_batch(
        self,
        runner: WeightRerankRunner,
        weights: Weights,
        mock_model_manager: MagicMock,
        mock_cache_embedding: MagicMock,
    ) -> None:
        """pgvector, Milvus, TiDB and others return full-text hits with a score but no vector."""
        documents = [
            Document(page_content="vector hit", metadata={"score": 0.82}),
            Document(page_content="ts_rank hit", metadata={"score": 0.06, SCORE_FROM_FULL_TEXT_METADATA_KEY: True}),
            Document(page_content="bm25 hit", metadata={"score": 7.4, SCORE_FROM_FULL_TEXT_METADATA_KEY: True}),
            Document(page_content="nan hit", metadata={"score": 3.1, SCORE_FROM_FULL_TEXT_METADATA_KEY: True}),
        ]
        mock_cache_embedding.get_cached_query_embedding.return_value = [1.0, 0.0]
        # CacheEmbedding yields None for a text whose embedding is unusable.
        mock_cache_embedding.return_value.embed_documents.return_value = [[1.0, 0.0], [0.6, 0.8], None]

        result = runner._calculate_cosine("tenant123", "query", documents, weights.vector_setting)

        assert result == pytest.approx([0.82, 1.0, 0.6, 0.0])
        mock_model_manager.assert_called_once_with(tenant_id="tenant123")
        mock_cache_embedding.return_value.embed_documents.assert_called_once_with(
            ["ts_rank hit", "bm25 hit", "nan hit"]
        )
        mock_cache_embedding.return_value.embed_query.assert_not_called()

    def test_full_text_score_does_not_dominate_weighted_hybrid_ranking(
        self,
        runner: WeightRerankRunner,
        mock_model_manager: MagicMock,
        mock_cache_embedding: MagicMock,
        extract_keywords: MagicMock,
    ) -> None:
        """Regression: Weighted Score hybrid search used a BM25 score as the vector score.

        doc1 is the vector hit closest to the query. doc2 is a full-text-only hit whose cosine
        similarity is 0.3; its BM25 score of 7.4 used to stand in for that similarity and push
        the fused score to 4.84, ranking it first.
        """
        documents = [
            Document(page_content="semantic match", metadata={"doc_id": "doc1", "score": 0.82}, provider="dify"),
            Document(
                page_content="keyword match",
                metadata={"doc_id": "doc2", "score": 7.4, SCORE_FROM_FULL_TEXT_METADATA_KEY: True},
                provider="dify",
            ),
        ]
        # Same keyword set, so both keyword similarities are 1.0.
        extract_keywords.side_effect = None
        extract_keywords.return_value = {"python"}
        mock_cache_embedding.get_cached_query_embedding.return_value = [1.0, 0.0]
        mock_cache_embedding.return_value.embed_documents.return_value = [[0.3, 0.91**0.5]]

        result = runner.run(query="python", documents=documents)

        assert [doc.metadata["doc_id"] for doc in result] == ["doc1", "doc2"]
        assert result[0].metadata["score"] == pytest.approx(0.6 * 0.82 + 0.4 * 1.0)
        assert result[1].metadata["score"] == pytest.approx(0.6 * 0.3 + 0.4 * 1.0)
        assert SCORE_FROM_FULL_TEXT_METADATA_KEY not in result[1].metadata
        mock_model_manager.assert_called_once_with(tenant_id="tenant123")
        mock_cache_embedding.return_value.embed_documents.assert_called_once_with(["keyword match"])

    def test_zero_vector_weight_skips_embedding(
        self, mock_model_manager: MagicMock, mock_cache_embedding: MagicMock, extract_keywords: MagicMock
    ) -> None:
        """A zero vector weight discards the semantic score, so no embedding may be resolved for it."""
        weights = Weights(
            vector_setting=VectorSetting(
                vector_weight=0.0,
                embedding_provider_name="openai",
                embedding_model_name="text-embedding-ada-002",
            ),
            keyword_setting=KeywordSetting(keyword_weight=1.0),
        )
        runner = WeightRerankRunner(tenant_id="tenant123", weights=weights)
        documents = [
            Document(page_content="semantic match", metadata={"doc_id": "doc1", "score": 0.82}, provider="dify"),
            Document(
                page_content="keyword match",
                metadata={"doc_id": "doc2", "score": 7.4, SCORE_FROM_FULL_TEXT_METADATA_KEY: True},
                provider="dify",
            ),
        ]
        extract_keywords.side_effect = None
        extract_keywords.return_value = {"python"}

        result = runner.run(query="python", documents=documents)

        assert [doc.metadata["score"] for doc in result] == pytest.approx([1.0, 1.0])
        assert all(SCORE_FROM_FULL_TEXT_METADATA_KEY not in doc.metadata for doc in result)
        mock_model_manager.assert_not_called()
        mock_cache_embedding.assert_not_called()
        mock_cache_embedding.get_cached_query_embedding.assert_not_called()

    @pytest.mark.usefixtures("extract_keywords")
    def test_keyword_score_is_tf_idf_cosine_similarity(self, runner: WeightRerankRunner) -> None:
        documents = [_document("a b"), _document("a a a"), _document("")]

        scores = runner._calculate_keyword_score("a a b unknown", documents)

        # Worked by hand: idf(a) = ln(4/3) + 1 and idf(b) = ln(4/2) + 1, so the query vector is
        # (2 * idf(a), idf(b)) and the documents are (idf(a), idf(b)), (3 * idf(a), 0) and the zero vector.
        assert scores == pytest.approx([0.943085997, 0.835591542, 0.0])
        assert [document.metadata["keywords"] for document in documents] == [["a", "b"], ["a", "a", "a"], []]

    @pytest.mark.usefixtures("extract_keywords")
    @pytest.mark.parametrize(
        ("score_threshold", "top_n", "expected"),
        [
            pytest.param(None, None, [("both", 0.7), ("vector", 0.54), ("keyword", 0.46)], id="unlimited"),
            pytest.param(0.5, None, [("both", 0.7), ("vector", 0.54)], id="threshold"),
            pytest.param(None, 1, [("both", 0.7)], id="top-n"),
        ],
    )
    def test_combines_weighted_scores_with_threshold_and_top_n(
        self,
        runner: WeightRerankRunner,
        score_threshold: float | None,
        top_n: int | None,
        expected: list[tuple[str, float]],
    ) -> None:
        documents = [
            _document("query", doc_id="keyword", score=0.1),
            _document("other", doc_id="vector", score=0.9),
            _document("query", doc_id="both", score=0.5),
        ]

        result = runner.run("query", documents, score_threshold=score_threshold, top_n=top_n)

        assert [doc.metadata["doc_id"] for doc in result] == [doc_id for doc_id, _ in expected]
        assert [doc.metadata["score"] for doc in result] == pytest.approx([score for _, score in expected])

    @pytest.mark.usefixtures("extract_keywords")
    def test_deduplicates_per_dataset(self, runner: WeightRerankRunner) -> None:
        external = _document("external", provider="external", score=0.1)
        documents = [
            _document("first in A", doc_id="shared", dataset_id="dataset-a", score=0.9),
            _document("duplicate in A", doc_id="shared", dataset_id="dataset-a", score=0.8),
            _document(
                "from B", doc_id="shared", dataset_id="dataset-a", _retrieval_source_dataset_id="dataset-b", score=0.7
            ),
            _document("from C", doc_id="shared", dataset_id="dataset-c", score=0.5),
            external,
            external,
        ]

        result = runner.run("query", documents)

        assert [doc.page_content for doc in result] == ["first in A", "from B", "from C", "external"]

    @pytest.mark.parametrize(
        ("score_threshold", "top_n", "expected"),
        [
            pytest.param(None, None, [("dataset-a", 0.91), ("dataset-b", 0.73), ("dataset-c", 0.2)], id="unlimited"),
            pytest.param(0.73, None, [("dataset-a", 0.91), ("dataset-b", 0.73)], id="threshold-is-inclusive"),
            pytest.param(None, 1, [("dataset-a", 0.91)], id="top-n"),
        ],
    )
    def test_image_query_uses_vector_scores_without_text_embedding_or_keyword_reranking(
        self,
        runner: WeightRerankRunner,
        mock_model_manager: MagicMock,
        mock_cache_embedding: MagicMock,
        extract_keywords: MagicMock,
        score_threshold: float | None,
        top_n: int | None,
        expected: list[tuple[str, float]],
    ) -> None:
        documents = [
            _document(
                "image",
                doc_id="shared-attachment",
                doc_type=DocType.IMAGE,
                _retrieval_source_dataset_id=dataset_id,
                score=score,
            )
            for dataset_id, score in [
                ("dataset-b", 0.73),
                ("dataset-a", 0.91),
                ("dataset-a", 0.89),
                ("dataset-c", 0.2),
            ]
        ]
        documents.append(_document("unscored image", doc_id="unscored", doc_type=DocType.IMAGE))

        result = runner.run(
            "query-image-id",
            documents,
            score_threshold=score_threshold,
            top_n=top_n,
            query_type=QueryType.IMAGE_QUERY,
        )

        assert [(doc.metadata["_retrieval_source_dataset_id"], doc.metadata["score"]) for doc in result] == expected
        mock_model_manager.assert_not_called()
        mock_cache_embedding.assert_not_called()
        extract_keywords.assert_not_called()

    def test_text_query_excludes_image_candidates_from_keyword_and_embedding_work(
        self,
        runner: WeightRerankRunner,
        mock_model_manager: MagicMock,
        mock_cache_embedding: MagicMock,
        extract_keywords: MagicMock,
    ) -> None:
        documents = [
            _document("image description", doc_id="image-node", doc_type=DocType.IMAGE, score=0.95),
            _document("text content", doc_id="text-node", doc_type=DocType.TEXT, score=0.8),
        ]

        result = runner.run("query", documents)

        assert [document.metadata["doc_id"] for document in result] == ["text-node"]
        assert extract_keywords.call_args_list == [call("query", None), call("text content", None)]
        mock_model_manager.assert_not_called()
        mock_cache_embedding.assert_not_called()


class TestRerankRunnerFactory:
    """Runner types arrive as the plain strings stored in retrieval settings."""

    def test_creates_reranking_model_runner(self, mock_model_instance: MagicMock, sqlite_session: Session) -> None:
        runner = RerankRunnerFactory.create_rerank_runner(
            "reranking_model",
            rerank_model_instance=mock_model_instance,
            tenant_id=TENANT_ID,
            session_factory=sessionmaker(bind=sqlite_session.get_bind()),
            dataset_document_filters=DATASET_DOCUMENT_FILTERS,
        )
        assert isinstance(runner, RerankModelRunner)
        assert runner.rerank_model_instance is mock_model_instance

    def test_creates_weighted_score_runner(self) -> None:
        weights = Weights(
            vector_setting=VectorSetting(vector_weight=0.7, embedding_provider_name="p", embedding_model_name="m"),
            keyword_setting=KeywordSetting(keyword_weight=0.3),
        )
        runner = RerankRunnerFactory.create_rerank_runner("weighted_score", tenant_id=TENANT_ID, weights=weights)
        assert isinstance(runner, WeightRerankRunner)
        assert (runner.tenant_id, runner.weights) == (TENANT_ID, weights)

    def test_rejects_unknown_runner_type(self) -> None:
        with pytest.raises(ValueError, match="Unknown runner type: invalid_type"):
            RerankRunnerFactory.create_rerank_runner("invalid_type")
