import uuid
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import pytest
from httpx import Response
from sqlalchemy.orm import Session

from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from core.app.file_access import (
    DatabaseFileAccessController,
    FileAccessScope,
    bind_file_access_scope,
    grant_tool_file_access,
)
from core.workflow.file_reference import build_file_reference, parse_file_reference, resolve_file_record_id
from core.workflow.node_runtime import DifyToolNodeRuntime
from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from factories.file_factory import FileMapping, SignedFileUrlGenerator, ToolFileMapping
from factories.file_factory.builders import FileMappingInput, FileTypeValue, _resolve_file_type
from factories.file_factory.builders import build_from_mapping as _build_from_mapping
from factories.file_factory.builders import build_from_mappings as _build_from_mappings
from graphon.file import File, FileTransferMethod, FileType, FileUploadConfig
from graphon.file.file_manager import to_prompt_message_content
from graphon.model_runtime.entities import (
    DocumentPromptMessageContent,
    ImagePromptMessageContent,
    PromptMessageRole,
    TextPromptMessageContent,
)
from graphon.nodes.llm import llm_utils
from graphon.nodes.llm.entities import LLMNodeChatModelMessage
from graphon.runtime import VariablePool
from models import ToolFile, UploadFile
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever

# Test Data
TEST_TENANT_ID = "test_tenant_id"
TEST_UPLOAD_FILE_ID = str(uuid.uuid4())
TEST_TOOL_FILE_ID = str(uuid.uuid4())
TEST_REMOTE_URL = "http://example.com/test.jpg"
TEST_END_USER_ID = "end-user-id"
TEST_ACCESS_CONTROLLER = DatabaseFileAccessController()

# Test Config
TEST_CONFIG = FileUploadConfig(
    allowed_file_types=[FileType.IMAGE, FileType.DOCUMENT],
    allowed_file_extensions=[".jpg", ".pdf"],
    allowed_file_upload_methods=[FileTransferMethod.LOCAL_FILE, FileTransferMethod.TOOL_FILE],
    number_limits=10,
)


def build_from_mapping(
    *,
    mapping: FileMappingInput,
    tenant_id: str,
    config: FileUploadConfig | None = None,
    strict_type_validation: bool = False,
    signed_file_url_generator: SignedFileUrlGenerator | None = None,
) -> File:
    return _build_from_mapping(
        mapping=mapping,
        tenant_id=tenant_id,
        config=config,
        strict_type_validation=strict_type_validation,
        access_controller=TEST_ACCESS_CONTROLLER,
        signed_file_url_generator=signed_file_url_generator,
    )


def build_from_mappings(
    *,
    mappings: Sequence[FileMappingInput],
    tenant_id: str,
    config: FileUploadConfig | None = None,
    strict_type_validation: bool = False,
    signed_file_url_generator: SignedFileUrlGenerator | None = None,
) -> Sequence[File]:
    return _build_from_mappings(
        mappings=mappings,
        tenant_id=tenant_id,
        config=config,
        strict_type_validation=strict_type_validation,
        access_controller=TEST_ACCESS_CONTROLLER,
        signed_file_url_generator=signed_file_url_generator,
    )


@dataclass(frozen=True)
class FileRecords:
    session: Session
    upload_file: UploadFile
    tool_file: ToolFile


# Fixtures
@pytest.fixture(autouse=True)
def file_records(sqlite_session: Session) -> FileRecords:
    """Persist authorized file rows through the shared SQLite session."""
    upload_file = UploadFile(
        tenant_id=TEST_TENANT_ID,
        storage_type=StorageType.LOCAL,
        key="test_key",
        name="test.jpg",
        size=1024,
        extension="jpg",
        mime_type="image/jpeg",
        created_by_role=CreatorUserRole.END_USER,
        created_by=TEST_END_USER_ID,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        used=False,
        source_url=TEST_REMOTE_URL,
    )
    upload_file.id = TEST_UPLOAD_FILE_ID
    tool_file = ToolFile(
        user_id=TEST_END_USER_ID,
        tenant_id=TEST_TENANT_ID,
        conversation_id=None,
        file_key="tool_file.pdf",
        mimetype="application/pdf",
        original_url="http://example.com/tool.pdf",
        name="tool_file.pdf",
        size=2048,
    )
    tool_file.id = TEST_TOOL_FILE_ID

    sqlite_session.add_all([upload_file, tool_file])
    sqlite_session.commit()
    return FileRecords(session=sqlite_session, upload_file=upload_file, tool_file=tool_file)


@pytest.fixture
def mock_http_head() -> Iterator[MagicMock]:
    def _mock_response(filename: str, size: int, content_type: str) -> Response:
        return Response(
            status_code=200,
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Content-Length": str(size),
                "Content-Type": content_type,
            },
        )

    with patch("factories.file_factory.remote.remote_fetcher.make_request", autospec=True) as mock_head:
        mock_head.return_value = _mock_response("remote_test.jpg", 2048, "image/jpeg")
        yield mock_head


# Helper functions
def local_file_mapping(file_type: str = "image") -> dict[str, str]:
    return {
        "transfer_method": "local_file",
        "upload_file_id": TEST_UPLOAD_FILE_ID,
        "type": file_type,
    }


def tool_file_mapping(file_type: FileTypeValue = "document") -> ToolFileMapping:
    return {
        "transfer_method": "tool_file",
        "tool_file_id": TEST_TOOL_FILE_ID,
        "type": file_type,
    }


def _test_signed_file_url_generator(*, upload_file_id: str) -> str:
    """Return a valid absolute URL for tests exercising persisted remote files."""
    return f"https://example.com/signed/{upload_file_id}"


# Tests
def test_build_from_mapping_backward_compatibility() -> None:
    mapping = local_file_mapping(file_type="image")
    file = build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID)
    assert isinstance(file, File)
    assert file.transfer_method == FileTransferMethod.LOCAL_FILE
    assert file.type == FileType.IMAGE
    assert resolve_file_record_id(file.reference) == TEST_UPLOAD_FILE_ID
    reference = parse_file_reference(file.reference)
    assert reference is not None
    assert reference.storage_key is None
    assert file.storage_key == "test_key"


@pytest.mark.parametrize(
    ("mapping", "expected_transfer_method", "expected_file_record_id"),
    [
        pytest.param(local_file_mapping(), FileTransferMethod.LOCAL_FILE, TEST_UPLOAD_FILE_ID, id="local_file"),
        pytest.param(
            {"transfer_method": "remote_url", "upload_file_id": TEST_UPLOAD_FILE_ID, "type": "image"},
            FileTransferMethod.REMOTE_URL,
            TEST_UPLOAD_FILE_ID,
            id="remote_url",
        ),
        pytest.param(tool_file_mapping(), FileTransferMethod.TOOL_FILE, TEST_TOOL_FILE_ID, id="tool_file"),
        pytest.param(
            {"transfer_method": "datasource_file", "datasource_file_id": TEST_UPLOAD_FILE_ID, "type": "image"},
            FileTransferMethod.DATASOURCE_FILE,
            TEST_UPLOAD_FILE_ID,
            id="datasource_file",
        ),
    ],
)
def test_dify_tool_node_runtime_builds_all_supported_file_mappings(
    mapping: FileMapping,
    expected_transfer_method: FileTransferMethod,
    expected_file_record_id: str,
    file_records: FileRecords,
) -> None:
    """Resolve every supported mapping through the production runtime and builder."""
    run_context = DifyRunContext(
        tenant_id=TEST_TENANT_ID,
        app_id="test-app-id",
        user_id=TEST_END_USER_ID,
        user_from=UserFrom.END_USER,
        invoke_from=InvokeFrom.WEB_APP,
    )
    runtime = DifyToolNodeRuntime(
        run_context,
        knowledge_retrieval=make_knowledge_retriever(),
        signed_file_url_generator=_test_signed_file_url_generator,
    )
    access_scope = FileAccessScope(
        tenant_id=TEST_TENANT_ID,
        user_id=TEST_END_USER_ID,
        user_from=UserFrom.END_USER,
        invoke_from=InvokeFrom.WEB_APP,
    )

    with bind_file_access_scope(access_scope):
        file = runtime.build_file_reference(mapping=mapping)

    assert file_records.upload_file.id == TEST_UPLOAD_FILE_ID
    assert file_records.tool_file.id == TEST_TOOL_FILE_ID
    assert file.transfer_method == expected_transfer_method
    if expected_transfer_method == FileTransferMethod.REMOTE_URL:
        assert file.remote_url == _test_signed_file_url_generator(upload_file_id=TEST_UPLOAD_FILE_ID)
    assert resolve_file_record_id(file.reference) == expected_file_record_id


def test_build_from_mapping_accepts_opaque_reference_for_local_file() -> None:
    mapping = {
        "transfer_method": "local_file",
        "reference": build_file_reference(record_id=TEST_UPLOAD_FILE_ID, storage_key="test_key"),
        "type": "image",
    }

    file = build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID)

    assert isinstance(file, File)
    assert file.transfer_method == FileTransferMethod.LOCAL_FILE
    assert file.type == FileType.IMAGE
    assert resolve_file_record_id(file.reference) == TEST_UPLOAD_FILE_ID


def test_build_from_mapping_accepts_opaque_related_id_for_tool_file() -> None:
    mapping = {
        "transfer_method": "tool_file",
        "related_id": build_file_reference(record_id=TEST_TOOL_FILE_ID, storage_key="tool_file.pdf"),
        "type": "document",
    }

    file = build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID)

    assert isinstance(file, File)
    assert file.transfer_method == FileTransferMethod.TOOL_FILE
    assert file.type == FileType.DOCUMENT
    assert resolve_file_record_id(file.reference) == TEST_TOOL_FILE_ID
    tool_reference = parse_file_reference(file.reference)
    assert tool_reference is not None
    assert tool_reference.storage_key is None
    assert file.storage_key == "tool_file.pdf"


def test_build_from_mapping_prefers_tool_filename_extension_over_mimetype(file_records: FileRecords) -> None:
    file_records.tool_file.name = "report.docx"
    file_records.tool_file.file_key = "tools/test_tenant_id/file.bin"
    file_records.tool_file.mimetype = "application/octet-stream"
    file_records.session.commit()
    mapping = tool_file_mapping(file_type="document")

    file = build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID)

    assert file.extension == ".docx"
    assert file.filename == "report.docx"
    assert file.mime_type == "application/octet-stream"
    assert file.storage_key == "tools/test_tenant_id/file.bin"


@pytest.mark.parametrize(
    ("file_type", "should_pass", "expected_error"),
    [
        ("image", True, None),
        ("document", False, "Detected file type does not match"),
    ],
)
def test_build_from_local_file_strict_validation(file_type: str, should_pass: bool, expected_error: str) -> None:
    mapping = local_file_mapping(file_type=file_type)
    if should_pass:
        file = build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID, strict_type_validation=True)
        assert file.type == FileType(file_type)
    else:
        with pytest.raises(ValueError, match=expected_error):
            build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID, strict_type_validation=True)


@pytest.mark.parametrize(
    ("file_type", "should_pass", "expected_error"),
    [
        ("document", True, None),
        ("image", False, "Detected file type does not match"),
    ],
)
def test_build_from_tool_file_strict_validation(
    file_type: FileTypeValue,
    should_pass: bool,
    expected_error: str,
) -> None:
    """Strict type validation for tool_file."""
    mapping = tool_file_mapping(file_type=file_type)
    if should_pass:
        file = build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID, strict_type_validation=True)
        assert file.type == FileType(file_type)
    else:
        with pytest.raises(ValueError, match=expected_error):
            build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID, strict_type_validation=True)


def test_build_from_remote_url(mock_http_head: MagicMock) -> None:
    mapping = {
        "transfer_method": "remote_url",
        "url": TEST_REMOTE_URL,
        "type": "image",
    }
    file = build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID)
    assert file.transfer_method == FileTransferMethod.REMOTE_URL
    assert file.type == FileType.IMAGE
    assert file.filename == "remote_test.jpg"
    assert file.size == 2048


def test_build_from_mappings_accepts_remote_url_with_upload_file_id() -> None:
    mapping = {
        "transfer_method": "remote_url",
        "upload_file_id": TEST_UPLOAD_FILE_ID,
        "type": "image",
    }

    files = build_from_mappings(
        mappings=[mapping],
        tenant_id=TEST_TENANT_ID,
        signed_file_url_generator=_test_signed_file_url_generator,
    )

    assert len(files) == 1
    assert files[0].transfer_method == FileTransferMethod.REMOTE_URL
    assert files[0].remote_url == _test_signed_file_url_generator(upload_file_id=TEST_UPLOAD_FILE_ID)
    assert resolve_file_record_id(files[0].reference) == TEST_UPLOAD_FILE_ID
    assert files[0].storage_key == "test_key"


def test_build_from_remote_url_prefers_filename_extension_over_mimetype() -> None:
    mapping = {
        "transfer_method": "remote_url",
        "url": TEST_REMOTE_URL,
        "type": "document",
    }

    with patch(
        "factories.file_factory.builders.get_remote_file_info",
        return_value=("application/octet-stream", "report.docx", 99),
    ):
        file = build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID)

    assert file.filename == "report.docx"
    assert file.extension == ".docx"
    assert file.mime_type == "application/octet-stream"
    assert file.size == 99


@pytest.mark.parametrize(
    ("file_type", "should_pass", "expected_error"),
    [
        ("image", True, None),
        ("document", False, "Detected file type does not match the specified type"),
        ("video", False, "Detected file type does not match the specified type"),
    ],
)
def test_build_from_remote_url_strict_validation(
    mock_http_head: MagicMock, file_type: str, should_pass: bool, expected_error: str
) -> None:
    """Test strict type validation for remote_url."""
    mapping = {
        "transfer_method": "remote_url",
        "url": TEST_REMOTE_URL,
        "type": file_type,
    }
    if should_pass:
        file = build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID, strict_type_validation=True)
        assert file.type == FileType(file_type)
    else:
        with pytest.raises(ValueError, match=expected_error):
            build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID, strict_type_validation=True)


def test_build_from_remote_url_without_strict_validation(mock_http_head: MagicMock) -> None:
    """Test that remote_url allows type mismatch when strict_type_validation is False."""
    mapping = {
        "transfer_method": "remote_url",
        "url": TEST_REMOTE_URL,
        "type": "document",
    }
    file = build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID, strict_type_validation=False)
    assert file.transfer_method == FileTransferMethod.REMOTE_URL
    assert file.type == FileType.DOCUMENT
    assert file.filename == "remote_test.jpg"


def test_tool_file_not_found(file_records: FileRecords) -> None:
    """Test ToolFile not found in database."""
    file_records.session.delete(file_records.tool_file)
    file_records.session.commit()

    mapping = tool_file_mapping()
    with pytest.raises(ValueError, match=f"ToolFile {TEST_TOOL_FILE_ID} not found"):
        build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID)


def test_local_file_not_found(file_records: FileRecords) -> None:
    """Test UploadFile not found in database."""
    file_records.session.delete(file_records.upload_file)
    file_records.session.commit()

    mapping = local_file_mapping()
    with pytest.raises(ValueError, match="Invalid upload file"):
        build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID)


def test_build_without_type_specification() -> None:
    """Test the situation where no file type is specified"""
    mapping = {
        "transfer_method": "local_file",
        "upload_file_id": TEST_UPLOAD_FILE_ID,
        # type field is intentionally omitted
    }
    file = build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID)
    # Should automatically infer the type as "image" based on the file extension
    assert file.type == FileType.IMAGE


@pytest.mark.parametrize(
    ("file_type", "should_pass", "expected_error"),
    [
        ("image", True, None),
        ("video", False, "File validation failed"),
    ],
)
def test_file_validation_with_config(file_type: str, should_pass: bool, expected_error: str) -> None:
    """Test the validation of files and configurations"""
    mapping = local_file_mapping(file_type=file_type)
    if should_pass:
        file = build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID, config=TEST_CONFIG)
        assert file is not None
    else:
        with pytest.raises(ValueError, match=expected_error):
            build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID, config=TEST_CONFIG)


def test_invalid_transfer_method() -> None:
    """Test that invalid transfer method raises ValueError."""
    mapping = {
        "transfer_method": "invalid_method",
        "upload_file_id": TEST_UPLOAD_FILE_ID,
        "type": "image",
    }
    with pytest.raises(ValueError, match="'invalid_method' is not a valid FileTransferMethod"):
        build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID)


def test_invalid_uuid_format() -> None:
    """Test that invalid UUID format raises ValueError."""
    mapping = {
        "transfer_method": "local_file",
        "upload_file_id": "not-a-valid-uuid",
        "type": "image",
    }
    with pytest.raises(ValueError, match="Invalid upload file id format"):
        build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID)


def test_tenant_mismatch(file_records: FileRecords) -> None:
    """Test that tenant mismatch raises security error."""
    file_records.upload_file.tenant_id = "different_tenant_id"
    file_records.session.commit()

    mapping = local_file_mapping()
    with pytest.raises(ValueError, match="Invalid upload file"):
        build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID)


def test_build_from_mapping_scopes_upload_file_to_end_user() -> None:
    scope = FileAccessScope(
        tenant_id=TEST_TENANT_ID,
        user_id=TEST_END_USER_ID,
        user_from=UserFrom.END_USER,
        invoke_from=InvokeFrom.WEB_APP,
    )

    with bind_file_access_scope(scope):
        file = build_from_mapping(mapping=local_file_mapping(), tenant_id=TEST_TENANT_ID)

    assert resolve_file_record_id(file.reference) == TEST_UPLOAD_FILE_ID

    unauthorized_scope = FileAccessScope(
        tenant_id=TEST_TENANT_ID,
        user_id="different-end-user",
        user_from=UserFrom.END_USER,
        invoke_from=InvokeFrom.WEB_APP,
    )
    with bind_file_access_scope(unauthorized_scope):
        with pytest.raises(ValueError, match="Invalid upload file"):
            build_from_mapping(mapping=local_file_mapping(), tenant_id=TEST_TENANT_ID)


def test_build_from_mapping_scopes_tool_file_to_end_user() -> None:
    scope = FileAccessScope(
        tenant_id=TEST_TENANT_ID,
        user_id=TEST_END_USER_ID,
        user_from=UserFrom.END_USER,
        invoke_from=InvokeFrom.WEB_APP,
    )

    with bind_file_access_scope(scope):
        file = build_from_mapping(mapping=tool_file_mapping(), tenant_id=TEST_TENANT_ID)

    assert resolve_file_record_id(file.reference) == TEST_TOOL_FILE_ID

    unauthorized_scope = FileAccessScope(
        tenant_id=TEST_TENANT_ID,
        user_id="different-end-user",
        user_from=UserFrom.END_USER,
        invoke_from=InvokeFrom.WEB_APP,
    )
    with bind_file_access_scope(unauthorized_scope):
        with pytest.raises(ValueError, match=f"ToolFile {TEST_TOOL_FILE_ID} not found"):
            build_from_mapping(mapping=tool_file_mapping(), tenant_id=TEST_TENANT_ID)


def test_build_from_mapping_allows_granted_tool_file_for_other_end_user() -> None:
    """Tool files produced in this run must remain readable by later nodes (#41169).

    Workflow-as-tool from an agent binds an EndUser scope. Plugin downloads often
    store ToolFile.user_id as a different identity, so a grant is required.
    """
    unauthorized_scope = FileAccessScope(
        tenant_id=TEST_TENANT_ID,
        user_id="different-end-user",
        user_from=UserFrom.END_USER,
        invoke_from=InvokeFrom.WEB_APP,
    )
    with bind_file_access_scope(unauthorized_scope):
        grant_tool_file_access([TEST_TOOL_FILE_ID])
        file = build_from_mapping(mapping=tool_file_mapping(), tenant_id=TEST_TENANT_ID)

    assert resolve_file_record_id(file.reference) == TEST_TOOL_FILE_ID
    assert file.type == FileType.DOCUMENT


def test_disallowed_file_types() -> None:
    """Test that disallowed file types are rejected."""
    # Config that only allows image and document types
    restricted_config = FileUploadConfig(
        allowed_file_types=[FileType.IMAGE, FileType.DOCUMENT],
    )

    # Try to upload a video file
    mapping = local_file_mapping(file_type="video")
    with pytest.raises(ValueError, match="File validation failed"):
        build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID, config=restricted_config)


def test_disallowed_extensions(file_records: FileRecords) -> None:
    """Test that disallowed file extensions are rejected for custom type."""
    file_records.upload_file.extension = "exe"
    file_records.upload_file.name = "malicious.exe"
    file_records.upload_file.mime_type = "application/x-msdownload"
    file_records.session.commit()

    # Config that only allows specific extensions for custom files
    restricted_config = FileUploadConfig(
        allowed_file_extensions=[".txt", ".csv", ".json"],
    )

    # Mapping without specifying type (will be detected as custom)
    mapping = {
        "transfer_method": "local_file",
        "upload_file_id": TEST_UPLOAD_FILE_ID,
        "type": "custom",
    }

    with pytest.raises(ValueError, match="File validation failed"):
        build_from_mapping(mapping=mapping, tenant_id=TEST_TENANT_ID, config=restricted_config)


def test_custom_file_type_uses_extension_validation_under_strict_mode(file_records: FileRecords) -> None:
    """Custom form uploads are classified by the configured extension list.

    Strict MIME matching is skipped for the custom bucket, but the File still
    carries the detected type so LLM nodes can read known formats (#41236).
    """
    file_records.upload_file.extension = "txt"
    file_records.upload_file.name = "notes.txt"
    file_records.upload_file.mime_type = "text/plain"
    file_records.session.commit()

    custom_config = FileUploadConfig(
        allowed_file_types=[FileType.CUSTOM],
        allowed_file_extensions=[".txt"],
    )
    mapping = {
        "transfer_method": "local_file",
        "upload_file_id": TEST_UPLOAD_FILE_ID,
        "type": "custom",
    }

    file = build_from_mapping(
        mapping=mapping,
        tenant_id=TEST_TENANT_ID,
        config=custom_config,
        strict_type_validation=True,
    )

    assert file.type == FileType.DOCUMENT


@pytest.mark.parametrize("strict_type_validation", [False, True])
@pytest.mark.parametrize(
    ("extension", "name", "mime_type", "expected_type"),
    [
        ("jpg", "photo.jpg", "image/jpeg", FileType.IMAGE),
        ("pdf", "report.pdf", "application/pdf", FileType.DOCUMENT),
        ("m4a", "notes.m4a", "audio/mp4", FileType.AUDIO),
        ("mp4", "clip.mp4", "video/mp4", FileType.VIDEO),
        ("wma", "meeting.wma", "audio/x-ms-wma", FileType.AUDIO),
        ("xyz", "blob.xyz", "application/octet-stream", FileType.CUSTOM),
    ],
)
def test_custom_bucket_preserves_detected_type_for_llm(
    file_records: FileRecords,
    extension: str,
    name: str,
    mime_type: str,
    expected_type: FileType,
    strict_type_validation: bool,
) -> None:
    """Other File Types is an upload bucket, not a prompt-content type.

    Graphon LLM nodes skip ``FileType.CUSTOM``, so known files accepted through
    that bucket must keep their detected image/document/audio/video type.
    """
    file_records.upload_file.extension = extension
    file_records.upload_file.name = name
    file_records.upload_file.mime_type = mime_type
    file_records.session.commit()

    custom_config = FileUploadConfig(
        allowed_file_types=[FileType.CUSTOM],
        allowed_file_extensions=[f".{extension}"],
    )
    mapping = {
        "transfer_method": "local_file",
        "upload_file_id": TEST_UPLOAD_FILE_ID,
        "type": "custom",
    }

    file = build_from_mapping(
        mapping=mapping,
        tenant_id=TEST_TENANT_ID,
        config=custom_config,
        strict_type_validation=strict_type_validation,
    )

    assert file.type == expected_type
    assert file.filename == name


@pytest.mark.parametrize("strict_type_validation", [False, True])
@pytest.mark.parametrize("allow_documents", [False, True])
def test_custom_bucket_rejects_disallowed_extension_for_detected_document(
    file_records: FileRecords,
    strict_type_validation: bool,
    allow_documents: bool,
) -> None:
    """Detecting a document must not bypass the submitted custom bucket's allowlist."""
    file_records.upload_file.extension = "pdf"
    file_records.upload_file.name = "report.pdf"
    file_records.upload_file.mime_type = "application/pdf"
    file_records.session.commit()

    allowed_types = [FileType.CUSTOM]
    if allow_documents:
        allowed_types.append(FileType.DOCUMENT)

    with pytest.raises(ValueError, match="File validation failed"):
        build_from_mapping(
            mapping=local_file_mapping(file_type="custom"),
            tenant_id=TEST_TENANT_ID,
            config=FileUploadConfig(
                allowed_file_types=allowed_types,
                allowed_file_extensions=[".txt"],
            ),
            strict_type_validation=strict_type_validation,
        )


@pytest.mark.parametrize(
    ("detected", "specified", "strict", "expected"),
    [
        (FileType.IMAGE, "custom", True, FileType.IMAGE),
        (FileType.DOCUMENT, "custom", False, FileType.DOCUMENT),
        (FileType.CUSTOM, "custom", True, FileType.CUSTOM),
        (FileType.IMAGE, None, True, FileType.IMAGE),
        (FileType.AUDIO, "audio", True, FileType.AUDIO),
    ],
)
def test_resolve_file_type_custom_bucket_keeps_detected_type(
    detected: FileType,
    specified: str | None,
    strict: bool,
    expected: FileType,
) -> None:
    assert (
        _resolve_file_type(
            detected_file_type=detected,
            specified_type=specified,
            strict_type_validation=strict,
        )
        == expected
    )


def test_custom_bucket_document_is_attached_to_llm_prompt(file_records: FileRecords) -> None:
    """A Start-node Other File Types PDF must reach LLM prompt conversion (#41236)."""
    file_records.upload_file.extension = "pdf"
    file_records.upload_file.name = "report.pdf"
    file_records.upload_file.mime_type = "application/pdf"
    file_records.session.commit()

    file = build_from_mapping(
        mapping={
            "transfer_method": "local_file",
            "upload_file_id": TEST_UPLOAD_FILE_ID,
            "type": "custom",
        },
        tenant_id=TEST_TENANT_ID,
        config=FileUploadConfig(
            allowed_file_types=[FileType.CUSTOM],
            allowed_file_extensions=[".pdf"],
        ),
    )
    assert file.type == FileType.DOCUMENT

    variable_pool = VariablePool.empty()
    variable_pool.add(["start", "file"], file)
    prompt_content = DocumentPromptMessageContent(
        format="pdf",
        url="https://example.com/report.pdf",
        mime_type="application/pdf",
        filename="report.pdf",
    )

    with patch(
        "graphon.nodes.llm.llm_utils.file_manager.to_prompt_message_content",
        return_value=prompt_content,
    ) as mock_to_prompt:
        prompt_messages = llm_utils.handle_list_messages(
            messages=[
                LLMNodeChatModelMessage(
                    text="Read {{#start.file#}}",
                    role=PromptMessageRole.USER,
                    edition_type="basic",
                )
            ],
            context="",
            jinja2_variables=[],
            variable_pool=variable_pool,
            vision_detail_config=ImagePromptMessageContent.DETAIL.HIGH,
        )

    mock_to_prompt.assert_called_once()
    assert mock_to_prompt.call_args.args[0] is file
    last_content = prompt_messages[-1].content
    assert isinstance(last_content, list)
    assert any(part is prompt_content for part in last_content)


def test_custom_bucket_pdf_converts_to_document_prompt_content(
    file_records: FileRecords, config_overrides: Callable[..., None]
) -> None:
    """Detected type must produce document prompt content, not an unsupported placeholder."""
    file_records.upload_file.extension = "pdf"
    file_records.upload_file.name = "report.pdf"
    file_records.upload_file.mime_type = "application/pdf"
    file_records.session.commit()

    file = build_from_mapping(
        mapping={
            "transfer_method": "local_file",
            "upload_file_id": TEST_UPLOAD_FILE_ID,
            "type": "custom",
        },
        tenant_id=TEST_TENANT_ID,
        config=FileUploadConfig(
            allowed_file_types=[FileType.CUSTOM],
            allowed_file_extensions=[".pdf"],
        ),
    )
    assert file.type == FileType.DOCUMENT

    config_overrides(MULTIMODAL_SEND_FORMAT="url")
    with patch("graphon.file.helpers.resolve_file_url", return_value="https://files.example/report.pdf"):
        content = to_prompt_message_content(file)

    assert isinstance(content, DocumentPromptMessageContent)
    assert content.mime_type == "application/pdf"
    assert content.filename == "report.pdf"
    assert not isinstance(content, TextPromptMessageContent)
