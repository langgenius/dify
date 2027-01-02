from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, Self

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session, sessionmaker

import core.rag.rerank.rerank_model as rerank_model_module
import core.rag.rerank.weight_rerank as weight_rerank_module
from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.app.file_access import FileAccessScope, bind_file_access_scope
from core.entities.provider_configuration import ProviderModelBundle
from core.model_manager import ModelInstance
from core.rag.index_processor.constant.doc_type import DocType
from core.rag.index_processor.constant.query_type import QueryType
from core.rag.models.document import Document
from core.rag.rerank.entity.weight import KeywordSetting, VectorSetting, Weights
from core.rag.rerank.rerank_factory import RerankRunnerFactory
from core.rag.rerank.rerank_model import RerankModelRunner
from core.rag.rerank.weight_rerank import WeightRerankRunner
from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from graphon.model_runtime.entities.model_entities import AIModelEntity, ModelFeature, ModelType
from graphon.model_runtime.entities.provider_entities import ProviderEntity
from graphon.model_runtime.entities.rerank_entities import MultimodalRerankInput, RerankDocument, RerankResult
from graphon.model_runtime.model_providers.base.rerank_model import RerankModel
from models.model import UploadFile
from tests.helpers.unit.core.model_fixtures import make_model_config, make_model_instance

TENANT_ID: Final[str] = "00000000-0000-0000-0000-000000000001"
QUERY_FILE_ID: Final[str] = "00000000-0000-0000-0000-000000000003"
DATASET_DOCUMENT_FILTERS: Final[Mapping[str, Sequence[str] | None]] = {"dataset-id": None}


@dataclass(frozen=True, slots=True)
class _TextRerankCall:
    query: str
    docs: list[str]
    score_threshold: float | None
    top_n: int | None


@dataclass(frozen=True, slots=True)
class _MultimodalRerankCall:
    query: MultimodalRerankInput
    docs: list[MultimodalRerankInput]
    score_threshold: float | None
    top_n: int | None


@dataclass(frozen=True, slots=True)
class _ResolveAttachmentsCall:
    tenant_id: str
    attachment_ids: tuple[str, ...]
    dataset_document_filters: Mapping[str, Sequence[str] | None]


@dataclass(frozen=True, slots=True)
class _ModelInstanceRequest:
    tenant_id: str
    provider: str
    model_type: ModelType
    model: str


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


class _RecordingRerankRuntime:
    """In-memory RerankModelRuntime that serves a configurable schema and records invocations.

    Preconditions: ``schema`` is a valid RERANK ``AIModelEntity``; callers set ``text_result`` or
    ``multimodal_result`` before invoking the runner when non-empty scores are expected.
    Postconditions: ``get_model_schema`` returns ``schema``; ``invoke_rerank`` and
    ``invoke_multimodal_rerank`` record call arguments in invocation order and return the
    configured ``RerankResult``.
    """

    def __init__(self, schema: AIModelEntity) -> None:
        self.schema = schema
        self.text_result = _rerank_result()
        self.multimodal_result = _rerank_result()
        self.on_multimodal_rerank: Callable[[], None] | None = None
        self.text_calls: list[_TextRerankCall] = []
        self.multimodal_calls: list[_MultimodalRerankCall] = []

    def fetch_model_providers(self) -> Sequence[ProviderEntity]:
        raise NotImplementedError

    def get_provider_icon(self, *, provider: str, icon_type: str, lang: str) -> tuple[bytes, str]:
        raise NotImplementedError

    def validate_provider_credentials(self, *, provider: str, credentials: Mapping[str, object]) -> None:
        raise NotImplementedError

    def validate_model_credentials(
        self,
        *,
        provider: str,
        model_type: ModelType,
        model: str,
        credentials: Mapping[str, object],
    ) -> None:
        raise NotImplementedError

    def get_model_schema(
        self,
        *,
        provider: str,
        model_type: ModelType,
        model: str,
        credentials: Mapping[str, object],
    ) -> AIModelEntity | None:
        del provider, model_type, model, credentials
        return self.schema

    def invoke_rerank(
        self,
        *,
        provider: str,
        model: str,
        credentials: Mapping[str, object],
        query: str,
        docs: list[str],
        score_threshold: float | None,
        top_n: int | None,
        request_metadata: Mapping[str, object] | None = None,
    ) -> RerankResult:
        del provider, model, credentials, request_metadata
        self.text_calls.append(
            _TextRerankCall(
                query=query,
                docs=list(docs),
                score_threshold=score_threshold,
                top_n=top_n,
            )
        )
        return self.text_result

    def invoke_multimodal_rerank(
        self,
        *,
        provider: str,
        model: str,
        credentials: Mapping[str, object],
        query: MultimodalRerankInput,
        docs: list[MultimodalRerankInput],
        score_threshold: float | None,
        top_n: int | None,
        request_metadata: Mapping[str, object] | None = None,
    ) -> RerankResult:
        del provider, model, credentials, request_metadata
        if self.on_multimodal_rerank is not None:
            self.on_multimodal_rerank()
        self.multimodal_calls.append(
            _MultimodalRerankCall(
                query=query,
                docs=list(docs),
                score_threshold=score_threshold,
                top_n=top_n,
            )
        )
        return self.multimodal_result


class _RecordingModelManagerState:
    """Record ``ModelManager.for_tenant`` and ``get_model_instance`` calls for weighted rerank tests.

    Preconditions: ``embedding_model_instance`` is a real ``ModelInstance`` returned on lookup.
    Postconditions: ``for_tenant_calls`` and ``instance_requests`` preserve call order without
    mutating the production ``ModelManager`` class.
    """

    def __init__(self, embedding_model_instance: ModelInstance) -> None:
        self.embedding_model_instance = embedding_model_instance
        self.for_tenant_calls: list[str] = []
        self.instance_requests: list[_ModelInstanceRequest] = []

    def build_cls(self) -> type[object]:
        state = self

        class _FakeModelManager:
            @classmethod
            def for_tenant(cls, *, tenant_id: str) -> Self:
                state.for_tenant_calls.append(tenant_id)
                return cls()

            def get_model_instance(
                self,
                *,
                tenant_id: str,
                provider: str,
                model_type: ModelType,
                model: str,
            ) -> ModelInstance:
                state.instance_requests.append(
                    _ModelInstanceRequest(
                        tenant_id=tenant_id,
                        provider=provider,
                        model_type=model_type,
                        model=model,
                    )
                )
                return state.embedding_model_instance

        return _FakeModelManager


class _RecordingCacheEmbeddingState:
    """Record ``CacheEmbedding`` cache lookups, instantiations, and ``embed_query`` calls.

    Preconditions: ``cached_query_embedding`` is ``None`` on cache miss or a vector on cache hit;
    ``embedded_query_vector`` is the vector returned when ``embed_query`` runs.
    Postconditions: ``cache_lookups``, ``constructed_models``, and ``embedded_queries`` preserve
    invocation order.
    """

    def __init__(self) -> None:
        self.cached_query_embedding: list[float] | None = None
        self.embedded_query_vector: list[float] = []
        self.cache_lookups: list[tuple[str, str, str]] = []
        self.constructed_models: list[ModelInstance] = []
        self.embedded_queries: list[str] = []

    def build_cls(self) -> type[object]:
        state = self

        class _FakeCacheEmbedding:
            def __init__(self, model_instance: ModelInstance) -> None:
                state.constructed_models.append(model_instance)

            @classmethod
            def get_cached_query_embedding(cls, provider: str, model_name: str, text: str) -> list[float] | None:
                state.cache_lookups.append((provider, model_name, text))
                return state.cached_query_embedding

            def embed_query(self, text: str) -> list[float]:
                state.embedded_queries.append(text)
                return state.embedded_query_vector

        return _FakeCacheEmbedding


class _RecordingKeywordHandler:
    """Treat each whitespace-separated word as a keyword and record extraction calls.

    Preconditions: ``text`` is a string and ``max_keywords_per_chunk`` is an optional integer bound.
    Postconditions: ``calls`` records each ``(text, max_keywords_per_chunk)`` pair in order and
    returns whitespace-split tokens.
    """

    def __init__(self) -> None:
        self.calls: list[tuple[str, int | None]] = []

    def extract_keywords(self, text: str, max_keywords_per_chunk: int | None = 10) -> list[str]:
        self.calls.append((text, max_keywords_per_chunk))
        return text.split()


@pytest.fixture
def rerank_runtime() -> _RecordingRerankRuntime:
    """Build an in-memory rerank model runtime with an empty initial feature set."""
    config = make_model_config(provider="test-provider", model="test-model", mode="chat")
    schema = config.model_schema.model_copy(update={"model_type": ModelType.RERANK, "features": []})
    return _RecordingRerankRuntime(schema=schema)


@pytest.fixture
def rerank_model_instance(rerank_runtime: _RecordingRerankRuntime) -> ModelInstance:
    """Build a real ModelInstance backed by the in-memory recording rerank runtime."""
    config = make_model_config(provider="test-provider", model="test-model", mode="chat")
    configuration = config.provider_model_bundle.configuration
    configuration.provider.supported_model_types = [ModelType.RERANK]
    return ModelInstance(
        provider_model_bundle=ProviderModelBundle(
            configuration=configuration,
            model_type_instance=RerankModel(
                provider_schema=configuration.provider,
                model_runtime=rerank_runtime,
            ),
        ),
        model=config.model,
        credentials={},
    )


@pytest.fixture
def rerank_runner(rerank_model_instance: ModelInstance, sqlite_session: Session) -> RerankModelRunner:
    return RerankModelRunner(
        rerank_model_instance=rerank_model_instance,
        tenant_id=TENANT_ID,
        session_factory=sessionmaker(bind=sqlite_session.get_bind()),
        dataset_document_filters=DATASET_DOCUMENT_FILTERS,
    )


class TestRerankModelRunner:
    def test_sorts_by_model_score_without_changing_source_documents(
        self, rerank_runner: RerankModelRunner, rerank_runtime: _RecordingRerankRuntime
    ) -> None:
        documents = [
            _document("python", doc_id="doc1", tags=["wiki"]),
            _document("java", doc_id="doc2", doc_type=DocType.TEXT),
            _document("c++", provider="external", source="web"),
        ]
        rerank_runtime.text_result = _rerank_result(
            (0, "python text", 0.65), (2, "c++ text", 0.95), (1, "java text", 0.75)
        )

        result = rerank_runner.run("languages", documents, score_threshold=0.1, top_n=3)

        assert rerank_runtime.text_calls == [
            _TextRerankCall(
                query="languages",
                docs=["python", "java", "c++"],
                score_threshold=0.1,
                top_n=3,
            )
        ]
        assert [(doc.page_content, doc.provider, doc.metadata) for doc in result] == [
            ("c++ text", "external", {"source": "web", "score": 0.95}),
            ("java text", "dify", {"doc_id": "doc2", "doc_type": DocType.TEXT, "score": 0.75}),
            ("python text", "dify", {"doc_id": "doc1", "tags": ["wiki"], "score": 0.65}),
        ]
        assert documents[0].page_content == "python"
        assert documents[0].metadata == {"doc_id": "doc1", "tags": ["wiki"]}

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
        rerank_runtime: _RecordingRerankRuntime,
        score_threshold: float | None,
        top_n: int | None,
        expected: list[float],
    ) -> None:
        scores = [0.9, 0.5, 0.0, -0.1]
        documents = [_document(f"doc{index}", doc_id=f"doc{index}") for index in range(len(scores))]
        rerank_runtime.text_result = _rerank_result(
            *((index, f"doc{index}", score) for index, score in enumerate(scores))
        )

        result = rerank_runner.run("query", documents, score_threshold=score_threshold, top_n=top_n)

        assert [doc.metadata["score"] for doc in result] == expected

    def test_deduplicates_per_dataset_and_skips_images(
        self, rerank_runner: RerankModelRunner, rerank_runtime: _RecordingRerankRuntime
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
        rerank_runtime.text_result = _rerank_result(
            (0, "first in A", 0.9), (1, "from B", 0.8), (2, "from C", 0.7), (3, "external", 0.6)
        )

        result = rerank_runner.run("query", documents)

        expected = ["first in A", "from B", "from C", "external"]
        assert len(rerank_runtime.text_calls) == 1
        assert rerank_runtime.text_calls[0].docs == expected
        assert [doc.page_content for doc in result] == expected


class TestRerankModelRunnerMultimodal:
    @pytest.fixture(autouse=True)
    def _enable_vision(self, rerank_runtime: _RecordingRerankRuntime) -> None:
        rerank_runtime.schema.features = [ModelFeature.VISION]

    def test_image_query_without_vision_support_returns_original_documents(
        self, rerank_runner: RerankModelRunner, rerank_runtime: _RecordingRerankRuntime
    ) -> None:
        rerank_runtime.schema.features = []
        documents = [_document("doc", doc_id="doc1")]

        result = rerank_runner.run(QUERY_FILE_ID, documents, query_type=QueryType.IMAGE_QUERY)

        assert result == documents
        assert rerank_runtime.text_calls == []
        assert rerank_runtime.multimodal_calls == []

    @pytest.mark.parametrize("include_text", [False, True])
    def test_vision_model_ranks_authorized_images_for_text_queries(
        self,
        rerank_runner: RerankModelRunner,
        rerank_runtime: _RecordingRerankRuntime,
        monkeypatch: pytest.MonkeyPatch,
        include_text: bool,
    ) -> None:
        text = _document("guide", doc_id="text")
        image = _document("diagram", doc_id="image", doc_type=DocType.IMAGE)
        unavailable = _document("diagram", doc_id="other", doc_type=DocType.IMAGE)
        documents = [text, unavailable, image, image] if include_text else [unavailable, image]
        rerank_runtime.multimodal_result = _rerank_result((1 if include_text else 0, "diagram", 0.93))

        resolve_calls: list[_ResolveAttachmentsCall] = []
        loaded_keys: list[str] = []

        def resolve_attachments(
            *,
            tenant_id: str,
            attachment_ids: Sequence[str],
            dataset_document_filters: Mapping[str, Sequence[str] | None],
            session: Session,
        ) -> dict[str, str]:
            del session
            resolve_calls.append(
                _ResolveAttachmentsCall(
                    tenant_id=tenant_id,
                    attachment_ids=tuple(attachment_ids),
                    dataset_document_filters=dataset_document_filters,
                )
            )
            return {"image": "diagram.png"}

        def load_once(file_key: str) -> bytes:
            loaded_keys.append(file_key)
            return b"png"

        monkeypatch.setattr(rerank_model_module, "get_authorized_retrieval_attachment_file_keys", resolve_attachments)
        monkeypatch.setattr(rerank_model_module.storage, "load_once", load_once)

        ranked = rerank_runner.run("show wiring", documents, score_threshold=0.7, top_n=1)

        assert [(doc.metadata["doc_id"], doc.metadata["score"]) for doc in ranked] == [("image", 0.93)]
        assert len(resolve_calls) == 1
        assert resolve_calls[0].tenant_id == TENANT_ID
        assert resolve_calls[0].dataset_document_filters == DATASET_DOCUMENT_FILTERS
        assert set(resolve_calls[0].attachment_ids) == {"image", "other"}
        assert loaded_keys == ["diagram.png"]
        assert rerank_runtime.text_calls == []
        text_inputs: list[MultimodalRerankInput] = (
            [{"content": "guide", "content_type": DocType.TEXT}] if include_text else []
        )
        assert rerank_runtime.multimodal_calls == [
            _MultimodalRerankCall(
                query={"content": "show wiring", "content_type": DocType.TEXT},
                docs=[*text_inputs, {"content": "cG5n", "content_type": DocType.IMAGE}],
                score_threshold=0.7,
                top_n=1,
            )
        ]

    def test_text_query_falls_back_to_text_when_no_image_is_authorized(
        self,
        rerank_runner: RerankModelRunner,
        rerank_runtime: _RecordingRerankRuntime,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        documents = [
            _document("image", doc_id="unauthorized-image", doc_type=DocType.IMAGE),
            _document("text", doc_id="text", doc_type=DocType.TEXT),
        ]
        rerank_runtime.text_result = _rerank_result((0, "text", 0.8))
        loaded_keys: list[str] = []

        def load_once(file_key: str) -> bytes:
            loaded_keys.append(file_key)
            return b""

        monkeypatch.setattr(rerank_model_module.storage, "load_once", load_once)

        result = rerank_runner.run("python", documents, score_threshold=0.2, top_n=2)

        assert [doc.metadata["doc_id"] for doc in result] == ["text"]
        assert loaded_keys == []
        assert rerank_runtime.text_calls == [
            _TextRerankCall(query="python", docs=["text"], score_threshold=0.2, top_n=2)
        ]
        assert rerank_runtime.multimodal_calls == []

    def test_image_query_sends_deduplicated_text_and_external_candidates(
        self,
        rerank_runner: RerankModelRunner,
        rerank_runtime: _RecordingRerankRuntime,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _add_query_file(sqlite_session)
        text = _document("text", doc_id="text", doc_type=DocType.TEXT)
        external = _document("external", provider="external")
        typed_external = _document("typed external", provider="external", doc_type=DocType.IMAGE)
        rerank_result = _rerank_result((0, "text", 0.77))
        rerank_runtime.multimodal_result = rerank_result
        loaded_keys: list[str] = []

        def load_once(file_key: str) -> bytes:
            loaded_keys.append(file_key)
            return b"png"

        monkeypatch.setattr(rerank_model_module.storage, "load_once", load_once)

        result, unique_documents = rerank_runner.fetch_multimodal_rerank(
            query=QUERY_FILE_ID,
            documents=[text, text, external, external, typed_external],
            score_threshold=0.2,
            top_n=2,
            query_type=QueryType.IMAGE_QUERY,
        )

        assert result == rerank_result
        assert unique_documents == [text, external, typed_external]
        assert loaded_keys == ["query-image-key"]
        assert rerank_runtime.multimodal_calls == [
            _MultimodalRerankCall(
                query={"content": "cG5n", "content_type": DocType.IMAGE},
                docs=[
                    {"content": "text", "content_type": DocType.TEXT},
                    {"content": "external", "content_type": DocType.TEXT},
                    {"content": "typed external", "content_type": DocType.IMAGE},
                ],
                score_threshold=0.2,
                top_n=2,
            )
        ]

    def test_scores_every_dataset_source_for_a_shared_attachment(
        self,
        rerank_runner: RerankModelRunner,
        rerank_runtime: _RecordingRerankRuntime,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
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
        rerank_runtime.multimodal_result = _rerank_result((0, "shared image", 0.82))
        resolve_calls: list[_ResolveAttachmentsCall] = []
        blobs = iter([b"shared-image-bytes", b"query-image-bytes"])
        loaded_keys: list[str] = []

        def resolve_attachments(
            *,
            tenant_id: str,
            attachment_ids: Sequence[str],
            dataset_document_filters: Mapping[str, Sequence[str] | None],
            session: Session,
        ) -> dict[str, str]:
            del session
            resolve_calls.append(
                _ResolveAttachmentsCall(
                    tenant_id=tenant_id,
                    attachment_ids=tuple(attachment_ids),
                    dataset_document_filters=dataset_document_filters,
                )
            )
            return {"shared-attachment": "shared-image-key"}

        def load_once(file_key: str) -> bytes:
            loaded_keys.append(file_key)
            return next(blobs)

        monkeypatch.setattr(rerank_model_module, "get_authorized_retrieval_attachment_file_keys", resolve_attachments)
        monkeypatch.setattr(rerank_model_module.storage, "load_once", load_once)

        result = rerank_runner.run(QUERY_FILE_ID, documents, query_type=QueryType.IMAGE_QUERY)

        assert resolve_calls == [
            _ResolveAttachmentsCall(
                tenant_id=TENANT_ID,
                attachment_ids=("shared-attachment",),
                dataset_document_filters=DATASET_DOCUMENT_FILTERS,
            )
        ]
        assert loaded_keys == ["shared-image-key", "query-image-key"]
        assert len(rerank_runtime.multimodal_calls) == 1
        assert len(rerank_runtime.multimodal_calls[0].docs) == 1
        assert [
            (doc.metadata["_retrieval_source_dataset_id"], doc.metadata["document_id"], doc.metadata["score"])
            for doc in result
        ] == [("dataset-a", "document-a", 0.82), ("dataset-b", "document-b", 0.82)]

    def test_closes_metadata_session_before_storage_and_provider_io(
        self,
        rerank_runner: RerankModelRunner,
        rerank_runtime: _RecordingRerankRuntime,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _add_query_file(sqlite_session)
        session_closed = False

        def mark_session_closed(session: Session, transaction: object) -> None:
            del transaction
            nonlocal session_closed
            if session is not sqlite_session:
                session_closed = True

        rerank_result = _rerank_result()
        rerank_runtime.multimodal_result = rerank_result

        def load_after_session_close(_key: str) -> bytes:
            assert session_closed
            return b"query-image-bytes"

        def invoke_after_session_close() -> None:
            assert session_closed

        rerank_runtime.on_multimodal_rerank = invoke_after_session_close
        monkeypatch.setattr(rerank_model_module.storage, "load_once", load_after_session_close)
        event.listen(Session, "after_transaction_end", mark_session_closed)
        try:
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
        self,
        rerank_runner: RerankModelRunner,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _add_query_file(sqlite_session, tenant_id="00000000-0000-0000-0000-000000000099")
        loaded_keys: list[str] = []

        def load_once(file_key: str) -> bytes:
            loaded_keys.append(file_key)
            return b""

        monkeypatch.setattr(rerank_model_module.storage, "load_once", load_once)

        with pytest.raises(ValueError, match="Upload file not found for query"):
            rerank_runner.run(QUERY_FILE_ID, [], query_type=QueryType.IMAGE_QUERY)

        assert loaded_keys == []

    def test_query_image_of_another_end_user_is_rejected_before_storage_io(
        self,
        rerank_runner: RerankModelRunner,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _add_query_file(sqlite_session, created_by_role=CreatorUserRole.END_USER)
        scope = FileAccessScope(
            tenant_id=TENANT_ID,
            user_id="00000000-0000-0000-0000-000000000095",
            user_from=UserFrom.END_USER,
            invoke_from=InvokeFrom.SERVICE_API,
        )
        loaded_keys: list[str] = []

        def load_once(file_key: str) -> bytes:
            loaded_keys.append(file_key)
            return b""

        monkeypatch.setattr(rerank_model_module.storage, "load_once", load_once)

        with (
            bind_file_access_scope(scope),
            pytest.raises(ValueError, match="Upload file not found for query"),
        ):
            rerank_runner.run(QUERY_FILE_ID, [], query_type=QueryType.IMAGE_QUERY)

        assert loaded_keys == []

    def test_unsupported_query_type_is_rejected(self, rerank_runner: RerankModelRunner) -> None:
        with pytest.raises(ValueError, match="is not supported"):
            # Intentionally pass an invalid runtime value to verify the defensive enum check.
            rerank_runner.fetch_multimodal_rerank(
                query="python",
                documents=[],
                query_type="unsupported_query_type",  # pyrefly: ignore[bad-argument-type]
            )


class TestWeightRerankRunner:
    @pytest.fixture
    def model_manager_state(self, monkeypatch: pytest.MonkeyPatch) -> _RecordingModelManagerState:
        embedding_model = make_model_instance(provider="openai", model="text-embedding-ada-002")
        state = _RecordingModelManagerState(embedding_model)
        monkeypatch.setattr(weight_rerank_module, "ModelManager", state.build_cls())
        return state

    @pytest.fixture
    def cache_embedding_state(self, monkeypatch: pytest.MonkeyPatch) -> _RecordingCacheEmbeddingState:
        state = _RecordingCacheEmbeddingState()
        monkeypatch.setattr(weight_rerank_module, "CacheEmbedding", state.build_cls())
        return state

    @pytest.fixture
    def extract_keywords(self, monkeypatch: pytest.MonkeyPatch) -> _RecordingKeywordHandler:
        """Treat each whitespace-separated word as a keyword."""
        handler = _RecordingKeywordHandler()
        monkeypatch.setattr(weight_rerank_module, "JiebaKeywordTableHandler", lambda: handler)
        return handler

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
        model_manager_state: _RecordingModelManagerState,
        cache_embedding_state: _RecordingCacheEmbeddingState,
    ) -> None:
        documents = [_document("content", score=score) for score in scores]

        result = runner._calculate_cosine("tenant123", "query", documents, weights.vector_setting)

        assert result == scores
        assert model_manager_state.for_tenant_calls == []
        assert model_manager_state.instance_requests == []
        assert cache_embedding_state.cache_lookups == []
        assert cache_embedding_state.constructed_models == []
        assert cache_embedding_state.embedded_queries == []

    @pytest.mark.parametrize("cache_hit", [True, False])
    def test_cosine_resolves_query_vector_once_for_mixed_documents(
        self,
        cache_hit: bool,
        runner: WeightRerankRunner,
        weights: Weights,
        model_manager_state: _RecordingModelManagerState,
        cache_embedding_state: _RecordingCacheEmbeddingState,
    ) -> None:
        documents = [
            Document(page_content="scored", metadata={"score": 0.25}),
            Document(page_content="orthogonal", metadata={"doc_id": "doc1"}, vector=[0.0, 1.0]),
            Document(page_content="scaled", vector=[3.0, 4.0]),
        ]
        query_vector = [2.0, 0.0]
        cache_embedding_state.cached_query_embedding = query_vector if cache_hit else None
        cache_embedding_state.embedded_query_vector = query_vector

        result = runner._calculate_cosine("tenant123", "query", documents, weights.vector_setting)

        assert result == pytest.approx([0.25, 0.0, 0.6])
        assert cache_embedding_state.cache_lookups == [("openai", "text-embedding-ada-002", "query")]
        if cache_hit:
            assert model_manager_state.for_tenant_calls == []
            assert model_manager_state.instance_requests == []
            assert cache_embedding_state.constructed_models == []
            assert cache_embedding_state.embedded_queries == []
        else:
            assert model_manager_state.for_tenant_calls == ["tenant123"]
            assert model_manager_state.instance_requests == [
                _ModelInstanceRequest(
                    tenant_id="tenant123",
                    provider="openai",
                    model_type=ModelType.TEXT_EMBEDDING,
                    model="text-embedding-ada-002",
                )
            ]
            assert cache_embedding_state.constructed_models == [model_manager_state.embedding_model_instance]
            assert cache_embedding_state.embedded_queries == ["query"]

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
        model_manager_state: _RecordingModelManagerState,
        cache_embedding_state: _RecordingCacheEmbeddingState,
        extract_keywords: _RecordingKeywordHandler,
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
        assert model_manager_state.for_tenant_calls == []
        assert model_manager_state.instance_requests == []
        assert cache_embedding_state.cache_lookups == []
        assert cache_embedding_state.constructed_models == []
        assert extract_keywords.calls == []

    def test_text_query_excludes_image_candidates_from_keyword_and_embedding_work(
        self,
        runner: WeightRerankRunner,
        model_manager_state: _RecordingModelManagerState,
        cache_embedding_state: _RecordingCacheEmbeddingState,
        extract_keywords: _RecordingKeywordHandler,
    ) -> None:
        documents = [
            _document("image description", doc_id="image-node", doc_type=DocType.IMAGE, score=0.95),
            _document("text content", doc_id="text-node", doc_type=DocType.TEXT, score=0.8),
        ]

        result = runner.run("query", documents)

        assert [document.metadata["doc_id"] for document in result] == ["text-node"]
        assert extract_keywords.calls == [("query", None), ("text content", None)]
        assert model_manager_state.for_tenant_calls == []
        assert model_manager_state.instance_requests == []
        assert cache_embedding_state.cache_lookups == []
        assert cache_embedding_state.constructed_models == []


class TestRerankRunnerFactory:
    """Runner types arrive as the plain strings stored in retrieval settings."""

    def test_creates_reranking_model_runner(
        self, rerank_model_instance: ModelInstance, sqlite_session: Session
    ) -> None:
        runner = RerankRunnerFactory.create_rerank_runner(
            "reranking_model",
            rerank_model_instance=rerank_model_instance,
            tenant_id=TENANT_ID,
            session_factory=sessionmaker(bind=sqlite_session.get_bind()),
            dataset_document_filters=DATASET_DOCUMENT_FILTERS,
        )
        assert isinstance(runner, RerankModelRunner)
        assert runner.rerank_model_instance is rerank_model_instance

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
