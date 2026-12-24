from collections.abc import Callable
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest

from core.app.task_pipeline.message_file_utils import (
    MessageFileInfoDict,
    extract_tool_file_uuid,
    normalize_basename,
    prepare_file_dict,
)
from core.tools.signature import verify_tool_file_signature
from graphon.file import FileTransferMethod, FileType
from models.enums import CreatorUserRole
from models.model import MessageFile, UploadFile
from models.tools import ToolFile
from tests.helpers.unit.model_factories import make_upload_file

_FILES_URL = "https://files.example.com"


@pytest.fixture(autouse=True)
def files_url(config_overrides: Callable[..., None]) -> None:
    config_overrides(FILES_URL=_FILES_URL)


def _message_file(
    transfer_method: FileTransferMethod, *, url: str | None = None, upload_file_id: str | None = None
) -> MessageFile:
    message_file = MessageFile(
        message_id="message-1",
        type=FileType.IMAGE,
        transfer_method=transfer_method,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        url=url,
        upload_file_id=upload_file_id,
    )
    message_file.id = "message-file-1"
    return message_file


def _expected(
    transfer_method: str,
    *,
    url: str,
    filename: str = "file",
    extension: str = "",
    mime_type: str = "application/octet-stream",
    size: int = 0,
    upload_file_id: str = "message-file-1",
    remote_url: str | None = "",
) -> MessageFileInfoDict:
    return {
        "related_id": "message-file-1",
        "extension": extension,
        "filename": filename,
        "size": size,
        "mime_type": mime_type,
        "transfer_method": transfer_method,
        "type": "image",
        "url": url,
        "upload_file_id": upload_file_id,
        "remote_url": remote_url,
    }


@pytest.mark.parametrize(
    ("url", "filename", "extension"),
    [
        ("https://cdn.example.com/a/photo.final.jpg?size=1.5", "photo.final.jpg", ".jpg"),
        ("https://cdn.example.com/a/photo", "photo", ""),
    ],
)
def test_remote_file_keeps_its_source_url(url: str, filename: str, extension: str) -> None:
    result = prepare_file_dict(_message_file(FileTransferMethod.REMOTE_URL, url=url), {})

    assert result == _expected("remote_url", url=url, filename=filename, extension=extension, remote_url=url)


def test_remote_file_without_url_uses_defaults() -> None:
    result = prepare_file_dict(_message_file(FileTransferMethod.REMOTE_URL), {})

    assert result == _expected("remote_url", url="", remote_url=None)


@pytest.mark.parametrize(
    ("upload", "metadata"),
    [
        pytest.param(
            make_upload_file(file_id="upload-1", name="report.pdf", size=123, extension="pdf", mime_type="text/pdf"),
            {"filename": "report.pdf", "size": 123, "extension": ".pdf", "mime_type": "text/pdf"},
            id="metadata",
        ),
        pytest.param(
            make_upload_file(file_id="upload-1", name="README", size=0, extension="", mime_type=""),
            {"filename": "README"},
            id="empty-metadata",
        ),
        pytest.param(None, {}, id="missing-upload-row"),
    ],
)
def test_local_file_uses_upload_metadata_and_a_signed_url(
    upload: UploadFile | None, metadata: dict[str, str | int]
) -> None:
    uploads = {"other": make_upload_file(file_id="other")}
    if upload is not None:
        uploads[upload.id] = upload

    result = prepare_file_dict(_message_file(FileTransferMethod.LOCAL_FILE, upload_file_id="upload-1"), uploads)

    url = urlsplit(result["url"])
    assert f"{url.scheme}://{url.netloc}{url.path}" == f"{_FILES_URL}/files/upload-1/file-preview"
    assert set(parse_qs(url.query)) == {"timestamp", "nonce", "sign"}
    assert result == {
        **_expected("local_file", url=result["url"], upload_file_id="upload-1"),
        **metadata,
    }


def test_file_type_is_reported() -> None:
    message_file = _message_file(FileTransferMethod.REMOTE_URL)
    message_file.type = FileType.CUSTOM

    assert prepare_file_dict(message_file, {})["type"] == "custom"


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_external_tool_file_url_is_not_signed(scheme: str) -> None:
    url = f"{scheme}://cdn.example.com/chart.v2.png?x=1.5"

    result = prepare_file_dict(_message_file(FileTransferMethod.TOOL_FILE, url=url), {})

    assert result == _expected("tool_file", url=url, filename="chart.v2.png", extension=".png")


@pytest.mark.parametrize(
    ("url", "filename", "tool_file_id", "extension"),
    [
        ("/files/tools/tool-1.png?old=1", "tool-1.png", "tool-1", ".png"),
        ("tool-1", "tool-1", "tool-1", ".bin"),
        ("tool-1.123456789", "tool-1.123456789", "tool-1", ".123456789"),
        ("tool-1.1234567890", "tool-1.1234567890", "tool-1", ".bin"),
    ],
    ids=["path-and-query", "no-extension", "longest-extension", "overlong-extension"],
)
def test_stored_tool_file_gets_a_fresh_signature(url: str, filename: str, tool_file_id: str, extension: str) -> None:
    result = prepare_file_dict(_message_file(FileTransferMethod.TOOL_FILE, url=url), {})

    signed = urlsplit(result["url"])
    assert f"{signed.scheme}://{signed.netloc}{signed.path}" == f"{_FILES_URL}/files/tools/{tool_file_id}{extension}"
    query = parse_qs(signed.query)
    assert verify_tool_file_signature(tool_file_id, query["timestamp"][0], query["nonce"][0], query["sign"][0])
    assert result == _expected("tool_file", url=result["url"], filename=filename, extension=extension)


@pytest.mark.parametrize(
    ("transfer_method", "value"),
    [(FileTransferMethod.TOOL_FILE, "tool_file"), (FileTransferMethod.DATASOURCE_FILE, "datasource_file")],
)
def test_file_without_a_resolvable_url_uses_defaults(transfer_method: FileTransferMethod, value: str) -> None:
    assert prepare_file_dict(_message_file(transfer_method), {}) == _expected(value, url="")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("report.pdf", "report.pdf"),
        ("../nested/dir/report.pdf", "report.pdf"),
        (r"C:\nested\report.pdf", "report.pdf"),
        ("  report.pdf  ", "report.pdf"),
        (None, None),
        ("", None),
        ("   ", None),
        (".", None),
        ("..", None),
        ("dir/..", None),
    ],
)
def test_normalize_basename_extracts_safe_filename_or_none(raw: str | None, expected: str | None) -> None:
    assert normalize_basename(raw) == expected


@pytest.mark.parametrize(
    ("upload_file_id", "url", "matches"),
    [
        ("ABCD1234-1234-5678-ABCD-1234567890AB", None, "abcd1234-1234-5678-abcd-1234567890ab"),
        (None, "/files/tools/ABCD1234-1234-5678-ABCD-1234567890AB.pdf", "abcd1234-1234-5678-abcd-1234567890ab"),
        (None, "ABCD1234-1234-5678-ABCD-1234567890AB.pdf?token=1", "abcd1234-1234-5678-abcd-1234567890ab"),
        (None, "/files/tools/not-a-uuid.pdf", None),
        ("not-a-uuid", "/files/tools/abcd1234-1234-5678-abcd-1234567890ab.pdf", None),
        (None, None, None),
    ],
)
def test_extract_tool_file_uuid_canonicalizes_valid_references(
    upload_file_id: str | None, url: str | None, matches: str | None
) -> None:
    message_file = _message_file(FileTransferMethod.TOOL_FILE, url=url, upload_file_id=upload_file_id)

    assert extract_tool_file_uuid(message_file) == matches


@pytest.mark.parametrize(
    ("tool_name", "tool_size", "use_uppercase_url", "expected_filename", "expected_size"),
    [
        pytest.param("../nested/report.pdf", 4096, False, "report.pdf", 4096, id="normalized-basename"),
        pytest.param("..", -5, True, "{id}.pdf", 0, id="fallback-name-and-clamped-size"),
        pytest.param("uppercase.pdf", 1234, True, "uppercase.pdf", 1234, id="uppercase-uuid-url"),
    ],
)
def test_tool_file_backfills_metadata_and_signs_canonical_uuid(
    tool_name: str,
    tool_size: int,
    use_uppercase_url: bool,
    expected_filename: str,
    expected_size: int,
) -> None:
    tool_id = str(uuid4())
    tool_file = ToolFile(
        tenant_id="tenant-1",
        user_id="account-1",
        conversation_id=None,
        file_key="generated/report",
        name=tool_name,
        mimetype="application/pdf",
        size=tool_size,
    )
    tool_file.id = tool_id
    url_id = tool_id.upper() if use_uppercase_url else tool_id
    message_file = _message_file(
        FileTransferMethod.TOOL_FILE,
        url=f"/files/tools/{url_id}.pdf",
        upload_file_id=None if use_uppercase_url else tool_id,
    )

    result = prepare_file_dict(message_file, {}, tool_files_map={tool_id: tool_file})

    signed = urlsplit(result["url"])
    assert f"{signed.scheme}://{signed.netloc}{signed.path}" == f"{_FILES_URL}/files/tools/{tool_id}.pdf"
    query = parse_qs(signed.query)
    assert verify_tool_file_signature(tool_id, query["timestamp"][0], query["nonce"][0], query["sign"][0])
    assert result == _expected(
        "tool_file",
        url=result["url"],
        filename=expected_filename.format(id=tool_id),
        extension=".pdf",
        mime_type="application/pdf",
        size=expected_size,
        upload_file_id=tool_id,
    )
