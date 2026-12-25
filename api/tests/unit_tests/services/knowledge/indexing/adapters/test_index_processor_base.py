from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import override
from unittest.mock import create_autospec, patch
from uuid import uuid4

import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from core.entities.knowledge_entities import PreviewDetail
from enums.knowledge import DocType, IndexStructureType, IndexTechniqueType
from extensions.application_services.knowledge import build_index_maintenance
from extensions.storage.storage_type import StorageType
from models.account import Account
from models.dataset import Dataset
from models.dataset import Document as DatasetDocument
from models.enums import CreatorUserRole
from models.model import UploadFile
from models.tools import ToolFile
from repositories.file.upload_file_repository import UploadFileRepository
from repositories.knowledge.segments.segment_repository import SQLAlchemySegmentRepository
from services.entities.upload_file import FileUploadActor
from services.extraction.images import IndexFiles
from services.file_service import UploadFileCreator
from services.knowledge.entities.document import AttachmentDocument, Document
from services.knowledge.entities.index_settings import SummaryIndexSettingDict
from services.knowledge.indexing.adapters.index_processor import IndexProcessorFactory
from services.knowledge.indexing.adapters.index_processor_base import (
    BaseIndexProcessor,
    IndexMaintenance,
    PipelineSegments,
    PreviewFiles,
)
from services.knowledge.indexing.contracts import IndexDataset
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_document


def _upload(
    *,
    upload_id: str,
    name: str,
    tenant_id: str = "tenant-1",
) -> UploadFile:
    upload = UploadFile(
        tenant_id=tenant_id,
        storage_type=StorageType.LOCAL,
        key=f"uploads/{name}",
        name=name,
        size=4,
        extension="png",
        mime_type="image/png",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=str(uuid4()),
        created_at=datetime.now(UTC),
        used=True,
    )
    upload.id = upload_id
    return upload


def _persist_upload(session: Session, *, upload_id: str, name: str, tenant_id: str = "tenant-1") -> UploadFile:
    upload = _upload(upload_id=upload_id, name=name, tenant_id=tenant_id)
    session.add(upload)
    return upload


def _account() -> Account:
    account = Account(name="Indexer", email=f"{uuid4()}@example.com")
    account.id = str(uuid4())
    return account


def _image_response(
    url: str,
    *,
    headers: Mapping[str, str],
    content: bytes = b"",
    stream: httpx.SyncByteStream | None = None,
) -> httpx.Response:
    """Build a real httpx response so ``_download_image`` runs against actual httpx behavior."""
    request = httpx.Request("GET", url)
    if stream is not None:
        return httpx.Response(200, headers=headers, stream=stream, request=request)
    return httpx.Response(200, headers=headers, content=content, request=request)


@pytest.fixture
def uploads(sqlite_session_factory: sessionmaker[Session]) -> UploadFileRepository:
    return UploadFileRepository(session_factory=sqlite_session_factory)


class _ForwardingBaseIndexProcessor(BaseIndexProcessor):
    """Forwards every abstract method to ``BaseIndexProcessor`` so the abstract bodies can be exercised."""

    @override
    def transform(
        self,
        documents: list[Document],
        current_user: Account | None = None,
        *,
        process_rule: Mapping[str, object],
        tenant_id: str,
        on_upload_file_created: Callable[[str], None],
        uploads: IndexFiles,
        doc_language: str = "English",
        preview: bool = False,
    ) -> list[Document]:
        return BaseIndexProcessor.transform(
            self,
            documents,
            current_user=current_user,
            process_rule=process_rule,
            tenant_id=tenant_id,
            on_upload_file_created=on_upload_file_created,
            uploads=uploads,
            doc_language=doc_language,
            preview=preview,
        )

    @override
    def generate_summary_preview(
        self,
        tenant_id: str,
        preview_texts: list[PreviewDetail],
        summary_index_setting: SummaryIndexSettingDict,
        doc_language: str | None = None,
        *,
        files: PreviewFiles,
    ) -> list[PreviewDetail]:
        return BaseIndexProcessor.generate_summary_preview(
            self, tenant_id, preview_texts, summary_index_setting, doc_language, files=files
        )

    @override
    def load(
        self,
        dataset: Dataset | IndexDataset,
        documents: list[Document],
        multimodal_documents: list[AttachmentDocument] | None = None,
        with_keywords: bool = True,
        *,
        maintenance: IndexMaintenance,
        upload_file_keys: dict[str, str] | None = None,
    ) -> str | None:
        return BaseIndexProcessor.load(
            self,
            dataset=dataset,
            documents=documents,
            multimodal_documents=multimodal_documents,
            with_keywords=with_keywords,
            maintenance=maintenance,
            upload_file_keys=upload_file_keys,
        )

    @override
    def _clean(
        self,
        dataset: Dataset | IndexDataset,
        node_ids: list[str] | None,
        with_keywords: bool = True,
        *,
        maintenance: IndexMaintenance,
        delete_child_chunks: bool = False,
        precomputed_child_node_ids: list[str] | None = None,
    ) -> None:
        return BaseIndexProcessor._clean(
            self,
            dataset=dataset,
            node_ids=node_ids,
            with_keywords=with_keywords,
            maintenance=maintenance,
            delete_child_chunks=delete_child_chunks,
            precomputed_child_node_ids=precomputed_child_node_ids,
        )

    @override
    def index(
        self,
        dataset: Dataset,
        document: DatasetDocument,
        chunks: object,
        store: PipelineSegments,
        *,
        uploads: IndexFiles,
        replace_existing: bool = False,
    ) -> None:
        BaseIndexProcessor.index(
            self, dataset, document, chunks, store, uploads=uploads, replace_existing=replace_existing
        )

    @override
    def format_preview(self, chunks: object) -> Mapping[str, object]:
        return BaseIndexProcessor.format_preview(self, chunks)


class TestBaseIndexProcessor:
    @pytest.fixture
    def processor(self) -> _ForwardingBaseIndexProcessor:
        return _ForwardingBaseIndexProcessor(files=create_autospec(UploadFileCreator, instance=True))

    def test_abstract_methods_raise_not_implemented(
        self,
        processor: _ForwardingBaseIndexProcessor,
        unbound_session_factory: sessionmaker[Session],
        uploads: UploadFileRepository,
    ) -> None:
        with pytest.raises(NotImplementedError):
            processor.transform(
                [],
                process_rule={},
                tenant_id="tenant-1",
                on_upload_file_created=lambda _file_id: None,
                uploads=uploads,
            )
        with pytest.raises(NotImplementedError):
            processor.generate_summary_preview(
                "tenant",
                [PreviewDetail(content="c")],
                {"enable": False},
                files=UploadFileRepository(session_factory=sessionmaker()),
            )
        with pytest.raises(NotImplementedError):
            processor.load(Dataset(), [], maintenance=build_index_maintenance(unbound_session_factory))
        with pytest.raises(NotImplementedError):
            processor.clean(Dataset(), None, maintenance=build_index_maintenance(unbound_session_factory))
        with pytest.raises(NotImplementedError):
            processor.index(
                Dataset(),
                make_document(),
                {},
                SQLAlchemySegmentRepository(session_factory=sessionmaker()),
                uploads=UploadFileRepository(session_factory=sessionmaker()),
            )
        with pytest.raises(NotImplementedError):
            processor.format_preview([])

    def test_get_splitter_validates_custom_length(self, processor: _ForwardingBaseIndexProcessor) -> None:
        with config_overrides_context(INDEXING_MAX_SEGMENTATION_TOKENS_LENGTH=1000):
            with pytest.raises(ValueError, match="between 50 and 1000"):
                processor._get_splitter("custom", 49, 0, "")
            with pytest.raises(ValueError, match="between 50 and 1000"):
                processor._get_splitter("custom", 1001, 0, "")

    def test_get_splitter_custom_mode_uses_fixed_splitter(self, processor: _ForwardingBaseIndexProcessor) -> None:
        splitter = processor._get_splitter("hierarchical", 120, 10, "\\n\\n")
        assert splitter.split_text("first\n\nsecond") == ["first", "second"]

    def test_get_splitter_automatic_mode(self, processor: _ForwardingBaseIndexProcessor) -> None:
        splitter = processor._get_splitter("automatic", 0, 0, "")
        first = "中" * 450 + "🙂" * 50
        assert splitter.split_text(first + "end") == [first, "🙂" * 50 + "end"]

    def test_extract_markdown_images(self, processor: _ForwardingBaseIndexProcessor) -> None:
        markdown = "text ![a](https://a/img.png) and ![b](/files/123/file-preview)"
        images = processor._extract_markdown_images(markdown)
        assert images == ["https://a/img.png", "/files/123/file-preview"]

    def test_get_content_files_without_images_returns_empty(
        self, processor: _ForwardingBaseIndexProcessor, uploads: UploadFileRepository
    ) -> None:
        document = Document(page_content="no image markdown", metadata={"document_id": "doc-1", "dataset_id": "ds-1"})
        assert processor._get_content_files(document, tenant_id="tenant-1", uploads=uploads) == []

    def test_get_content_files_handles_all_sources_and_duplicates(
        self, processor: _ForwardingBaseIndexProcessor, sqlite_session: Session, uploads: UploadFileRepository
    ) -> None:
        document = Document(page_content="ignored", metadata={"document_id": "doc-1", "dataset_id": "ds-1"})
        images = [
            "/files/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa/image-preview",
            "/files/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa/image-preview",
            "/files/bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb/file-preview",
            "/files/tools/cccccccc-cccc-cccc-cccc-cccccccccccc.png",
            "https://example.com/remote.png?x=1",
        ]
        _persist_upload(sqlite_session, upload_id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", name="a.png")
        _persist_upload(sqlite_session, upload_id="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb", name="b.png")
        tool_upload = _persist_upload(sqlite_session, upload_id=str(uuid4()), name="tool.png")
        remote_upload = _persist_upload(sqlite_session, upload_id=str(uuid4()), name="remote.png")
        sqlite_session.commit()
        current_user = _account()

        with (
            patch.object(processor, "_extract_markdown_images", return_value=images),
            patch.object(processor, "_download_tool_file", return_value=tool_upload) as mock_tool_download,
            patch.object(processor, "_download_image", return_value=remote_upload) as mock_image_download,
        ):
            files = processor._get_content_files(
                document,
                current_user=current_user,
                tenant_id="tenant-1",
                uploads=uploads,
            )

        assert len(files) == 5
        assert all(isinstance(file, AttachmentDocument) for file in files)
        assert files[0].metadata["doc_type"] == DocType.IMAGE
        assert files[0].metadata["document_id"] == "doc-1"
        assert files[0].metadata["dataset_id"] == "ds-1"
        assert files[0].metadata["doc_id"] == "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        assert files[1].metadata["doc_id"] == "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        mock_tool_download.assert_called_once_with(
            "cccccccc-cccc-cccc-cccc-cccccccccccc",
            current_user,
            tenant_id="tenant-1",
            uploads=uploads,
        )
        mock_image_download.assert_called_once()

    def test_get_content_files_skips_tool_and_remote_download_without_user(
        self, processor: _ForwardingBaseIndexProcessor, uploads: UploadFileRepository
    ) -> None:
        document = Document(page_content="ignored", metadata={"document_id": "doc-1", "dataset_id": "ds-1"})
        images = ["/files/tools/cccccccc-cccc-cccc-cccc-cccccccccccc.png", "https://example.com/remote.png"]

        with patch.object(processor, "_extract_markdown_images", return_value=images):
            files = processor._get_content_files(
                document,
                current_user=None,
                tenant_id="tenant-1",
                uploads=uploads,
            )

        assert files == []

    def test_get_content_files_skips_invalid_remote_image_references(
        self, processor: _ForwardingBaseIndexProcessor, uploads: UploadFileRepository
    ) -> None:
        document = Document(page_content="ignored", metadata={"document_id": "doc-1", "dataset_id": "ds-1"})
        images = [
            "document_images/image.png",
            "//example.com/image.png",
            "data:image/png;base64,AAAA",
            "ftp://example.com/image.png",
            "http://[invalid",
        ]

        with (
            patch.object(processor, "_extract_markdown_images", return_value=images),
            patch.object(processor, "_download_image") as mock_image_download,
        ):
            files = processor._get_content_files(
                document, current_user=_account(), tenant_id="tenant-1", uploads=uploads
            )

        assert files == []
        mock_image_download.assert_not_called()

    def test_get_content_files_ignores_missing_upload_records(
        self, processor: _ForwardingBaseIndexProcessor, uploads: UploadFileRepository
    ) -> None:
        document = Document(page_content="ignored", metadata={"document_id": "doc-1", "dataset_id": "ds-1"})
        images = ["/files/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa/image-preview"]
        with (
            patch.object(processor, "_extract_markdown_images", return_value=images),
        ):
            files = processor._get_content_files(document, tenant_id="tenant-1", uploads=uploads)

        assert files == []

    def test_get_content_files_ignores_upload_from_another_tenant(
        self, processor: _ForwardingBaseIndexProcessor, sqlite_session: Session, uploads: UploadFileRepository
    ) -> None:
        upload_id = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        _persist_upload(sqlite_session, upload_id=upload_id, name="foreign.png", tenant_id="tenant-2")
        sqlite_session.commit()
        document = Document(
            page_content=f"![foreign](/files/{upload_id}/file-preview)",
            metadata={"document_id": "doc-1", "dataset_id": "ds-1"},
        )

        files = processor._get_content_files(document, tenant_id="tenant-1", uploads=uploads)

        assert files == []

    @pytest.mark.parametrize(
        ("content_disposition", "expected_filename"),
        [
            ("attachment; filename=test-image.png", "test-image.png"),
            ('attachment; filename="test image.png"', "test image.png"),
            ('attachment; filename="chart%20final.png"', "chart%20final.png"),
            ("attachment; filename*=UTF-8''%E4%B8%AD%E6%96%87.png", "中文.png"),
            ("attachment; filename*=UTF-8''chart%20final.png", "chart final.png"),
            ("attachment; filename*=UTF-8''chart%2520final.png", "chart%20final.png"),
        ],
    )
    def test_download_image_success_with_filename_from_content_disposition(
        self,
        processor: _ForwardingBaseIndexProcessor,
        content_disposition: str,
        expected_filename: str,
    ) -> None:
        response = _image_response(
            "https://example.com/test.png",
            headers={
                "Content-Length": "4",
                "content-disposition": content_disposition,
                "content-type": "image/png",
            },
            content=b"data",
        )
        upload_result = _upload(upload_id=str(uuid4()), name=expected_filename)
        current_user = _account()

        with (
            patch(
                "services.knowledge.indexing.adapters.index_processor_base.remote_fetcher.make_request",
                return_value=response,
            ),
            patch.object(processor.files, "upload_file", return_value=upload_result) as upload_file,
        ):
            result = processor._download_image(
                "https://example.com/test.png",
                current_user=current_user,
                tenant_id="tenant-1",
            )

        assert result == upload_result
        upload_file.assert_called_once_with(
            actor=FileUploadActor(id=current_user.id, creator_role=CreatorUserRole.ACCOUNT),
            tenant_id="tenant-1",
            filename=expected_filename,
            content=b"data",
            mimetype="image/png",
        )

    def test_download_image_validates_size_and_empty_content(self, processor: _ForwardingBaseIndexProcessor) -> None:
        too_large = _image_response(
            "https://example.com/too-large.png",
            headers={"Content-Length": str(3 * 1024 * 1024), "content-type": "image/png"},
        )

        with patch(
            "services.knowledge.indexing.adapters.index_processor_base.remote_fetcher.make_request",
            return_value=too_large,
        ):
            assert (
                processor._download_image(
                    "https://example.com/too-large.png", current_user=_account(), tenant_id="tenant-1"
                )
                is None
            )

        empty = _image_response(
            "https://example.com/empty.png",
            headers={"Content-Length": "0", "content-type": "image/png"},
        )

        with patch(
            "services.knowledge.indexing.adapters.index_processor_base.remote_fetcher.make_request", return_value=empty
        ):
            assert (
                processor._download_image(
                    "https://example.com/empty.png",
                    current_user=_account(),
                    tenant_id="tenant-1",
                )
                is None
            )

    def test_download_image_limits_stream_size(self, processor: _ForwardingBaseIndexProcessor) -> None:
        response = _image_response(
            "https://example.com/big-stream.png",
            headers={"content-type": "image/png"},
            stream=httpx.ByteStream(b"a" * (3 * 1024 * 1024)),
        )

        with patch(
            "services.knowledge.indexing.adapters.index_processor_base.remote_fetcher.make_request",
            return_value=response,
        ):
            assert (
                processor._download_image(
                    "https://example.com/big-stream.png", current_user=_account(), tenant_id="tenant-1"
                )
                is None
            )

    def test_download_image_handles_timeout_request_and_unexpected_errors(
        self, processor: _ForwardingBaseIndexProcessor
    ) -> None:
        request = httpx.Request("GET", "https://example.com/image.png")

        with patch(
            "services.knowledge.indexing.adapters.index_processor_base.remote_fetcher.make_request",
            side_effect=httpx.TimeoutException("timeout"),
        ):
            assert (
                processor._download_image(
                    "https://example.com/image.png",
                    current_user=_account(),
                    tenant_id="tenant-1",
                )
                is None
            )

        with patch(
            "services.knowledge.indexing.adapters.index_processor_base.remote_fetcher.make_request",
            side_effect=httpx.RequestError("bad request", request=request),
        ):
            assert (
                processor._download_image(
                    "https://example.com/image.png",
                    current_user=_account(),
                    tenant_id="tenant-1",
                )
                is None
            )

        with patch(
            "services.knowledge.indexing.adapters.index_processor_base.remote_fetcher.make_request",
            side_effect=RuntimeError("unexpected"),
        ):
            assert (
                processor._download_image(
                    "https://example.com/image.png",
                    current_user=_account(),
                    tenant_id="tenant-1",
                )
                is None
            )

    def test_download_tool_file_returns_none_when_not_found(
        self, processor: _ForwardingBaseIndexProcessor, uploads: UploadFileRepository
    ) -> None:
        assert (
            processor._download_tool_file(
                str(uuid4()),
                current_user=_account(),
                tenant_id="tenant-1",
                uploads=uploads,
            )
            is None
        )

    def test_download_tool_file_uploads_file_when_found(
        self, processor: _ForwardingBaseIndexProcessor, sqlite_session: Session, uploads: UploadFileRepository
    ) -> None:
        tool_file = ToolFile(
            user_id=str(uuid4()),
            tenant_id=str(uuid4()),
            conversation_id=None,
            file_key="k1",
            mimetype="image/png",
            name="tool.png",
            size=4,
        )
        sqlite_session.add(tool_file)
        sqlite_session.commit()
        upload_result = _upload(upload_id=str(uuid4()), name="tool.png")

        with (
            patch(
                "services.knowledge.indexing.adapters.index_processor_base.storage.load_once", return_value=b"blob"
            ) as mock_load,
            patch.object(processor.files, "upload_file", return_value=upload_result) as upload_file,
        ):
            current_user = _account()
            result = processor._download_tool_file(
                tool_file.id,
                current_user=current_user,
                tenant_id=tool_file.tenant_id,
                uploads=uploads,
            )

        assert result == upload_result
        mock_load.assert_called_once_with("k1")
        upload_file.assert_called_once_with(
            actor=FileUploadActor(id=current_user.id, creator_role=CreatorUserRole.ACCOUNT),
            tenant_id=tool_file.tenant_id,
            filename="tool.png",
            content=b"blob",
            mimetype="image/png",
        )

    def test_download_tool_file_rejects_file_from_another_tenant(
        self, processor: _ForwardingBaseIndexProcessor, sqlite_session: Session, uploads: UploadFileRepository
    ) -> None:
        tool_file = ToolFile(
            user_id=str(uuid4()),
            tenant_id="tenant-2",
            conversation_id=None,
            file_key="foreign-key",
            mimetype="image/png",
            name="foreign.png",
            size=4,
        )
        sqlite_session.add(tool_file)
        sqlite_session.commit()

        with patch("services.knowledge.indexing.adapters.index_processor_base.storage.load_once") as mock_load:
            result = processor._download_tool_file(
                tool_file.id,
                current_user=_account(),
                tenant_id="tenant-1",
                uploads=uploads,
            )

        assert result is None
        mock_load.assert_not_called()


@pytest.mark.parametrize(
    ("form", "technique"),
    [
        (IndexStructureType.PARAGRAPH_INDEX, IndexTechniqueType.ECONOMY),
        (IndexStructureType.PARAGRAPH_INDEX, IndexTechniqueType.HIGH_QUALITY),
        (IndexStructureType.QA_INDEX, IndexTechniqueType.HIGH_QUALITY),
        (IndexStructureType.PARENT_CHILD_INDEX, IndexTechniqueType.HIGH_QUALITY),
    ],
)
def test_empty_selection_never_cleans_a_dataset(form: IndexStructureType, technique: IndexTechniqueType) -> None:
    """Document-scoped cleanup must leave all providers and SQL rows untouched for an empty selection."""
    maintenance = create_autospec(IndexMaintenance, instance=True)
    processor = IndexProcessorFactory(form).init_index_processor()
    processor.clean(Dataset(indexing_technique=technique), [], maintenance=maintenance, delete_child_chunks=True)
    assert not maintenance.mock_calls
