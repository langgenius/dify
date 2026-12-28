import re
from datetime import UTC, datetime
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from factories.file_factory import builders
from factories.file_factory.remote import extract_filename, get_remote_file_info
from graphon.file import FileTransferMethod, FileType
from models import UploadFile


def _mock_head(monkeypatch: pytest.MonkeyPatch, url: str, headers: dict[str, str], status_code: int = 200) -> None:
    """Serve the headers only for a HEAD request to this URL that follows redirects."""
    served_url = url

    def _offline_request(method: str, url: str, follow_redirects: bool = False, **kwargs: object) -> httpx.Response:
        assert method == "HEAD"
        assert kwargs.get("stream_response") is not True
        if url != served_url:
            return httpx.Response(status_code=404)
        if not follow_redirects:
            return httpx.Response(status_code=302)
        return httpx.Response(status_code=status_code, headers=headers)

    monkeypatch.setattr("factories.file_factory.remote.remote_fetcher.make_request", _offline_request)


def _mock_head_then_get(
    monkeypatch: pytest.MonkeyPatch,
    url: str,
    *,
    head_status: int,
    get_headers: dict[str, str],
    get_status: int = 200,
) -> None:
    """Serve HEAD with head_status and fall back to streaming GET for this URL."""
    served_url = url

    def _offline_request(method: str, url: str, follow_redirects: bool = False, **kwargs: object) -> httpx.Response:
        if url != served_url:
            return httpx.Response(status_code=404)
        if not follow_redirects:
            return httpx.Response(status_code=302)
        if method == "HEAD":
            assert kwargs.get("stream_response") is not True
            return httpx.Response(status_code=head_status)
        if method == "GET":
            assert kwargs.get("stream_response") is True
            return httpx.Response(status_code=get_status, headers=get_headers)
        raise AssertionError(f"Unexpected method {method}")

    monkeypatch.setattr("factories.file_factory.remote.remote_fetcher.make_request", _offline_request)


@pytest.mark.parametrize(
    ("url", "headers", "expected"),
    [
        pytest.param(
            "http://example.com/some/path/file.pdf",
            {"Content-Disposition": "inline", "Content-Type": "application/pdf", "Content-Length": "123"},
            ("application/pdf", "file.pdf", 123),
            id="inline-without-filename",
        ),
        pytest.param(
            "http://example.com/downloads/data.bin",
            {"Content-Disposition": "attachment", "Content-Type": "application/octet-stream", "Content-Length": "456"},
            ("application/octet-stream", "data.bin", 456),
            id="attachment-without-filename",
        ),
        pytest.param(
            "http://example.com/ignored",
            {
                "Content-Disposition": 'attachment; filename="file name.jpg"',
                "Content-Type": "image/jpeg",
                "Content-Length": "789",
            },
            ("image/jpeg", "file name.jpg", 789),
            id="quoted-filename",
        ),
        pytest.param(
            "http://example.com/ignored",
            {"Content-Disposition": "attachment; filename*=UTF-8''file%20name.jpg", "Content-Type": "image/jpeg"},
            ("image/jpeg", "file name.jpg", -1),
            id="filename-star",
        ),
        pytest.param(
            "http://example.com/ignored",
            {
                "Content-Disposition": "attachment; filename*=UTF-8''%E6%B5%8B%E8%AF%95%E6%96%87%E4%BB%B6.jpg",
                "Content-Type": "image/jpeg",
            },
            ("image/jpeg", "测试文件.jpg", -1),
            id="filename-star-chinese",
        ),
        pytest.param(
            "http://example.com/static/file.txt",
            {"Content-Type": "text/plain", "Content-Length": "12"},
            ("text/plain", "file.txt", 12),
            id="no-content-disposition",
        ),
    ],
)
def test_get_remote_file_info(
    monkeypatch: pytest.MonkeyPatch, url: str, headers: dict[str, str], expected: tuple[str, str, int]
) -> None:
    _mock_head(monkeypatch, url, headers)

    assert get_remote_file_info(url) == expected


def test_get_remote_file_info_generates_filename_when_url_and_header_have_none(monkeypatch: pytest.MonkeyPatch) -> None:
    url = "http://example.com/test/"
    _mock_head(
        monkeypatch,
        url,
        {"Content-Disposition": "inline", "Content-Type": "application/octet-stream", "Content-Length": "7"},
    )

    mime_type, filename, file_size = get_remote_file_info(url)

    assert re.match(r"^[0-9a-f]{32}\.bin$", filename) is not None
    assert mime_type == "application/octet-stream"
    assert file_size == 7


@pytest.mark.parametrize("head_status", [405, 501])
def test_head_unsupported_falls_back_to_streaming_get(monkeypatch: pytest.MonkeyPatch, head_status: int) -> None:
    url = "http://example.com/download"
    _mock_head_then_get(
        monkeypatch,
        url,
        head_status=head_status,
        get_headers={
            "Content-Disposition": 'attachment; filename="report.pdf"',
            "Content-Type": "application/pdf",
            "Content-Length": "123",
        },
    )

    mime_type, filename, size = get_remote_file_info(url)

    assert filename == "report.pdf"
    assert mime_type == "application/pdf"
    assert size == 123


def test_head_not_found_keeps_url_guess_without_get_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    url = "http://example.com/download"
    _mock_head(monkeypatch, url, {}, status_code=404)

    mime_type, filename, size = get_remote_file_info(url)

    assert filename == "download"
    assert size == -1


@pytest.mark.parametrize(
    ("content_disposition", "expected"),
    [
        pytest.param('attachment; filename="test.txt"', "test.txt", id="quoted"),
        pytest.param('attachment; filename="my file.txt"', "my file.txt", id="quoted-with-space"),
        pytest.param("attachment; filename=test.txt", "test.txt", id="unquoted"),
        pytest.param('attachment; filename="file%20name.txt"', "file name.txt", id="percent-encoded"),
        pytest.param(
            'attachment; filename="file%20with%20quotes%20%26%20encoding.txt"',
            "file with quotes & encoding.txt",
            id="percent-encoded-ampersand",
        ),
        pytest.param("attachment; filename*=UTF-8''file%20name.txt", "file name.txt", id="star-utf8"),
        pytest.param(
            "attachment; filename*=UTF-8''%E6%B5%8B%E8%AF%95%E6%96%87%E4%BB%B6.txt", "测试文件.txt", id="star-chinese"
        ),
        pytest.param(
            "attachment; filename*=UTF-8''%E4%B8%AD%E6%96%87%E6%96%87%E4%BB%B6%20%28%E5%89%AF%E6%9C%AC%29.pdf",
            "中文文件 (副本).pdf",
            id="star-chinese-with-parentheses",
        ),
        pytest.param("attachment; filename*=UTF-8'en'file%20name.txt", "file name.txt", id="star-with-language"),
        pytest.param("attachment; filename*=''file%20name.txt", "file name.txt", id="star-without-charset"),
        # %E9 alone is invalid UTF-8, so only the declared charset can decode it.
        pytest.param("attachment; filename*=ISO-8859-1''caf%E9.txt", "café.txt", id="star-iso-8859-1"),
        pytest.param("attachment; filename*=INVALID-CHARSET''file%20name.txt", "file name.txt", id="star-bad-charset"),
        pytest.param("attachment; filename*=malformed%20filename.txt", "malformed filename.txt", id="star-malformed"),
        pytest.param(
            'attachment; filename="old.txt"; filename*=UTF-8\'\'new.txt"', "new.txt", id="star-wins-over-filename"
        ),
        pytest.param('attachment; filename="../../../etc/passwd"', "passwd", id="path-traversal"),
        pytest.param("attachment; filename*=UTF-8''..%2F..%2F..%2Fetc%2Fpasswd", "passwd", id="star-path-traversal"),
        pytest.param('attachment; filename=""', None, id="empty"),
        pytest.param('attachment; filename="   "', None, id="whitespace-only"),
    ],
)
def test_extract_filename_from_content_disposition(content_disposition: str, expected: str | None) -> None:
    """Header names follow RFC 5987 and can never carry a directory."""
    assert extract_filename("http://example.com/", content_disposition) == expected


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("http://example.com/path/file.txt", "file.txt"),
        ("http://example.com/path/file%20name.txt", "file name.txt"),
        ("http://example.com/", None),
        ("http://example.com/?query=value", None),
        ("http://example.com/path/file.txt?signature=abc123&expires=12345", "file.txt"),
        ("http://example.com/path/file.txt#section", "file.txt"),
        ("http://example.com/path/file.txt?token=xyz#section", "file.txt"),
        ("http://example.com/path/my%20file.txt?download=true", "my file.txt"),
        ("http://example.com/path/my%20file.txt#page=1", "my file.txt"),
        ("http://example.com/docs/%E4%B8%AD%E6%96%87%E6%96%87%E4%BB%B6.pdf?v=1", "中文文件.pdf"),
        ("http://example.com/file.bin?name=test&path=/some/path", "file.bin"),
        # %GG is not a valid escape, so it stays as written.
        ("http://example.com/path/file%20name%GG.txt?x=1", "file name%GG.txt"),
        ("/path/to/file.txt?extra=params", "file.txt"),
    ],
)
def test_extract_filename_from_url(url: str, expected: str | None) -> None:
    assert extract_filename(url, None) == expected


@pytest.mark.parametrize("sqlite_session", [(UploadFile,)], indirect=True)
class TestBuildFromDatasourceFile:
    """Tests for _build_from_datasource_file extension handling."""

    @staticmethod
    def _bind_session_factory(monkeypatch: pytest.MonkeyPatch, sqlite_engine: Engine) -> None:
        """Bind builder-owned sessions to the test database."""
        factory = sessionmaker(bind=sqlite_engine, expire_on_commit=False)
        monkeypatch.setattr(builders.session_factory, "create_session", factory)

    @staticmethod
    def _make_datasource_file(*, key: str, mime_type: str = "text/csv") -> UploadFile:
        return UploadFile(
            tenant_id=str(uuid4()),
            storage_type=StorageType.LOCAL,
            key=key,
            name=key.split("/")[-1],
            size=123,
            extension=key.rsplit(".", maxsplit=1)[-1] if "." in key else "",
            mime_type=mime_type,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=str(uuid4()),
            created_at=datetime.now(UTC),
            used=False,
            source_url=f"https://example.com/{key}",
        )

    def test_extension_passed_without_doubled_dot(
        self, monkeypatch: pytest.MonkeyPatch, sqlite_engine: Engine, sqlite_session: Session
    ) -> None:
        """Regression: standardize_file_type must receive the extension exactly once-prefixed.

        Previously the call was ``standardize_file_type(extension="." + extension, ...)`` while
        ``extension`` already had a leading dot, producing ``"..csv"``. The mitigating
        ``lstrip(".")`` inside ``standardize_file_type`` masked the bug from end users, but the
        argument shape itself was wrong and showed up in any caller that didn't strip dots.
        """
        captured: dict[str, str] = {}

        def fake_standardize(*, extension: str = "", mime_type: str = "") -> FileType:
            captured["extension"] = extension
            captured["mime_type"] = mime_type
            return FileType.DOCUMENT

        monkeypatch.setattr(builders, "standardize_file_type", fake_standardize)

        datasource_file = self._make_datasource_file(key="folder/data.csv", mime_type="text/csv")
        sqlite_session.add(datasource_file)
        sqlite_session.commit()
        self._bind_session_factory(monkeypatch, sqlite_engine)

        access_controller = MagicMock()
        access_controller.apply_upload_file_filters = lambda stmt: stmt

        file = builders._build_from_datasource_file(
            mapping={"datasource_file_id": datasource_file.id, "transfer_method": "datasource_file"},
            tenant_id=datasource_file.tenant_id,
            transfer_method=FileTransferMethod.DATASOURCE_FILE,
            access_controller=access_controller,
        )

        assert captured["extension"] == ".csv", (
            f"standardize_file_type received {captured['extension']!r}; expected single-dot '.csv'"
        )
        assert captured["mime_type"] == "text/csv"
        assert file.extension == ".csv"
        assert file.transfer_method == FileTransferMethod.DATASOURCE_FILE

    def test_extension_falls_back_to_bin_when_key_has_no_dot(
        self, monkeypatch: pytest.MonkeyPatch, sqlite_engine: Engine, sqlite_session: Session
    ) -> None:
        captured: dict[str, str] = {}

        def fake_standardize(*, extension: str = "", mime_type: str = "") -> FileType:
            captured["extension"] = extension
            return FileType.CUSTOM

        monkeypatch.setattr(builders, "standardize_file_type", fake_standardize)

        datasource_file = self._make_datasource_file(key="dotless-key", mime_type="application/octet-stream")
        sqlite_session.add(datasource_file)
        sqlite_session.commit()
        self._bind_session_factory(monkeypatch, sqlite_engine)

        access_controller = MagicMock()
        access_controller.apply_upload_file_filters = lambda stmt: stmt

        file = builders._build_from_datasource_file(
            mapping={"datasource_file_id": datasource_file.id, "transfer_method": "datasource_file"},
            tenant_id=datasource_file.tenant_id,
            transfer_method=FileTransferMethod.DATASOURCE_FILE,
            access_controller=access_controller,
        )

        assert captured["extension"] == ".bin"
        assert file.extension == ".bin"
        assert file.transfer_method == FileTransferMethod.DATASOURCE_FILE

    def test_datasource_file_is_scoped_to_tenant(
        self, monkeypatch: pytest.MonkeyPatch, sqlite_engine: Engine, sqlite_session: Session
    ) -> None:
        datasource_file = self._make_datasource_file(key="folder/data.csv")
        sqlite_session.add(datasource_file)
        sqlite_session.commit()
        self._bind_session_factory(monkeypatch, sqlite_engine)

        access_controller = MagicMock()
        access_controller.apply_upload_file_filters = lambda stmt: stmt

        with pytest.raises(ValueError, match=f"DatasourceFile {datasource_file.id} not found"):
            builders._build_from_datasource_file(
                mapping={"datasource_file_id": datasource_file.id, "transfer_method": "datasource_file"},
                tenant_id=str(uuid4()),
                transfer_method=FileTransferMethod.DATASOURCE_FILE,
                access_controller=access_controller,
            )
