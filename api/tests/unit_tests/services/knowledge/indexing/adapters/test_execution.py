import json
import threading
from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import replace
from datetime import datetime
from typing import override
from unittest.mock import MagicMock, create_autospec, patch

import pytest
from flask import Flask
from sqlalchemy import Connection, Engine, event, inspect, select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import NotFound

from core.errors.error import LLMBadRequestError, ProviderTokenNotInitError, QuotaExceededError
from core.plugin.impl.exc import PluginDaemonClientSideError
from core.rag.datasource.keyword.jieba.jieba import Jieba
from core.rag.index_processor.constant.index_type import IndexStructureType, IndexTechniqueType
from core.rag.models.document import AttachmentDocument, ChildDocument
from core.rag.models.document import Document as IndexDocument
from domain.website_crawl.provider import WebsiteCrawlProvider
from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from models import Account
from models.dataset import Dataset, DatasetKeywordTable, DatasetProcessRule, Document, DocumentSegment
from models.enums import DataSourceType, IndexingStatus, ProcessRuleMode, SegmentStatus
from models.model import UploadFile
from repositories.knowledge.document_repository import SQLAlchemyDocumentRepository
from repositories.knowledge.segment_repository import SQLAlchemySegmentRepository
from services.data_source.website_crawl.contracts import CrawledPage
from services.data_source.website_crawl.pages import WebsitePageService
from services.entities.upload_file import CreatedUploadArtifact
from services.extraction.contracts import (
    DatasourceType,
    ExtractedImage,
    ExtractionResult,
    ExtractSetting,
    UploadFileExtractionInput,
)
from services.extraction.images import ExtractionImageWriter
from services.file_service import FileService
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.adapters.cleanup import clean_document_indexes
from services.knowledge.indexing.adapters.execution import IndexingExecutionAdapter
from services.knowledge.indexing.adapters.sources import CompositeStoredSourceResolver, WebsiteSourceAdapter
from services.knowledge.indexing.contracts import IndexingDocument
from services.knowledge.indexing.errors import DocumentIsPausedError
from services.knowledge.indexing.execution import DocumentIndexingService
from tests.helpers.unit.config_override import apply_config_overrides
from tests.unit_tests.repositories.knowledge.test_document_repository import _dataset, _document
from tests.unit_tests.services.data_source.website_crawl.conftest import CrawlWorld
from tests.unit_tests.services.knowledge.indexing.test_execution import _TestIndexingLock

MODULE = "services.knowledge.indexing.adapters.execution"
CLEANUP_MODULE = "services.knowledge.indexing.adapters.cleanup"


class _CommitUnknownSession(Session):
    @override
    def commit(self) -> None:
        super().commit()
        raise RuntimeError("commit result unknown")


class _NoopFileService(FileService):
    def __init__(self) -> None:
        pass

    @override
    def delete_file(self, *, tenant_id: str, file_id: str) -> None:
        del tenant_id, file_id


def _file_extract_setting() -> ExtractSetting:
    return ExtractSetting(
        datasource_type=DatasourceType.FILE,
        upload_file=UploadFileExtractionInput(
            id="source-upload",
            tenant_id="workspace-1",
            key="source/file.pdf",
            created_by="account-1",
        ),
    )


BackendFixture = tuple[
    IndexingExecutionAdapter,
    SQLAlchemyDocumentRepository,
    SQLAlchemySegmentRepository,
    MagicMock,
    IndexingDocument,
    MagicMock,
]


@pytest.fixture
def website_pages() -> WebsitePageService:
    return CrawlWorld().pages


@pytest.fixture
def backend(
    sqlite_session_factory: sessionmaker[Session], website_pages: WebsitePageService
) -> Iterator[BackendFixture]:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [_dataset("dataset-1", "workspace-1"), _document("document-1", status=IndexingStatus.SPLITTING)]
        )
    documents = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    segments = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    sources = MagicMock()
    sources.resolve.return_value = ExtractSetting(datasource_type=DatasourceType.WEBSITE)
    adapter = IndexingExecutionAdapter(
        session_factory=sqlite_session_factory,
        documents=documents,
        segments=segments,
        sources=sources,
        files=MagicMock(),
        website=website_pages,
    )
    ref = DatasetRef("workspace-1", "dataset-1").document("document-1")
    document = documents.get_indexing_document(ref)
    assert document is not None
    job = replace(document, processing_rule={"mode": "automatic", "rules": {}})
    with patch(f"{MODULE}.redis_client") as redis:
        redis.get.return_value = None
        yield adapter, documents, segments, sources, job, redis


@pytest.fixture
def active_transactions(sqlite_engine: Engine) -> Iterator[set[Connection]]:
    active: set[Connection] = set()

    def begin(connection: Connection) -> None:
        active.add(connection)

    def finish(connection: Connection) -> None:
        active.discard(connection)

    event.listen(sqlite_engine, "begin", begin)
    event.listen(sqlite_engine, "commit", finish)
    event.listen(sqlite_engine, "rollback", finish)
    try:
        yield active
    finally:
        event.remove(sqlite_engine, "begin", begin)
        event.remove(sqlite_engine, "commit", finish)
        event.remove(sqlite_engine, "rollback", finish)


@pytest.mark.parametrize("doc_form", [IndexStructureType.PARAGRAPH_INDEX, IndexStructureType.PARENT_CHILD_INDEX])
def test_vector_io_releases_transactions_and_preserves_chunk_structure(
    backend: BackendFixture,
    sqlite_session_factory: sessionmaker[Session],
    active_transactions: set[Connection],
    doc_form: IndexStructureType,
) -> None:
    adapter, documents, segments, _, job, _ = backend
    upload = UploadFile(
        tenant_id="workspace-1",
        storage_type=StorageType.LOCAL,
        key="image-workspace-1",
        name="image.png",
        size=1,
        extension="png",
        mime_type="image/png",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        created_at=datetime(2026, 1, 1),
        used=True,
    )
    with sqlite_session_factory.begin() as session:
        dataset = session.get_one(Dataset, "dataset-1")
        document = session.get_one(Document, "document-1")
        dataset.indexing_technique = IndexTechniqueType.HIGH_QUALITY
        dataset.is_multimodal = True
        document.doc_form = doc_form
        if doc_form == IndexStructureType.PARENT_CHILD_INDEX:
            rule = DatasetProcessRule(
                dataset_id=dataset.id,
                mode=ProcessRuleMode.HIERARCHICAL,
                rules='{"parent_mode": "paragraph"}',
                created_by="account-1",
            )
            rule.id = "hierarchical-rule"
            document.dataset_process_rule_id = rule.id
            session.add(rule)
        session.add(upload)
    indexing_document = replace(job, source=job.source._replace(document_model=doc_form))
    child = ChildDocument(page_content="child", metadata={"doc_id": "child-node", "doc_hash": "child-hash"})
    chunk = IndexDocument(
        page_content="parent",
        metadata={"doc_id": "node", "doc_hash": "hash"},
        children=[child] if doc_form == IndexStructureType.PARENT_CHILD_INDEX else None,
        attachments=[AttachmentDocument(page_content="image", metadata={"doc_id": upload.id, "doc_type": "image"})],
    )
    segments.save_for_indexing(indexing_document, [chunk], [5])
    get_files = adapter._files.get_files
    assert isinstance(get_files, MagicMock)
    get_files.return_value = {upload.id: upload}

    def external_call(*_args: object, **_kwargs: object) -> None:
        assert not active_transactions, "Index I/O must not hold a database transaction"

    vector_backend = MagicMock()
    vector_backend.create.side_effect = external_call
    vector_backend.create_multimodal.side_effect = external_call

    def vector_factory(*_args: object, **_kwargs: object) -> MagicMock:
        external_call()
        return vector_backend

    with Flask(__name__).app_context(), patch(f"{MODULE}.Vector", side_effect=vector_factory) as vector:
        vector.resolve_vector_type.side_effect = lambda *_args, **_kwargs: "qdrant"
        DocumentIndexingService(
            documents=documents,
            segments=segments,
            backend=adapter,
            indexing_locks=_TestIndexingLock(),
        ).run_in_indexing_status(indexing_document.ref)

    indexed_texts = vector_backend.create.call_args.args[0]
    assert [text.metadata["doc_id"] for text in indexed_texts] == [
        "child-node" if doc_form == IndexStructureType.PARENT_CHILD_INDEX else "node"
    ]
    indexed_images = vector_backend.create_multimodal.call_args.args[0]
    assert [image.metadata["doc_id"] for image in indexed_images] == [upload.id]
    assert indexed_images[0].metadata["dataset_id"] == indexing_document.ref.dataset.dataset_id
    assert indexed_images[0].metadata["document_id"] == indexing_document.ref.document_id
    assert vector_backend.create_multimodal.call_args.kwargs == {"upload_file_keys": {upload.id: upload.key}}
    assert segments.resume_indexing(indexing_document) == ([], 5)


@pytest.mark.parametrize("storage_type", ["database", "file"])
def test_keyword_io_releases_transactions_and_commits_before_unlocking(
    backend: BackendFixture,
    sqlite_session_factory: sessionmaker[Session],
    active_transactions: set[Connection],
    storage_type: str,
) -> None:
    adapter, _, segments, _, job, redis = backend
    original = json.dumps({"__type__": "keyword_table", "__data__": {"table": {"existing": ["old-node"]}}})
    with sqlite_session_factory.begin() as session:
        session.add(DatasetKeywordTable(dataset_id="dataset-1", data_source_type=storage_type, keyword_table=original))
    chunk = IndexDocument(page_content="hello", metadata={"doc_id": "node", "doc_hash": "hash"})
    segments.save_for_indexing(job, [chunk], [5])
    locked = False

    @contextmanager
    def dataset_lock() -> Generator[None]:
        nonlocal locked
        locked = True
        yield
        assert not active_transactions
        with sqlite_session_factory() as session:
            segment = session.scalar(select(DocumentSegment))
            assert segment is not None
            assert segment.keywords == ["hello"]
        locked = False

    redis.lock.side_effect = lambda *_args, **_kwargs: dataset_lock()

    def external_call(*_args: object, **_kwargs: object) -> None:
        assert locked
        assert not active_transactions, "Keyword I/O must not hold a database transaction"

    with (
        patch("core.rag.datasource.keyword.jieba.jieba.redis_client", redis),
        patch("core.rag.datasource.keyword.jieba.jieba.storage") as storage,
        patch("core.rag.datasource.keyword.jieba.jieba.JiebaKeywordTableHandler") as handler,
    ):
        storage.load_once.side_effect = lambda *_args: (external_call(), original.encode())[1]
        storage.exists.side_effect = lambda *_args: (external_call(), True)[1]
        storage.delete.side_effect = external_call
        storage.save.side_effect = external_call
        handler.return_value.extract_keywords.side_effect = lambda *_args: (external_call(), {"hello"})[1]
        adapter._process_chunk(Flask(__name__), job.ref, [chunk], True)

    assert not locked
    _, encoded = segments.get_keyword_table(job.ref.dataset)
    if storage_type == "file":
        encoded = storage.save.call_args.args[1]
    assert encoded is not None
    assert json.loads(encoded)["__data__"]["table"] == {"existing": ["old-node"], "hello": ["node"]}
    assert segments.resume_indexing(job) == ([], 5)


@pytest.mark.parametrize("resume", [False, True])
def test_parent_child_economy_indexes_children_and_completes_parent(
    backend: BackendFixture,
    sqlite_session_factory: sessionmaker[Session],
    active_transactions: set[Connection],
    monkeypatch: pytest.MonkeyPatch,
    resume: bool,
) -> None:
    from core.rag.datasource.keyword.jieba import jieba as jieba_module
    from core.rag.datasource.keyword.jieba.jieba import Jieba

    adapter, _, segments, _, job, _ = backend
    job = replace(job, source=job.source._replace(document_model=IndexStructureType.PARENT_CHILD_INDEX))
    with sqlite_session_factory.begin() as session:
        document = session.get(Document, job.ref.document_id)
        assert document is not None
        document.doc_form = IndexStructureType.PARENT_CHILD_INDEX
        rule = DatasetProcessRule(
            dataset_id="dataset-1",
            mode=ProcessRuleMode.HIERARCHICAL,
            rules='{"parent_mode":"full-doc","subchunk_segmentation":{"max_tokens":100}}',
            created_by="account-1",
        )
        session.add(rule)
        session.flush()
        document.dataset_process_rule_id = rule.id
    apply_config_overrides(monkeypatch, KEYWORD_DATA_SOURCE_TYPE="database")
    checking_indexing = True

    class KeywordExtractor:
        def extract_keywords(self, text: str, _keyword_number: int = 10) -> set[str]:
            if checking_indexing:
                assert not active_transactions
            return set(text.split())

    monkeypatch.setattr(jieba_module, "JiebaKeywordTableHandler", KeywordExtractor)
    chunk = IndexDocument(
        page_content="parent",
        metadata={"doc_id": "parent-node", "doc_hash": "parent-hash"},
        children=[ChildDocument(page_content="childword", metadata={"doc_id": "child-node", "doc_hash": "child-hash"})],
    )
    segments.save_for_indexing(job, [chunk], [5])
    if resume:
        saved, tokens = segments.resume_indexing(job)
        assert tokens == 5
        assert saved[0].children is not None
        assert [child.page_content for child in saved[0].children] == ["childword"]
        chunks = saved
    else:
        chunks = [chunk]

    with Flask(__name__).app_context():
        adapter.load(job, chunks)
    checking_indexing = False

    with sqlite_session_factory() as session:
        dataset = session.get(Dataset, "dataset-1")
        assert dataset is not None
        hits = Jieba(dataset).search("childword", session=session)
        assert [hit.page_content for hit in hits] == ["childword"]
        assert [hit.metadata["doc_id"] for hit in hits] == ["child-node"]
        parent = session.scalar(select(DocumentSegment))
        assert parent is not None
        assert parent.index_node_id == "parent-node"
        assert parent.status == SegmentStatus.COMPLETED
        assert not parent.keywords
    assert segments.resume_indexing(job) == ([], 5)


@pytest.mark.parametrize(
    ("mode", "expected_is_automatic"),
    [("automatic", True), ("hierarchical", True), ("custom", False)],
)
def test_extract_attaches_document_metadata_and_forwards_source_context(
    backend: BackendFixture,
    website_pages: WebsitePageService,
    mode: str,
    expected_is_automatic: bool,
) -> None:
    adapter, _, _, sources, job, _ = backend
    indexing_job = replace(job, processing_rule={"mode": mode, "rules": {}})
    text = IndexDocument(page_content="source")

    def extract(extract_setting: object, is_automatic: bool, **kwargs: object) -> ExtractionResult[IndexDocument]:
        assert extract_setting is sources.resolve.return_value
        assert is_automatic is expected_is_automatic
        assert kwargs["capture_source_version"] is True
        assert kwargs["image_writer"] is None
        assert kwargs["website_pages"] is website_pages
        return ExtractionResult(documents=[text])

    with patch(f"{MODULE}.ExtractProcessor.extract", side_effect=extract):
        assert adapter.extract(indexing_job).documents == [text]

    sources.resolve.assert_called_once_with(indexing_job.source)
    assert text.metadata == {"dataset_id": "dataset-1", "document_id": "document-1"}


def test_extract_failure_deletes_only_artifacts_known_not_to_have_entered_commit(
    backend: BackendFixture,
    sqlite_session_factory: sessionmaker[Session],
    website_pages: WebsitePageService,
) -> None:
    _, documents, segments, sources, document, _ = backend
    sources.resolve.return_value = _file_extract_setting()
    files = create_autospec(FileService, instance=True, spec_set=True)
    adapter = IndexingExecutionAdapter(
        session_factory=sqlite_session_factory,
        documents=documents,
        segments=segments,
        sources=sources,
        files=files,
        website=website_pages,
    )
    artifacts: list[CreatedUploadArtifact] = []

    def fail_extract(*_args: object, **kwargs: object) -> ExtractionResult[IndexDocument]:
        writer = kwargs["image_writer"]
        assert isinstance(writer, ExtractionImageWriter)
        writer.write(ExtractedImage(content=b"image", extension="png", mime_type="image/png"))
        artifacts.extend(writer.created_upload_artifacts)
        raise RuntimeError("extract failed")

    with patch(f"{MODULE}.ExtractProcessor.extract", side_effect=fail_extract), patch(f"{MODULE}.storage.save"):
        with pytest.raises(RuntimeError, match="extract failed"):
            adapter.extract(document)

    [artifact] = artifacts
    files.delete_uncommitted_artifact.assert_called_once_with(artifact=artifact)
    files.delete_file.assert_not_called()
    with sqlite_session_factory() as session:
        assert session.get(UploadFile, artifact.id) is None


def test_extract_retains_service_owned_image_evidence_after_parser_returns(
    backend: BackendFixture,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    adapter, _, _, sources, document, _ = backend
    sources.resolve.return_value = _file_extract_setting()

    def extract(*_args: object, **kwargs: object) -> ExtractionResult[IndexDocument]:
        writer = kwargs["image_writer"]
        assert isinstance(writer, ExtractionImageWriter)
        reference = writer.write(ExtractedImage(content=b"image", extension="png", mime_type="image/png"))
        return ExtractionResult(documents=[IndexDocument(page_content=f"![image]({reference.preview_url})")])

    with patch(f"{MODULE}.ExtractProcessor.extract", side_effect=extract), patch(f"{MODULE}.storage.save"):
        result = adapter.extract(document)

    [artifact] = result.created_upload_artifacts
    assert f"/files/{artifact.id}/file-preview" in result.documents[0].page_content
    with sqlite_session_factory() as session:
        upload = session.get(UploadFile, artifact.id)
        assert upload is not None
        assert upload.key == artifact.key


def test_extract_commit_failure_never_deletes_by_uncommitted_blob_key(
    backend: BackendFixture,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    website_pages: WebsitePageService,
) -> None:
    _, documents, segments, sources, document, _ = backend
    sources.resolve.return_value = _file_extract_setting()
    session_factory: sessionmaker[Session] = sessionmaker(
        bind=sqlite_engine, class_=_CommitUnknownSession, expire_on_commit=False
    )
    files = create_autospec(FileService, instance=True, spec_set=True)
    adapter = IndexingExecutionAdapter(
        session_factory=session_factory,
        documents=documents,
        segments=segments,
        sources=sources,
        files=files,
        website=website_pages,
    )
    artifacts: list[CreatedUploadArtifact] = []

    def extract(*_args: object, **kwargs: object) -> ExtractionResult[IndexDocument]:
        writer = kwargs["image_writer"]
        assert isinstance(writer, ExtractionImageWriter)
        writer.write(ExtractedImage(content=b"image", extension="png", mime_type="image/png"))
        artifacts.extend(writer.created_upload_artifacts)
        return ExtractionResult(documents=[IndexDocument(page_content="source")])

    with patch(f"{MODULE}.ExtractProcessor.extract", side_effect=extract), patch(f"{MODULE}.storage.save"):
        with pytest.raises(RuntimeError, match="commit result unknown"):
            adapter.extract(document)

    [artifact] = artifacts
    files.delete_file.assert_called_once_with(tenant_id="workspace-1", file_id=artifact.id)
    files.delete_uncommitted_artifact.assert_not_called()
    with sqlite_session_factory() as session:
        assert session.get(UploadFile, artifact.id) is not None


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (ProviderTokenNotInitError(), "Provider Token Not Init"),
        (ProviderTokenNotInitError("configure an embedding provider"), "configure an embedding provider"),
        (LLMBadRequestError("invalid model input"), "invalid model input"),
        (QuotaExceededError(), "Quota Exceeded"),
        (PluginDaemonClientSideError("plugin unavailable"), "plugin unavailable"),
        (NotFound("source file missing"), "source file missing"),
        (RuntimeError("index unavailable"), "index unavailable"),
    ],
)
def test_indexing_preserves_provider_and_source_error_descriptions(
    backend: BackendFixture,
    sqlite_session_factory: sessionmaker[Session],
    error: Exception,
    message: str,
) -> None:
    adapter, documents, segments, sources, job, _ = backend
    sources.resolve.side_effect = error
    with sqlite_session_factory.begin() as session:
        rule = DatasetProcessRule(
            dataset_id=job.ref.dataset.dataset_id,
            mode=ProcessRuleMode.AUTOMATIC,
            rules="{}",
            created_by="account-1",
        )
        session.add(rule)
        session.flush()
        session.get_one(Document, job.ref.document_id).dataset_process_rule_id = rule.id

    DocumentIndexingService(
        documents=documents,
        segments=segments,
        backend=adapter,
        indexing_locks=_TestIndexingLock(),
    ).run([job.ref])

    sources.resolve.assert_called_once()
    with sqlite_session_factory() as session:
        document = session.get_one(Document, job.ref.document_id)
        assert document.indexing_status == IndexingStatus.ERROR
        assert document.error == message
        assert document.completed_at is None


@pytest.mark.parametrize("provider", [None, "embedding-provider"])
def test_transform_selects_embedding_model_and_preserves_processor_options(
    backend: BackendFixture,
    sqlite_session_factory: sessionmaker[Session],
    provider: str | None,
) -> None:
    adapter, documents, _, _, job, _ = backend
    with sqlite_session_factory.begin() as session:
        dataset = session.get_one(Dataset, "dataset-1")
        dataset.indexing_technique = IndexTechniqueType.HIGH_QUALITY
        dataset.embedding_model_provider = provider
        dataset.embedding_model = "embedding-model"
    with (
        patch.object(documents, "get_indexing_user", return_value=MagicMock()) as user,
        patch(f"{MODULE}.ModelManager.for_tenant") as manager,
        patch(f"{MODULE}.IndexProcessorFactory") as factory,
    ):
        processor = factory.return_value.init_index_processor.return_value
        processor.transform.return_value = list[IndexDocument]()
        adapter.transform(job, [])
        selected = (
            manager.return_value.get_model_instance if provider else manager.return_value.get_default_model_instance
        )
        selected.assert_called_once()
        assert processor.transform.call_args.kwargs["embedding_model_instance"] is selected.return_value
        assert processor.transform.call_args.kwargs["process_rule"] == job.processing_rule
        assert processor.transform.call_args.args == ([], user.return_value)


def test_transform_failure_cleans_uploads_reported_by_the_processor(backend: BackendFixture) -> None:
    adapter, documents, _, _, job, _ = backend
    delete_file = adapter._files.delete_file
    assert isinstance(delete_file, MagicMock)
    indexing_user = Account(name="Indexer", email="indexer@example.com")
    indexing_user.id = "account-1"
    with (
        patch.object(documents, "get_indexing_user", return_value=indexing_user),
        patch(f"{MODULE}.IndexProcessorFactory") as factory,
    ):
        processor = factory.return_value.init_index_processor.return_value

        def transform(*_args: object, **kwargs: object) -> list[IndexDocument]:
            callback = kwargs["on_upload_file_created"]
            assert callable(callback)
            callback("upload-1")
            raise RuntimeError("transform failed")

        processor.transform.side_effect = transform
        with pytest.raises(RuntimeError, match="transform failed"):
            adapter.transform(job, [])

    delete_file.assert_called_once_with(tenant_id="workspace-1", file_id="upload-1")


def test_hash_groups_load_worker_owned_inputs_before_completion(
    backend: BackendFixture,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    adapter, _, segments, _, job, _ = backend
    with sqlite_session_factory.begin() as session:
        session.get_one(Dataset, "dataset-1").indexing_technique = IndexTechniqueType.HIGH_QUALITY
    chunks = [
        IndexDocument(page_content=content, metadata={"doc_id": f"node-{i}", "doc_hash": f"hash-{i}"})
        for i, content in enumerate(["same", "other", "same"])
    ]
    segments.save_for_indexing(job, chunks, [3, 5, 7])
    calls: list[tuple[Dataset, list[str]]] = []
    main_thread = threading.get_ident()

    def vector(dataset: Dataset, *, session: Session | None, vector_type: str) -> MagicMock:
        assert threading.get_ident() != main_thread
        assert inspect(dataset).detached
        assert session is None
        assert vector_type == "qdrant"
        result = MagicMock()
        result.create.side_effect = lambda group: calls.append((dataset, [chunk.page_content for chunk in group]))
        return result

    with Flask(__name__).app_context(), patch(f"{MODULE}.Vector", side_effect=vector) as factory:
        factory.resolve_vector_type.return_value = "qdrant"
        adapter.load(job, chunks)

    assert sum(group.count("same") for _, group in calls) == 2
    assert sum("same" in group for _, group in calls) == 1
    assert len({id(dataset) for dataset, _ in calls}) == len(calls)
    assert segments.resume_indexing(job) == ([], 15)


@pytest.mark.parametrize("technique", [IndexTechniqueType.ECONOMY, IndexTechniqueType.HIGH_QUALITY])
def test_worker_failure_marks_document_error_and_keeps_retryable_segments(
    backend: BackendFixture,
    sqlite_session_factory: sessionmaker[Session],
    technique: str,
) -> None:
    adapter, documents, segments, _, job, _ = backend
    with sqlite_session_factory.begin() as session:
        session.get_one(Dataset, "dataset-1").indexing_technique = technique
    chunks = [IndexDocument(page_content="text", metadata={"doc_id": "node", "doc_hash": "hash"})]
    segments.save_for_indexing(job, chunks, [9])
    with (
        Flask(__name__).app_context(),
        patch(f"{MODULE}.Jieba") as keyword,
        patch(f"{MODULE}.Vector") as vector,
    ):
        keyword.return_value.update_texts.side_effect = RuntimeError("worker failed")
        vector.return_value.create.side_effect = RuntimeError("worker failed")
        DocumentIndexingService(
            documents=documents,
            segments=segments,
            backend=adapter,
            indexing_locks=_TestIndexingLock(),
        ).run_in_indexing_status(job.ref)

    with sqlite_session_factory() as session:
        document = session.get_one(Document, job.ref.document_id)
        assert document.indexing_status == IndexingStatus.ERROR
        assert document.error == "worker failed"
    assert len(segments.resume_indexing(job)[0]) == 1


def test_worker_pause_does_not_mark_segments_complete(backend: BackendFixture) -> None:
    adapter, _, segments, _, job, redis = backend
    chunks = [IndexDocument(page_content="text", metadata={"doc_id": "node", "doc_hash": "hash"})]
    segments.save_for_indexing(job, chunks, [9])
    redis.get.return_value = b"paused"
    with Flask(__name__).app_context(), pytest.raises(DocumentIsPausedError):
        adapter.load(job, chunks)
    assert len(segments.resume_indexing(job)[0]) == 1


@pytest.mark.parametrize("technique", [IndexTechniqueType.ECONOMY, IndexTechniqueType.HIGH_QUALITY])
@pytest.mark.parametrize(
    "doc_form",
    [IndexStructureType.PARAGRAPH_INDEX, IndexStructureType.QA_INDEX, IndexStructureType.PARENT_CHILD_INDEX],
)
def test_full_indexing_commits_phases_through_real_repositories(
    backend: BackendFixture,
    sqlite_session_factory: sessionmaker[Session],
    technique: IndexTechniqueType,
    doc_form: IndexStructureType,
) -> None:
    adapter, documents, segments, _, job, _ = backend
    with sqlite_session_factory.begin() as session:
        dataset = session.get_one(Dataset, "dataset-1")
        dataset.indexing_technique = technique
        document = session.get_one(Document, "document-1")
        document.doc_form = doc_form
        rule = DatasetProcessRule(
            dataset_id="dataset-1", mode=ProcessRuleMode.AUTOMATIC, rules="{}", created_by="account-1"
        )
        rule.id = "rule-1"
        document.dataset_process_rule_id = rule.id
        session.add(rule)
    chunk = IndexDocument(page_content="text", metadata={"doc_id": "node", "doc_hash": "hash"})
    with (
        Flask(__name__).app_context(),
        patch.object(documents, "get_indexing_user", return_value=MagicMock()),
        patch(f"{MODULE}.ExtractProcessor.extract", return_value=ExtractionResult(documents=[chunk])),
        patch(f"{MODULE}.IndexProcessorFactory") as factory,
        patch(f"{MODULE}.ModelManager.for_tenant"),
        patch(f"{MODULE}.calculate_segment_token_counts", return_value=[19]),
        patch(f"{MODULE}.Jieba"),
        patch(f"{MODULE}.Vector"),
    ):
        processor = factory.return_value.init_index_processor.return_value
        processor.transform.return_value = [chunk]
        DocumentIndexingService(
            documents=documents,
            segments=segments,
            backend=adapter,
            indexing_locks=_TestIndexingLock(),
        ).run([job.ref])

    with sqlite_session_factory() as session:
        document = session.get_one(Document, "document-1")
        assert document.indexing_status == IndexingStatus.COMPLETED
        assert document.tokens == 19
        assert document.parsing_completed_at is not None
        assert document.splitting_completed_at is not None
        assert document.completed_at is not None


def test_jina_sync_refetches_scrape_source_and_completes_real_pipeline(
    backend: BackendFixture,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _adapter, documents, segments, _sources, job, _redis = backend
    provider_instance_id = WebsiteCrawlProvider.JINA_READER.instance_id()
    with sqlite_session_factory.begin() as session:
        session.get_one(Dataset, "dataset-1").data_source_type = DataSourceType.WEBSITE_CRAWL
        document = session.get_one(Document, "document-1")
        document.data_source_type = DataSourceType.WEBSITE_CRAWL
        document.data_source_info = json.dumps(
            {
                "provider": "jinareader",
                "provider_instance_id": provider_instance_id,
                "job_id": "",
                "url": "https://example.com/current",
                "mode": "scrape",
                "only_main_content": True,
            }
        )
        rule = DatasetProcessRule(
            dataset_id="dataset-1", mode=ProcessRuleMode.AUTOMATIC, rules="{}", created_by="account-1"
        )
        rule.id = "jina-sync-rule"
        document.dataset_process_rule_id = rule.id
        session.add(rule)

    crawl_world = CrawlWorld()
    jina = crawl_world.gateways[WebsiteCrawlProvider.JINA_READER]
    # A scrape source is read afresh, not from a job.
    jina.scraped = CrawledPage(
        title="Current page", description=None, source_url="https://example.com/current", markdown="fresh Jina content"
    )
    sources = CompositeStoredSourceResolver(
        adapters={DataSourceType.WEBSITE_CRAWL: WebsiteSourceAdapter(stored_sources=crawl_world.stored_sources)}
    )
    adapter = IndexingExecutionAdapter(
        session_factory=sqlite_session_factory,
        documents=documents,
        segments=segments,
        sources=sources,
        files=_NoopFileService(),
        website=crawl_world.pages,
    )

    indexing_user = Account(name="Indexer", email="indexer@example.com")
    indexing_user.id = "account-1"
    monkeypatch.setattr(documents, "get_indexing_user", lambda *_args, **_kwargs: indexing_user)
    service = DocumentIndexingService(
        documents=documents,
        segments=segments,
        backend=adapter,
        indexing_locks=_TestIndexingLock(),
    )
    with (
        Flask(__name__).app_context(),
        patch(f"{MODULE}.calculate_segment_token_counts", return_value=[18]),
        patch(f"{MODULE}.Jieba"),
    ):
        service.run([job.ref])

    [(credential, url, only_main_content)] = jina.scrape_calls
    assert credential.instance_id == provider_instance_id
    assert (url, only_main_content) == ("https://example.com/current", True)
    assert jina.job_page_calls == []
    with sqlite_session_factory() as session:
        document = session.get_one(Document, "document-1")
        assert document.indexing_status == IndexingStatus.COMPLETED
        assert document.tokens == 18
        segments_in_db = session.scalars(
            select(DocumentSegment).where(DocumentSegment.document_id == document.id)
        ).all()
        assert [segment.content for segment in segments_in_db] == ["fresh Jina content"]


@pytest.mark.parametrize("change", ["paused", "deleted"])
def test_document_changed_during_worker_io_cannot_be_completed(
    backend: BackendFixture,
    sqlite_session_factory: sessionmaker[Session],
    change: str,
) -> None:
    adapter, documents, segments, _, job, _ = backend
    chunks = [IndexDocument(page_content="text", metadata={"doc_id": "node", "doc_hash": "hash"})]
    segments.save_for_indexing(job, chunks, [9])

    def change_document(*_args: object, **_kwargs: object) -> None:
        with sqlite_session_factory.begin() as session:
            document = session.get_one(Document, "document-1")
            if change == "paused":
                document.is_paused = True
            else:
                session.delete(document)

    service = DocumentIndexingService(
        documents=documents,
        segments=segments,
        backend=adapter,
        indexing_locks=_TestIndexingLock(),
    )
    with Flask(__name__).app_context(), patch(f"{MODULE}.Jieba") as keyword:
        keyword.return_value.update_texts.side_effect = change_document
        if change == "paused":
            with pytest.raises(DocumentIsPausedError):
                service.run_in_indexing_status(job.ref)
        else:
            service.run_in_indexing_status(job.ref)

    with sqlite_session_factory() as session:
        segment = session.scalar(select(DocumentSegment))
        assert segment is not None
        assert segment.status == SegmentStatus.INDEXING


def test_partial_worker_failure_retries_only_incomplete_segments_and_keeps_total(
    backend: BackendFixture,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    adapter, documents, segments, _, job, _ = backend
    with sqlite_session_factory.begin() as session:
        session.get_one(Dataset, "dataset-1").indexing_technique = IndexTechniqueType.HIGH_QUALITY
    chunks = [
        IndexDocument(page_content=content, metadata={"doc_id": content, "doc_hash": content})
        for content in ["good", "bad"]
    ]
    segments.save_for_indexing(job, chunks, [13, 17])
    service = DocumentIndexingService(
        documents=documents,
        segments=segments,
        backend=adapter,
        indexing_locks=_TestIndexingLock(),
    )

    def load(group: list[IndexDocument]) -> None:
        if group[0].page_content == "bad":
            raise RuntimeError("one shard failed")

    with (
        Flask(__name__).app_context(),
        patch(f"{MODULE}.Vector") as factory,
        patch(f"{MODULE}.helper.generate_text_hash", side_effect=lambda content: "0" if content == "good" else "1"),
    ):
        vector = factory.return_value
        vector.create.side_effect = load
        service.run_in_indexing_status(job.ref)
        pending, tokens = segments.resume_indexing(job)
        assert [chunk.page_content for chunk in pending] == ["bad"]
        assert tokens == 30
        vector.create.reset_mock()
        vector.create.side_effect = None
        service.run_in_indexing_status(job.ref)
        vector.create.assert_called_once()
        assert [chunk.page_content for chunk in vector.create.call_args.args[0]] == ["bad"]

    with sqlite_session_factory() as session:
        row = session.get(Document, "document-1")
        assert row is not None
        assert row.indexing_status == IndexingStatus.COMPLETED
        assert row.tokens == 30
        assert row.error is None


def _delete_document_row(session_factory: sessionmaker[Session]) -> None:
    with session_factory.begin() as session:
        document = session.get(Document, "document-1")
        assert document is not None
        session.delete(document)


@pytest.mark.parametrize("doc_form", [IndexStructureType.PARAGRAPH_INDEX, IndexStructureType.PARENT_CHILD_INDEX])
def test_discard_removes_keywords_written_for_a_deleted_document(
    backend: BackendFixture, sqlite_session_factory: sessionmaker[Session], doc_form: IndexStructureType
) -> None:
    adapter, _, segments, _, job, redis = backend
    job = replace(job, source=job.source._replace(document_model=doc_form))
    node_id = "child-node" if doc_form == IndexStructureType.PARENT_CHILD_INDEX else "node"
    table = {"existing": ["old-node"], "hello": ["old-node", node_id], "world": [node_id]}
    with sqlite_session_factory.begin() as session:
        session.add(
            DatasetKeywordTable(
                dataset_id="dataset-1",
                data_source_type="database",
                keyword_table=json.dumps({"__type__": "keyword_table", "__data__": {"table": table}}),
            )
        )
    _delete_document_row(sqlite_session_factory)

    with patch(f"{CLEANUP_MODULE}.redis_client", redis):
        adapter.discard(
            job,
            [
                IndexDocument(
                    page_content="hello world",
                    metadata={"doc_id": "node"},
                    children=[ChildDocument(page_content="hello world", metadata={"doc_id": "child-node"})]
                    if doc_form == IndexStructureType.PARENT_CHILD_INDEX
                    else None,
                )
            ],
        )

    assert redis.lock.call_args.args == ("keyword_indexing_lock_dataset-1",)
    _, encoded = segments.get_keyword_table(job.ref.dataset)
    assert encoded is not None
    assert json.loads(encoded)["__data__"]["table"] == {"existing": ["old-node"], "hello": ["old-node"]}


@pytest.mark.parametrize("doc_form", [IndexStructureType.PARAGRAPH_INDEX, IndexStructureType.PARENT_CHILD_INDEX])
def test_discard_deletes_the_vectors_load_writes(
    backend: BackendFixture, sqlite_session_factory: sessionmaker[Session], doc_form: IndexStructureType
) -> None:
    adapter, documents, _, _, job, _ = backend
    with sqlite_session_factory.begin() as session:
        dataset = session.get(Dataset, "dataset-1")
        document = session.get(Document, "document-1")
        assert dataset is not None
        assert document is not None
        dataset.indexing_technique = IndexTechniqueType.HIGH_QUALITY
        document.doc_form = doc_form
    job = replace(documents.get_indexing_document(job.ref), processing_rule=job.processing_rule)
    _delete_document_row(sqlite_session_factory)
    child = ChildDocument(page_content="child", metadata={"doc_id": "child-node", "doc_hash": "child-hash"})
    chunk = IndexDocument(
        page_content="parent",
        metadata={"doc_id": "node", "doc_hash": "hash"},
        children=[child] if doc_form == IndexStructureType.PARENT_CHILD_INDEX else None,
    )

    with (
        patch(f"{MODULE}.Vector.resolve_vector_type", return_value="qdrant"),
        patch(f"{CLEANUP_MODULE}.Vector") as vector,
    ):
        adapter.discard(job, [chunk])

    expected = ["child-node"] if doc_form == IndexStructureType.PARENT_CHILD_INDEX else ["node"]
    assert vector.call_args.kwargs["vector_type"] == "qdrant"
    vector.return_value.delete_by_ids.assert_called_once_with(expected)


def test_discard_leaves_index_cleanup_to_dataset_deletion(
    backend: BackendFixture, sqlite_session_factory: sessionmaker[Session]
) -> None:
    adapter, _, _, _, job, redis = backend
    _delete_document_row(sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        dataset = session.get(Dataset, "dataset-1")
        assert dataset is not None
        session.delete(dataset)

    with patch(f"{CLEANUP_MODULE}.Vector") as vector, patch(f"{CLEANUP_MODULE}.redis_client", redis):
        adapter.discard(job, [IndexDocument(page_content="hello", metadata={"doc_id": "node"})])

    vector.assert_not_called()
    redis.lock.assert_not_called()


@pytest.mark.parametrize("paused_first", [False, True])
@pytest.mark.parametrize("doc_form", [IndexStructureType.PARAGRAPH_INDEX, IndexStructureType.PARENT_CHILD_INDEX])
def test_document_deleted_during_its_keyword_write_leaves_no_orphan_keywords(
    backend: BackendFixture,
    sqlite_session_factory: sessionmaker[Session],
    paused_first: bool,
    doc_form: IndexStructureType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter, documents, segments, _, job, redis = backend
    job = replace(job, source=job.source._replace(document_model=doc_form))
    with sqlite_session_factory.begin() as session:
        document = session.get(Document, job.ref.document_id)
        assert document is not None
        document.doc_form = doc_form
        if doc_form == IndexStructureType.PARENT_CHILD_INDEX:
            rule = DatasetProcessRule(
                dataset_id=job.ref.dataset.dataset_id,
                mode=ProcessRuleMode.HIERARCHICAL,
                rules='{"parent_mode":"full-doc","subchunk_segmentation":{"max_tokens":100}}',
                created_by="account-1",
            )
            session.add(rule)
            session.flush()
            document.dataset_process_rule_id = rule.id

    class KeywordExtractor:
        def extract_keywords(self, text: str, _keyword_number: int = 10) -> set[str]:
            return set(text.split())

    monkeypatch.setattr("core.rag.datasource.keyword.jieba.jieba.JiebaKeywordTableHandler", KeywordExtractor)
    apply_config_overrides(monkeypatch, KEYWORD_DATA_SOURCE_TYPE="database")
    chunk = IndexDocument(
        page_content="hello world",
        metadata={"doc_id": "node", "doc_hash": "hash"},
        children=[
            ChildDocument(page_content="hello world", metadata={"doc_id": "child-node", "doc_hash": "child-hash"})
        ]
        if doc_form == IndexStructureType.PARENT_CHILD_INDEX
        else None,
    )
    segments.save_for_indexing(job, [chunk], [5])
    saved, _ = segments.resume_indexing(job)
    assert len(saved) == 1
    if doc_form == IndexStructureType.PARENT_CHILD_INDEX:
        assert saved[0].children is not None
        assert [child.metadata["doc_id"] for child in saved[0].children] == ["child-node"]
    service = DocumentIndexingService(
        documents=documents,
        segments=segments,
        backend=adapter,
        indexing_locks=_TestIndexingLock(),
    )
    write_keywords = Jieba.update_texts
    written_nodes: list[list[str]] = []

    def cleanup_wins_the_race(
        self: Jieba,
        texts: Sequence[IndexDocument],
        *,
        read: Callable[[], tuple[str, str | None]],
        write: Callable[[str, str, Mapping[str, Sequence[str]]], None],
        lock: AbstractContextManager[object],
        keywords_list: Sequence[Sequence[str] | None] | None = None,
        replace_existing: bool = False,
        deleted_ids: Sequence[str] = (),
    ) -> None:
        if texts:
            # The user deletes the document after the write passed its existence check;
            # document cleanup snapshots segment node ids before this write lands.
            if paused_first:
                redis.get.return_value = "True"  # the pause flag outlives the deleted document
            _delete_document_row(sqlite_session_factory)
            clean_document_indexes(
                dataset_id="dataset-1",
                document_ids=["document-1"],
                doc_form=job.doc_form,
                new_session=sqlite_session_factory,
            )
        write_keywords(
            self,
            texts,
            read=read,
            write=write,
            lock=lock,
            keywords_list=keywords_list,
            replace_existing=replace_existing,
            deleted_ids=deleted_ids,
        )
        if texts:
            written_nodes.append([text.metadata["doc_id"] for text in texts])

    with (
        Flask(__name__).app_context(),
        patch.object(Jieba, "update_texts", cleanup_wins_the_race),
        patch(f"{CLEANUP_MODULE}.redis_client", redis),
    ):
        if paused_first:
            with pytest.raises(DocumentIsPausedError):
                service.run_in_indexing_status(job.ref)
        else:
            service.run_in_indexing_status(job.ref)

    expected_node = "child-node" if doc_form == IndexStructureType.PARENT_CHILD_INDEX else "node"
    assert written_nodes == [[expected_node]]
    _, encoded = segments.get_keyword_table(job.ref.dataset)
    assert encoded is not None
    assert all(
        not {"node", "child-node"}.intersection(node_ids)
        for node_ids in json.loads(encoded)["__data__"]["table"].values()
    )


@pytest.mark.parametrize(
    ("indexing_technique", "chunk"),
    [
        # parent-child chunks without children wrote no vectors
        (IndexTechniqueType.HIGH_QUALITY, IndexDocument(page_content="parent", metadata={"doc_id": "node"})),
        # Economy parent-child documents without children write no keywords either.
        (
            IndexTechniqueType.ECONOMY,
            IndexDocument(
                page_content="parent",
                metadata={"doc_id": "node"},
                children=[],
            ),
        ),
    ],
)
def test_discard_touches_no_index_when_load_wrote_nothing(
    backend: BackendFixture,
    sqlite_session_factory: sessionmaker[Session],
    indexing_technique: IndexTechniqueType,
    chunk: IndexDocument,
) -> None:
    adapter, documents, _, _, job, redis = backend
    with sqlite_session_factory.begin() as session:
        dataset = session.get(Dataset, "dataset-1")
        document = session.get(Document, "document-1")
        assert dataset is not None
        assert document is not None
        dataset.indexing_technique = indexing_technique
        document.doc_form = IndexStructureType.PARENT_CHILD_INDEX
    job = replace(documents.get_indexing_document(job.ref), processing_rule=job.processing_rule)
    _delete_document_row(sqlite_session_factory)

    with (
        patch(f"{MODULE}.Vector.resolve_vector_type", return_value="qdrant"),
        patch(f"{CLEANUP_MODULE}.Vector") as vector,
        patch(f"{CLEANUP_MODULE}.redis_client", redis),
    ):
        adapter.discard(job, [chunk])

    vector.assert_not_called()
    redis.lock.assert_not_called()


def _file_job(job: IndexingDocument) -> IndexingDocument:
    return replace(job, source=job.source._replace(source_type="upload_file", source_info={"upload_file_id": "file-1"}))


def test_extract_scans_the_uploaded_file_under_the_dataset_policy(backend: BackendFixture) -> None:
    from services.file_scan import ScanOutcome, ScanScope

    adapter, _, _, sources, job, _ = backend
    with (
        patch(f"{MODULE}.FileScanService") as scan_service,
        patch(f"{MODULE}.ExtractProcessor.extract", return_value=ExtractionResult(documents=[])),
    ):
        scan_service.return_value.scan_upload_file.return_value = ScanOutcome(allowed=True, status="clean")

        adapter.extract(_file_job(job))

    scan_service.return_value.scan_upload_file.assert_called_once_with(
        tenant_id="workspace-1", upload_file_id="file-1", scope=ScanScope("dataset", "dataset-1")
    )
    sources.resolve.assert_called_once()


def test_extract_stops_before_reading_a_file_the_malware_scan_rejects(backend: BackendFixture) -> None:
    from services.file_scan import FileScanBlockedError, ScanErrorCode, ScanOutcome

    adapter, _, _, sources, job, _ = backend
    blocked = ScanOutcome(
        allowed=False,
        status="infected",
        code=ScanErrorCode.MALWARE_DETECTED,
        file_name="report.docx",
        threats=("Win.Trojan.Agent-123",),
    )
    with patch(f"{MODULE}.FileScanService") as scan_service:
        scan_service.return_value.scan_upload_file.return_value = blocked
        with pytest.raises(FileScanBlockedError) as error:
            adapter.extract(_file_job(job))

    sources.resolve.assert_not_called()
    # The stored document error is this sentence: it names the file, the reason and the consequence.
    assert adapter.describe_error(error.value) == (
        '"report.docx" was blocked by the malware scan: Win.Trojan.Agent-123 detected. The original file was deleted.'
    )


def test_extract_does_not_scan_sources_that_are_not_uploaded_files(backend: BackendFixture) -> None:
    adapter, _, _, _, job, _ = backend
    with (
        patch(f"{MODULE}.FileScanService") as scan_service,
        patch(f"{MODULE}.ExtractProcessor.extract", return_value=ExtractionResult(documents=[])),
    ):
        adapter.extract(job)

    scan_service.assert_not_called()
