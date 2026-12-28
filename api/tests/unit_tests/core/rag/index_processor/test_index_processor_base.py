import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from unittest.mock import Mock, create_autospec, patch
from uuid import uuid4

import httpx
import pytest
from sqlalchemy.orm import Session

from core.entities.knowledge_entities import PreviewDetail
from core.rag.index_processor.constant.doc_type import DocType
from core.rag.index_processor.index_processor_base import BaseIndexProcessor
from core.rag.index_processor.processor.paragraph_index_processor import ParagraphIndexProcessor
from core.rag.models.document import AttachmentDocument, Document
from core.rag.splitter.fixed_text_splitter import EnhanceRecursiveCharacterTextSplitter
from extensions.storage.storage_type import StorageType
from models.account import Account
from models.dataset import Dataset
from models.enums import CreatorUserRole
from models.model import UploadFile
from models.tools import ToolFile
from services.entities.upload_file import FileUploadActor
from services.file_service import UploadFileCreator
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


class TestBaseIndexProcessor:
    @pytest.fixture
    def processor(self) -> BaseIndexProcessor:
        # The paragraph processor does not override any helper tested here.
        return ParagraphIndexProcessor(files=create_autospec(UploadFileCreator, instance=True))

    def test_abstract_methods_raise_not_implemented(
        self, processor: BaseIndexProcessor, unbound_session: Session
    ) -> None:
        with pytest.raises(NotImplementedError):
            BaseIndexProcessor.transform(
                processor,
                [],
                process_rule={},
                tenant_id="tenant-1",
                on_upload_file_created=lambda _file_id: None,
                session=unbound_session,
            )
        with pytest.raises(NotImplementedError):
            BaseIndexProcessor.generate_summary_preview(
                processor, "tenant", [PreviewDetail(content="c")], {"enable": False}, session=unbound_session
            )
        with pytest.raises(NotImplementedError):
            BaseIndexProcessor.load(processor, Dataset(), [], session=unbound_session)
        with pytest.raises(NotImplementedError):
            BaseIndexProcessor.clean(processor, Dataset(), None, session=unbound_session)
        with pytest.raises(NotImplementedError):
            BaseIndexProcessor.index(processor, Dataset(), make_document(), {}, unbound_session)
        with pytest.raises(NotImplementedError):
            BaseIndexProcessor.format_preview(processor, [])

    def test_get_splitter_validates_custom_length(self, processor: BaseIndexProcessor) -> None:
        with config_overrides_context(INDEXING_MAX_SEGMENTATION_TOKENS_LENGTH=1000):
            with pytest.raises(ValueError, match="between 50 and 1000"):
                processor._get_splitter("custom", 49, 0, "", None)
            with pytest.raises(ValueError, match="between 50 and 1000"):
                processor._get_splitter("custom", 1001, 0, "", None)

    def test_get_splitter_custom_mode_uses_fixed_splitter(self, processor: BaseIndexProcessor) -> None:
        fixed_splitter = Mock()
        with patch(
            "core.rag.index_processor.index_processor_base.FixedRecursiveCharacterTextSplitter.from_encoder",
            return_value=fixed_splitter,
        ) as mock_fixed:
            splitter = processor._get_splitter("hierarchical", 120, 10, "\\n\\n", None)

        assert splitter is fixed_splitter
        assert mock_fixed.call_args.kwargs["fixed_separator"] == "\n\n"
        assert mock_fixed.call_args.kwargs["chunk_size"] == 120

    def test_get_splitter_automatic_mode_ignores_custom_limits(self, processor: BaseIndexProcessor) -> None:
        splitter = processor._get_splitter("automatic", 0, 0, "", None)

        assert type(splitter) is EnhanceRecursiveCharacterTextSplitter
        document = Document(page_content="a" * 300 + "\n\n" + "b" * 300, metadata={})
        assert [chunk.page_content for chunk in splitter.split_documents([document])] == ["a" * 300, "b" * 300]

    def test_extract_markdown_images(self, processor: BaseIndexProcessor) -> None:
        markdown = "text ![a](https://a/img.png) and ![b](/files/123/file-preview)"
        images = processor._extract_markdown_images(markdown)
        assert images == ["https://a/img.png", "/files/123/file-preview"]

    def test_get_content_files_without_images_returns_empty(
        self, processor: BaseIndexProcessor, unbound_session: Session
    ) -> None:
        document = Document(page_content="no image markdown", metadata={"document_id": "doc-1", "dataset_id": "ds-1"})
        assert processor._get_content_files(document, tenant_id="tenant-1", session=unbound_session) == []

    def test_get_content_files_handles_all_sources_and_duplicates(
        self, processor: BaseIndexProcessor, sqlite_session: Session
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
                session=sqlite_session,
            )

        assert files == [
            AttachmentDocument(
                page_content=name,
                metadata={
                    "doc_id": upload_id,
                    "doc_hash": "",
                    "document_id": "doc-1",
                    "dataset_id": "ds-1",
                    "doc_type": DocType.IMAGE,
                },
            )
            for name, upload_id in (
                ("a.png", "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"),
                ("a.png", "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"),
                ("b.png", "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"),
                ("tool.png", tool_upload.id),
                ("remote.png", remote_upload.id),
            )
        ]
        mock_tool_download.assert_called_once_with(
            "cccccccc-cccc-cccc-cccc-cccccccccccc",
            current_user,
            tenant_id="tenant-1",
            session=sqlite_session,
        )
        mock_image_download.assert_called_once()

    def test_get_content_files_skips_tool_and_remote_download_without_user(
        self, processor: BaseIndexProcessor, unbound_session: Session
    ) -> None:
        document = Document(page_content="ignored", metadata={"document_id": "doc-1", "dataset_id": "ds-1"})
        images = ["/files/tools/cccccccc-cccc-cccc-cccc-cccccccccccc.png", "https://example.com/remote.png"]

        with patch.object(processor, "_extract_markdown_images", return_value=images):
            files = processor._get_content_files(
                document,
                current_user=None,
                tenant_id="tenant-1",
                session=unbound_session,
            )

        assert files == []

    def test_get_content_files_skips_invalid_remote_image_references(
        self, processor: BaseIndexProcessor, unbound_session: Session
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
                document, current_user=_account(), tenant_id="tenant-1", session=unbound_session
            )

        assert files == []
        mock_image_download.assert_not_called()

    def test_get_content_files_ignores_missing_upload_records(
        self, processor: BaseIndexProcessor, sqlite_session: Session
    ) -> None:
        document = Document(page_content="ignored", metadata={"document_id": "doc-1", "dataset_id": "ds-1"})
        images = ["/files/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa/image-preview"]
        with (
            patch.object(processor, "_extract_markdown_images", return_value=images),
        ):
            files = processor._get_content_files(document, tenant_id="tenant-1", session=sqlite_session)

        assert files == []

    def test_get_content_files_ignores_upload_from_another_tenant(
        self, processor: BaseIndexProcessor, sqlite_session: Session
    ) -> None:
        upload_id = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        _persist_upload(sqlite_session, upload_id=upload_id, name="foreign.png", tenant_id="tenant-2")
        sqlite_session.commit()
        document = Document(
            page_content=f"![foreign](/files/{upload_id}/file-preview)",
            metadata={"document_id": "doc-1", "dataset_id": "ds-1"},
        )

        files = processor._get_content_files(document, tenant_id="tenant-1", session=sqlite_session)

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
        processor: BaseIndexProcessor,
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
            patch("core.rag.index_processor.index_processor_base.remote_fetcher.make_request", return_value=response),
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

    def test_download_image_logs_every_failure_and_returns_none(
        self, processor: BaseIndexProcessor, caplog: pytest.LogCaptureFixture
    ) -> None:
        base_url = "https://example.com"
        png = {"content-type": "image/png"}
        three_megabytes = 3 * 1024 * 1024
        bad_request = httpx.RequestError("bad request", request=httpx.Request("GET", f"{base_url}/refused.png"))
        cases: list[tuple[str, httpx.Response | Exception, str]] = [
            (
                f"{base_url}/too-large.png",
                _image_response(
                    f"{base_url}/too-large.png",
                    headers={**png, "Content-Length": str(three_megabytes)},
                    content=b"data",
                ),
                f"Image from {base_url}/too-large.png exceeds 2MB limit (size: 3145728 bytes)",
            ),
            (
                f"{base_url}/empty.png",
                _image_response(f"{base_url}/empty.png", headers={**png, "Content-Length": "0"}),
                f"Image from {base_url}/empty.png is empty",
            ),
            (
                f"{base_url}/big-stream.png",
                _image_response(
                    f"{base_url}/big-stream.png", headers=png, stream=httpx.ByteStream(b"a" * three_megabytes)
                ),
                f"Image from {base_url}/big-stream.png exceeds 2MB limit during download",
            ),
            (
                f"{base_url}/slow.png",
                httpx.TimeoutException("timeout"),
                f"Timeout downloading image from {base_url}/slow.png after 7 seconds",
            ),
            (
                f"{base_url}/refused.png",
                bad_request,
                f"Error downloading image from {base_url}/refused.png: bad request",
            ),
            (
                f"{base_url}/broken.png",
                RuntimeError("unexpected"),
                f"Unexpected error downloading image from {base_url}/broken.png",
            ),
        ]

        for url, outcome, message in cases:
            caplog.clear()
            with (
                config_overrides_context(ATTACHMENT_IMAGE_DOWNLOAD_TIMEOUT=7),
                patch(
                    "core.rag.index_processor.index_processor_base.remote_fetcher.make_request", side_effect=[outcome]
                ),
            ):
                assert processor._download_image(url, current_user=_account(), tenant_id="tenant-1") is None
            assert caplog.record_tuples == [("root", logging.WARNING, message)]

    def test_download_tool_file_returns_none_when_not_found(
        self, processor: BaseIndexProcessor, sqlite_session: Session
    ) -> None:
        assert (
            processor._download_tool_file(
                str(uuid4()),
                current_user=_account(),
                tenant_id="tenant-1",
                session=sqlite_session,
            )
            is None
        )

    def test_download_tool_file_uploads_file_when_found(
        self, processor: BaseIndexProcessor, sqlite_session: Session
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
            patch("core.rag.index_processor.index_processor_base.storage.load_once", return_value=b"blob") as mock_load,
            patch.object(processor.files, "upload_file", return_value=upload_result) as upload_file,
        ):
            current_user = _account()
            result = processor._download_tool_file(
                tool_file.id,
                current_user=current_user,
                tenant_id=tool_file.tenant_id,
                session=sqlite_session,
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
        self, processor: BaseIndexProcessor, sqlite_session: Session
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

        with patch("core.rag.index_processor.index_processor_base.storage.load_once") as mock_load:
            result = processor._download_tool_file(
                tool_file.id,
                current_user=_account(),
                tenant_id="tenant-1",
                session=sqlite_session,
            )

        assert result is None
        mock_load.assert_not_called()
