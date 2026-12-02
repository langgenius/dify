from io import BytesIO
from unittest.mock import MagicMock

import pytest

from services.entities.file_grant_entities import (
    FileContent,
    FileContentRecord,
    FileGrantClaims,
    FileGrantContext,
    FileGrantOwnerRequest,
    FileGrantScope,
    FileKind,
    FileRef,
    GatewayUploadGrantClaims,
    ResolvedFile,
)
from services.errors.file_grant import AppNotFoundError, EndUserNotFoundError, InvalidSubjectError
from services.file_grant_service import (
    MAX_RUN_USER_BYTES,
    RUN_CREATOR_SERVICE_API_USER,
    FileGrantService,
)

ENV_ID = "11111111-1111-4111-8111-111111111111"
TENANT_ID = "22222222-2222-4222-8222-222222222222"
APP_ID = "33333333-3333-4333-8333-333333333333"
SUBJECT = "AAAAJDExMTExMTExLTExMTEtNDExMS04MTExLTExMTExMTExMTExMQAAABBzZXJ2aWNlX2FwaV91c2VyAAAABWFsaWNl"


def _service() -> tuple[FileGrantService, MagicMock, MagicMock, MagicMock, MagicMock]:
    repository = MagicMock()
    repository.get_or_create_subject.return_value = "end-user-1"
    repository.get_subject.return_value = "end-user-1"
    repository.resolve_owned_files.return_value = list[ResolvedFile | None]()
    repository.get_owned_content_record.return_value = None
    files = MagicMock()
    tokens = MagicMock()
    tokens.issue_content_urls.return_value = ("https://files/content", "http://files/content")
    remote_files = MagicMock()
    service = FileGrantService(
        repository=repository,
        files=files,
        tokens=tokens,
        remote_files=remote_files,
    )
    return service, repository, files, tokens, remote_files


def _claims(*scopes: FileGrantScope, subject: str = SUBJECT, is_anonymous: bool = False) -> FileGrantClaims:
    return FileGrantClaims(
        tenant_id=TENANT_ID,
        app_id=APP_ID,
        subject=subject,
        is_anonymous=is_anonymous,
        scopes=list(scopes),
        exp=2000,
    )


@pytest.mark.parametrize(
    ("kind", "subject_id", "expected_encoded", "expected_session_id"),
    [
        (
            "webapp_end_user",
            "22222222-2222-4222-8222-222222222222",
            "AAAAJDExMTExMTExLTExMTEtNDExMS04MTExLTExMTExMTExMTExMQAAAA93ZWJhcHBfZW5kX3VzZXIAAAAkMjIyMjIyMjItMjIyMi00MjIyLTgyMjItMjIyMjIyMjIyMjIy",
            "wDy-KneIDd7aX-yc9lJpMD87tWMspk-M-t7HEgIs7gc",
        ),
        (
            "service_api_user",
            "alice",
            "AAAAJDExMTExMTExLTExMTEtNDExMS04MTExLTExMTExMTExMTExMQAAABBzZXJ2aWNlX2FwaV91c2VyAAAABWFsaWNl",
            "hw7jZCNSLYePkzeAa6uD7N4F8sPLYsIi8iBttCdW4Uw",
        ),
        (
            "service_api_user",
            "用户/张三:测试",
            "AAAAJDExMTExMTExLTExMTEtNDExMS04MTExLTExMTExMTExMTExMQAAABBzZXJ2aWNlX2FwaV91c2VyAAAAFOeUqOaIty_lvKDkuIk65rWL6K-V",
            "_Fr5ldlcUKJN7gFupS5ADGx2ebOBeaNrDZ_uPLQ789Y",
        ),
        (
            "service_api_user",
            "  alice \t ",
            "AAAAJDExMTExMTExLTExMTEtNDExMS04MTExLTExMTExMTExMTExMQAAABBzZXJ2aWNlX2FwaV91c2VyAAAACiAgYWxpY2UgCSA",
            "KtZmUHtvVhpAxxQCAUMHkTERLABsoyjESK4kh4jriQ4",
        ),
        (
            "service_api_user",
            "a ",
            "AAAAJDExMTExMTExLTExMTEtNDExMS04MTExLTExMTExMTExMTExMQAAABBzZXJ2aWNlX2FwaV91c2VyAAAAAmEg",
            "l_dQxVaWaf034Q2GPcEyffxXDPl4y3qiJUEFWfzgKwI",
        ),
        (
            "service_api_user",
            "\x1f",
            "AAAAJDExMTExMTExLTExMTEtNDExMS04MTExLTExMTExMTExMTExMQAAABBzZXJ2aWNlX2FwaV91c2VyAAAAAR8",
            "0FBZQ7Ki7yL7ZJwhuVaE5PvcQeYvqHEHnQy0-7HtZCM",
        ),
    ],
)
def test_shared_subject_and_session_id_vectors(
    kind: str,
    subject_id: str,
    expected_encoded: str,
    expected_session_id: str,
) -> None:
    """Shared Go + Python golden vectors for subject encoding and session_id hashing."""
    if kind == RUN_CREATOR_SERVICE_API_USER:
        FileGrantService.validate_run_user(subject_id)
    encoded = FileGrantService.encode_run_subject(environment_id=ENV_ID, kind=kind, subject_id=subject_id)
    assert encoded == expected_encoded
    assert FileGrantService.session_id_for_subject(encoded) == expected_session_id


@pytest.mark.parametrize(
    "invalid_user",
    [
        "",
        "   ",
        "\t\n",
        "\u00a0",
        "ali\x00ce",
        "a" * (MAX_RUN_USER_BYTES + 1),
        "中" * (MAX_RUN_USER_BYTES // 3 + 1),
    ],
)
def test_validate_run_user_rejects_invalid_values(invalid_user: str) -> None:
    with pytest.raises(InvalidSubjectError):
        FileGrantService.validate_run_user(invalid_user)


def test_validate_run_user_accepts_exact_utf8_byte_limit() -> None:
    FileGrantService.validate_run_user("a" * MAX_RUN_USER_BYTES)
    FileGrantService.validate_run_user("中" * (MAX_RUN_USER_BYTES // 3))


def test_ensure_owner_materializes_and_returns_end_user_id() -> None:
    service, repository, _files, _tokens, _remote_files = _service()

    result = service.ensure_owner(
        FileGrantOwnerRequest(tenant_id=TENANT_ID, app_id=APP_ID, subject=SUBJECT, is_anonymous=True)
    )

    assert result.end_user_id == "end-user-1"
    repository.get_or_create_subject.assert_called_once_with(
        tenant_id=TENANT_ID,
        app_id=APP_ID,
        session_id=FileGrantService.session_id_for_subject(SUBJECT),
        external_user_id=SUBJECT[:255],
        is_anonymous=True,
    )


def test_ensure_owner_raises_when_app_not_found() -> None:
    service, repository, _files, _tokens, _remote_files = _service()
    repository.get_or_create_subject.return_value = None

    with pytest.raises(AppNotFoundError):
        service.ensure_owner(FileGrantOwnerRequest(tenant_id=TENANT_ID, app_id=APP_ID, subject=SUBJECT))


def test_store_gateway_upload_maps_user_to_service_api_subject() -> None:
    service, repository, files, _tokens, _remote_files = _service()
    gateway_claims = GatewayUploadGrantClaims(
        tenant_id=TENANT_ID,
        app_id=APP_ID,
        environment_id=ENV_ID,
        scopes=[FileGrantScope.UPLOAD],
        exp=2000,
    )
    stream = BytesIO(b"hello")

    service.store_gateway_upload(
        claims=gateway_claims,
        user="用户/张三:测试",
        filename="doc.txt",
        stream=stream,
        mimetype="text/plain",
    )

    expected_subject = FileGrantService.encode_run_subject(
        environment_id=ENV_ID,
        kind=RUN_CREATOR_SERVICE_API_USER,
        subject_id="用户/张三:测试",
    )
    repository.get_or_create_subject.assert_called_once_with(
        tenant_id=TENANT_ID,
        app_id=APP_ID,
        session_id=FileGrantService.session_id_for_subject(expected_subject),
        external_user_id=expected_subject[:255],
        is_anonymous=False,
    )
    files.store_upload_stream.assert_called_once()


def test_store_produced_rejects_unknown_app_before_reading_the_file() -> None:
    service, repository, files, _tokens, _remote_files = _service()
    repository.get_or_create_subject.return_value = None
    stream = BytesIO(b"produced content")

    with pytest.raises(AppNotFoundError):
        service.store_produced(
            claims=_claims(FileGrantScope.PRODUCE),
            filename="result.txt",
            stream=stream,
            mimetype="text/plain",
        )

    assert stream.tell() == 0
    files.store_produced.assert_not_called()


def test_store_remote_upload_rejects_unknown_app_before_fetching() -> None:
    service, repository, _files, _tokens, remote_files = _service()
    repository.get_or_create_subject.return_value = None

    with pytest.raises(AppNotFoundError):
        service.store_remote_upload(
            claims=_claims(FileGrantScope.UPLOAD),
            url="https://example.com/report.pdf",
        )

    remote_files.fetch.assert_not_called()


def test_resolve_never_creates_end_user_and_raises_when_missing() -> None:
    service, repository, _files, _tokens, _remote_files = _service()
    repository.get_subject.return_value = None

    with pytest.raises(EndUserNotFoundError):
        service.resolve_file_access(
            claims=_claims(FileGrantScope.RESOLVE),
            refs=(FileRef(id="upload-1", kind=FileKind.UPLOAD),),
        )

    repository.get_or_create_subject.assert_not_called()
    repository.resolve_owned_files.assert_not_called()


def test_load_preview_never_creates_end_user_and_opens_owned_record() -> None:
    service, repository, files, _tokens, _remote_files = _service()
    record = FileContentRecord(
        name="report.pdf",
        size=10,
        mime_type="application/pdf",
        storage_key="upload_files/report.pdf",
        extension="pdf",
    )
    expected = FileContent(
        name="report.pdf",
        size=10,
        mime_type="application/pdf",
        stream=iter([b"0123456789"]),
        extension="pdf",
    )
    repository.get_owned_content_record.return_value = record
    files.open_content.return_value = expected

    result = service.load_preview(
        claims=_claims(FileGrantScope.RESOLVE),
        file_id="upload-1",
        kind=FileKind.UPLOAD,
    )

    assert result is expected
    repository.get_or_create_subject.assert_not_called()
    repository.get_owned_content_record.assert_called_once_with(
        context=FileGrantContext(TENANT_ID, APP_ID, "end-user-1"),
        file_id="upload-1",
        kind=FileKind.UPLOAD,
    )
