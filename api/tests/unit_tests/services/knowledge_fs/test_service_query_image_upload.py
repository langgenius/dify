from __future__ import annotations

from datetime import datetime
from io import BytesIO
from typing import override

import pytest
from sqlalchemy import delete, event, select
from sqlalchemy.orm import Session, sessionmaker

from core.app.file_access import DatabaseFileAccessController
from extensions.storage.storage_type import StorageType
from models.enums import ApiTokenType, CreatorUserRole
from models.model import ApiToken, UploadFile
from repositories.knowledge_fs.query_image_file_repository import SQLAlchemyQueryImageFileRepository
from services.knowledge_fs.authorization import KnowledgeFSServiceApiProfile
from services.knowledge_fs.errors import KnowledgeFSQueryImageError
from services.knowledge_fs.query_image_files import QUERY_IMAGE_MAX_BYTES
from services.knowledge_fs.query_images import QueryImageReader
from services.knowledge_fs.service_query_image_upload import ServiceQueryImages

TOKEN_ID = "00000000-0000-4000-8000-000000000001"
OTHER_TOKEN_ID = "00000000-0000-4000-8000-000000000002"
TENANT_ID = "00000000-0000-4000-8000-000000000003"
FILE_ID = "00000000-0000-4000-8000-000000000004"
PNG = b"\x89PNG\r\n\x1a\nimage"
PROFILE = KnowledgeFSServiceApiProfile(TENANT_ID, "control", TOKEN_ID, TOKEN_ID, "space", 1, 1, 1, 1, 1)
SUBJECT = f"dify-dataset-api-key:{TOKEN_ID}"


class ImageStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def save(self, filename: str, data: bytes) -> None:
        self.objects[filename] = data

    def delete(self, filename: str) -> None:
        self.objects.pop(filename, None)


@pytest.fixture
def storage() -> ImageStorage:
    return ImageStorage()


@pytest.fixture
def image_files(sqlite_session_factory: sessionmaker[Session]) -> SQLAlchemyQueryImageFileRepository:
    return SQLAlchemyQueryImageFileRepository(
        session_maker=sqlite_session_factory, file_access=DatabaseFileAccessController()
    )


@pytest.fixture
def reader(image_files: SQLAlchemyQueryImageFileRepository, storage: ImageStorage) -> QueryImageReader:
    return QueryImageReader(
        files=image_files, load_stream=lambda key: iter([storage.objects[key]]), signing_key="test-secret"
    )


@pytest.fixture
def images(storage: ImageStorage, image_files: SQLAlchemyQueryImageFileRepository) -> ServiceQueryImages:
    return ServiceQueryImages(
        files=image_files,
        storage=storage,
        storage_type=StorageType.LOCAL.value,
    )


def _seed_token(
    sqlite_session: Session,
    *,
    token_id: str = TOKEN_ID,
    tenant_id: str = TENANT_ID,
    token_type: ApiTokenType = ApiTokenType.DATASET,
) -> None:
    sqlite_session.add(ApiToken(id=token_id, tenant_id=tenant_id, type=token_type, token=f"token-{token_id}"))
    sqlite_session.commit()


def _record(*, role: CreatorUserRole = CreatorUserRole.DATASET_API_KEY, owner: str = TOKEN_ID) -> UploadFile:
    record = UploadFile(
        tenant_id=TENANT_ID,
        storage_type=StorageType.LOCAL,
        key="image-key",
        name="image.png",
        size=len(PNG),
        extension="png",
        mime_type="image/png",
        created_by_role=role,
        created_by=owner,
        created_at=datetime(2026, 7, 21, 12, 0),
        used=False,
    )
    record.id = FILE_ID
    return record


def test_upload_admission_and_inner_load_use_same_active_key_owner(
    reader: QueryImageReader, sqlite_session: Session, storage: ImageStorage, images: ServiceQueryImages
) -> None:
    objects = storage.objects
    _seed_token(sqlite_session)

    response = images.upload(profile=PROFILE, filename="image.png", mime_type="image/png", stream=BytesIO(PNG))

    upload = sqlite_session.get(UploadFile, response["upload_file_id"])
    assert upload is not None
    assert upload.created_by_role is CreatorUserRole.DATASET_API_KEY
    assert upload.created_by == TOKEN_ID
    assert upload.tenant_id == TENANT_ID
    assert upload.key.startswith(f"upload_files/{TENANT_ID}/")
    assert response == {"upload_file_id": upload.id, "byte_size": len(PNG), "mime_type": "image/png"}
    assert objects[upload.key] == PNG

    images.validate_references(profile=PROFILE, upload_file_ids=[upload.id])

    sqlite_session.expire_all()
    marked = sqlite_session.get(UploadFile, upload.id)
    assert marked is not None
    assert marked.used_by == TOKEN_ID  # StringUUID receives the bare token id, never the subject prefix.
    assert marked.used

    result = reader.load(tenant_id=TENANT_ID, account_id=SUBJECT, upload_file_id=upload.id)
    assert result.body == PNG


@pytest.mark.parametrize(
    ("role", "owner", "actor", "tenant"),
    [
        (CreatorUserRole.DATASET_API_KEY, OTHER_TOKEN_ID, SUBJECT, TENANT_ID),
        (CreatorUserRole.ACCOUNT, TOKEN_ID, SUBJECT, TENANT_ID),
        (CreatorUserRole.END_USER, TOKEN_ID, SUBJECT, TENANT_ID),
        (CreatorUserRole.DATASET_API_KEY, TOKEN_ID, TOKEN_ID, TENANT_ID),
        (CreatorUserRole.DATASET_API_KEY, TOKEN_ID, SUBJECT, "foreign-tenant"),
    ],
)
def test_query_images_never_cross_creator_role_key_or_tenant(
    sqlite_session: Session,
    reader: QueryImageReader,
    image_files: SQLAlchemyQueryImageFileRepository,
    storage: ImageStorage,
    role: CreatorUserRole,
    owner: str,
    actor: str,
    tenant: str,
) -> None:
    objects = storage.objects
    _seed_token(sqlite_session)
    upload = _record(role=role, owner=owner)
    upload.tenant_id = tenant
    objects[upload.key] = PNG
    sqlite_session.add(upload)
    sqlite_session.commit()

    with pytest.raises(KnowledgeFSQueryImageError, match="not found"):
        image_files.check_references(
            tenant_id=TENANT_ID,
            account_id=actor,
            upload_file_ids=[FILE_ID],
            mark_used=True,
        )
    with pytest.raises(KnowledgeFSQueryImageError, match="not found"):
        reader.load(tenant_id=TENANT_ID, account_id=actor, upload_file_id=FILE_ID)

    sqlite_session.expire_all()
    persisted = sqlite_session.get(UploadFile, FILE_ID)
    assert persisted is not None
    assert not persisted.used


@pytest.mark.parametrize("subject", [SUBJECT, "dify-dataset-api-key:", "dify-dataset-api-key:invalid"])
def test_revoked_or_invalid_service_subject_cannot_read(reader: QueryImageReader, subject: str) -> None:
    # No ApiToken row: deleted credentials are revoked, so admission fails before any file lookup.

    with pytest.raises(KnowledgeFSQueryImageError, match="not found"):
        reader.load(tenant_id=TENANT_ID, account_id=subject, upload_file_id=FILE_ID)


@pytest.mark.parametrize(
    ("body", "mime_type", "filename", "code"),
    [
        (b"", "image/png", "image.png", "QUERY_IMAGE_EMPTY"),
        (PNG, "image/jpeg", "image.jpg", "QUERY_IMAGE_MIME_MISMATCH"),
        (b"<svg/>", "image/svg+xml", "image.svg", "QUERY_IMAGE_MIME_UNSUPPORTED"),
        (b"not-an-image", "image/png", "image.png", "QUERY_IMAGE_CONTENT_UNSUPPORTED"),
        (PNG, "image/png", "../image.png", "invalid_filename"),
        (b"x" * (QUERY_IMAGE_MAX_BYTES + 1), "image/png", "image.png", "QUERY_IMAGE_TOO_LARGE"),
    ],
)
def test_upload_rejects_invalid_input_before_storage(
    sqlite_session: Session,
    storage: ImageStorage,
    images: ServiceQueryImages,
    body: bytes,
    mime_type: str,
    filename: str,
    code: str,
) -> None:
    _seed_token(sqlite_session)
    with pytest.raises(KnowledgeFSQueryImageError) as error:
        images.upload(profile=PROFILE, filename=filename, mime_type=mime_type, stream=BytesIO(body))
    assert error.value.code == code
    assert not storage.objects
    assert sqlite_session.scalar(select(UploadFile)) is None


@pytest.mark.parametrize("failure", ["commit", "storage", "revoke"])
def test_upload_failure_cleans_its_object(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    storage: ImageStorage,
    images: ServiceQueryImages,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    _seed_token(sqlite_session)

    def boom(session: Session) -> None:
        session.flush()
        raise RuntimeError("injected database failure")

    def save(key: str, body: bytes) -> None:
        storage.objects[key] = body
        if failure == "storage":
            raise RuntimeError("injected partial storage failure")
        if failure == "revoke":
            sqlite_session.execute(delete(ApiToken).where(ApiToken.id == TOKEN_ID))
            sqlite_session.commit()

    monkeypatch.setattr(storage, "save", save)
    if failure == "commit":
        event.listen(sqlite_session_factory.class_, "before_commit", boom)
    try:
        with pytest.raises(KnowledgeFSQueryImageError if failure == "revoke" else RuntimeError):
            images.upload(profile=PROFILE, filename="image.png", mime_type="image/png", stream=BytesIO(PNG))
    finally:
        if failure == "commit":
            event.remove(sqlite_session_factory.class_, "before_commit", boom)
    assert not storage.objects
    assert sqlite_session.scalar(select(UploadFile)) is None


def test_revoked_key_is_rejected_before_reading_or_marking_images(images: ServiceQueryImages) -> None:
    stream = BytesIO(PNG)
    with pytest.raises(KnowledgeFSQueryImageError) as error:
        images.upload(profile=PROFILE, filename="image.png", mime_type="image/png", stream=stream)
    assert error.value.code == "QUERY_IMAGE_NOT_FOUND"
    assert stream.tell() == 0
    with pytest.raises(KnowledgeFSQueryImageError) as error:
        images.validate_references(PROFILE, [FILE_ID])
    assert error.value.code == "QUERY_IMAGE_NOT_FOUND"


def test_upload_releases_database_connection_before_read_and_storage(
    sqlite_session_factory: sessionmaker[Session],
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    images: ServiceQueryImages,
    storage: ImageStorage,
) -> None:
    _seed_token(sqlite_session)
    engine = sqlite_session_factory.kw["bind"]
    checked_out: set[object] = set()

    def checkout(_connection: object, record: object, _proxy: object) -> None:
        checked_out.add(record)

    def checkin(_connection: object, record: object) -> None:
        checked_out.discard(record)

    class Stream(BytesIO):
        @override
        def read(self, size: int | None = -1, /) -> bytes:
            assert not checked_out
            return super().read(size)

    def save(key: str, body: bytes) -> None:
        assert not checked_out
        storage.objects[key] = body

    event.listen(engine, "checkout", checkout)
    event.listen(engine, "checkin", checkin)
    monkeypatch.setattr(storage, "save", save)
    try:
        images.upload(profile=PROFILE, filename="image.png", mime_type="image/png", stream=Stream(PNG))
        assert not checked_out
    finally:
        event.remove(engine, "checkout", checkout)
        event.remove(engine, "checkin", checkin)
