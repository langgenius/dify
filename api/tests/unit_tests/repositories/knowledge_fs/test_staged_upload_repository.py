"""Staged-upload rows: each step locks the row, applies the domain's decision and keeps the file in step."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.orm import Session, sessionmaker

from domain.knowledge_fs.staged_upload import StagedUploadAbortStep, StagedUploadFileRelease
from enums.creator import CreatorUserRole
from enums.knowledge_fs import KnowledgeFSStagedUploadStatus as Status
from extensions.storage.storage_type import StorageType
from models.knowledge_fs import KnowledgeFSControlSpace, KnowledgeFSControlSpaceState, KnowledgeFSStagedUpload
from models.model import UploadFile
from repositories.knowledge_fs.staged_upload_repository import SQLAlchemyStagedUploadRepository
from services.knowledge_fs.uploads.contracts import (
    ClaimedDocument,
    ClaimReplay,
    ClaimToRun,
    NewStagedUpload,
    PreparedUploadSession,
    StoredFile,
)
from services.knowledge_fs.uploads.errors import (
    KnowledgeFSStagedUploadConflictError,
    KnowledgeFSStagedUploadNotFoundError,
)

_WORKSPACE = "00000000-0000-0000-0000-000000000001"
_ACCOUNT = "00000000-0000-0000-0000-000000000002"
_SPACE = "00000000-0000-0000-0000-000000000003"
_OTHER_SPACE = "00000000-0000-0000-0000-000000000004"
_KNOWLEDGE_SPACE = "00000000-0000-0000-0000-000000000005"
_FILE = "00000000-0000-0000-0000-000000000006"
_UPLOAD = "00000000-0000-0000-0000-000000000007"
_KEY = f"upload_files/{_WORKSPACE}/guide.pdf"
_NOW = datetime(2026, 8, 10, 12, tzinfo=UTC)
_LATER = datetime(2026, 8, 10, 13)


class StorageUnavailableError(Exception):
    pass


class RecordingStorage:
    def __init__(self) -> None:
        self.deleted: list[str] = []
        self.failing = False

    def delete(self, filename: str) -> None:
        if self.failing:
            raise StorageUnavailableError(filename)
        self.deleted.append(filename)


@pytest.fixture
def storage() -> RecordingStorage:
    return RecordingStorage()


@pytest.fixture
def repository(
    sqlite_session_factory: sessionmaker[Session], storage: RecordingStorage
) -> SQLAlchemyStagedUploadRepository:
    return SQLAlchemyStagedUploadRepository(session_maker=sqlite_session_factory, storage=storage)


def _file(*, account_id: str = _ACCOUNT) -> UploadFile:
    file = UploadFile(
        tenant_id=_WORKSPACE,
        storage_type=StorageType.LOCAL,
        key=_KEY,
        name="guide.pdf",
        size=7,
        extension="pdf",
        mime_type="application/pdf",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=account_id,
        created_at=datetime(2026, 8, 10),
        used=False,
    )
    file.id = _FILE
    return file


def _row(
    *,
    status: Status = Status.UPLOADED,
    expires_at: datetime = _LATER,
    control_space_id: str | None = None,
    upload_session_id: str | None = None,
    last_error_code: str | None = None,
) -> KnowledgeFSStagedUpload:
    row = KnowledgeFSStagedUpload(
        tenant_id=_WORKSPACE,
        account_id=_ACCOUNT,
        upload_file_id=_FILE,
        file_name="guide.pdf",
        content_type="application/pdf",
        size_bytes=7,
        checksum_sha256_base64="checksum",
        expires_at=expires_at,
        status=status,
        control_space_id=_SPACE if upload_session_id else control_space_id,
        knowledge_space_id=_KNOWLEDGE_SPACE if upload_session_id else None,
        upload_session_id=upload_session_id,
    )
    row.last_error_code = last_error_code
    if status is Status.CLAIMED:
        row.document_asset_id = "asset-0"
        row.compilation_job_id = "job-0"
        row.claimed_at = datetime(2026, 8, 10, 11)
    row.id = _UPLOAD
    return row


def _seed(session_maker: sessionmaker[Session], *items: object) -> None:
    with session_maker.begin() as session:
        session.add_all(items)


def _stored(session_maker: sessionmaker[Session]) -> KnowledgeFSStagedUpload:
    with session_maker() as session:
        row = session.get(KnowledgeFSStagedUpload, _UPLOAD)
        if row is None:
            raise LookupError(_UPLOAD)
        session.expunge(row)
        return row


def _begin(
    repository: SQLAlchemyStagedUploadRepository, *, account_id: str = _ACCOUNT, space: str = _SPACE
) -> ClaimReplay | ClaimToRun:
    return repository.begin_claim(
        workspace_id=_WORKSPACE, account_id=account_id, upload_id=_UPLOAD, control_space_id=space, now=_NOW
    )


def test_add_keeps_the_row_without_a_time_zone(
    repository: SQLAlchemyStagedUploadRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    _seed(sqlite_session_factory, _file())

    staged = repository.add(
        NewStagedUpload(
            workspace_id=_WORKSPACE,
            account_id=_ACCOUNT,
            file=StoredFile(id=_FILE, name="guide.pdf", key=_KEY, mime_type="application/pdf", size=7),
            content_type="application/pdf",
            checksum_sha256_base64="checksum",
            expires_at=_NOW,
        )
    )

    assert (staged.file_name, staged.size_bytes, staged.status) == ("guide.pdf", 7, Status.UPLOADED)
    assert staged.expires_at == datetime(2026, 8, 10, 12)


def test_add_keeps_a_file_another_row_owns_when_the_row_cannot_be_written(
    repository: SQLAlchemyStagedUploadRepository,
    sqlite_session_factory: sessionmaker[Session],
    storage: RecordingStorage,
) -> None:
    _seed(sqlite_session_factory, _file(), _row())
    duplicate = NewStagedUpload(
        workspace_id=_WORKSPACE,
        account_id=_ACCOUNT,
        file=StoredFile(id=_FILE, name="guide.pdf", key=_KEY, mime_type=None, size=7),
        content_type="application/pdf",
        checksum_sha256_base64="checksum",
        expires_at=_NOW,
    )

    with pytest.raises(Exception, match="UNIQUE"):
        repository.add(duplicate)

    assert storage.deleted == []
    with sqlite_session_factory() as session:
        assert session.get(UploadFile, _FILE) is not None
    assert _stored(sqlite_session_factory).status is Status.UPLOADED


def test_add_removes_its_own_file_when_the_row_cannot_be_written(
    repository: SQLAlchemyStagedUploadRepository,
    sqlite_session_factory: sessionmaker[Session],
    storage: RecordingStorage,
) -> None:
    _seed(sqlite_session_factory, _file())
    empty = NewStagedUpload(
        workspace_id=_WORKSPACE,
        account_id=_ACCOUNT,
        file=StoredFile(id=_FILE, name="guide.pdf", key=_KEY, mime_type=None, size=0),
        content_type="application/pdf",
        checksum_sha256_base64="checksum",
        expires_at=_NOW,
    )

    with pytest.raises(Exception, match="CHECK"):
        repository.add(empty)

    assert storage.deleted == [_KEY]
    with sqlite_session_factory() as session:
        assert session.get(UploadFile, _FILE) is None


def test_a_claim_starts_on_an_uploaded_row(
    repository: SQLAlchemyStagedUploadRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    _seed(sqlite_session_factory, _file(), _row())

    beginning = _begin(repository)

    assert isinstance(beginning, ClaimToRun)
    assert (beginning.file.upload_file_key, beginning.prepared_session) == (_KEY, None)
    stored = _stored(sqlite_session_factory)
    assert (stored.status, stored.control_space_id, stored.row_version) == (Status.CLAIMING, _SPACE, 1)


def test_a_claim_past_its_time_leaves_an_unclaimed_row_for_cleanup(
    repository: SQLAlchemyStagedUploadRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    _seed(sqlite_session_factory, _file(), _row(expires_at=datetime(2026, 8, 10, 12)))

    with pytest.raises(KnowledgeFSStagedUploadNotFoundError):
        _begin(repository)
    stored = _stored(sqlite_session_factory)
    assert (stored.status, stored.row_version) == (Status.UPLOADED, 0)


def test_a_claim_past_its_time_records_the_expiry_of_a_row_being_claimed(
    repository: SQLAlchemyStagedUploadRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    _seed(
        sqlite_session_factory,
        _file(),
        _row(status=Status.CLAIMING, control_space_id=_SPACE, expires_at=datetime(2026, 8, 10, 12)),
    )

    with pytest.raises(KnowledgeFSStagedUploadNotFoundError):
        _begin(repository)
    assert _stored(sqlite_session_factory).status is Status.EXPIRED


def test_cleanup_removes_the_file_of_a_row_a_claim_found_expired(
    repository: SQLAlchemyStagedUploadRepository,
    sqlite_session_factory: sessionmaker[Session],
    storage: RecordingStorage,
) -> None:
    _seed(sqlite_session_factory, _file(), _row(expires_at=datetime(2026, 8, 10, 12)))
    with pytest.raises(KnowledgeFSStagedUploadNotFoundError):
        _begin(repository)

    assert repository.expire_unclaimed(now=_NOW, limit=10) == 1
    assert repository.expire_unclaimed(now=_NOW, limit=10) == 0

    assert storage.deleted == [_KEY]
    assert _stored(sqlite_session_factory).status is Status.EXPIRED


def test_cleanup_keeps_the_file_of_an_expired_row_with_an_upload_session(
    repository: SQLAlchemyStagedUploadRepository,
    sqlite_session_factory: sessionmaker[Session],
    storage: RecordingStorage,
) -> None:
    _seed(
        sqlite_session_factory,
        _file(),
        _row(status=Status.FAILED, expires_at=datetime(2026, 8, 10, 12), upload_session_id="session-1"),
    )
    with pytest.raises(KnowledgeFSStagedUploadNotFoundError):
        _begin(repository)

    assert repository.expire_unclaimed(now=_NOW, limit=10) == 0

    assert storage.deleted == []
    assert _stored(sqlite_session_factory).status is Status.EXPIRED


def test_a_claim_into_another_space_changes_nothing(
    repository: SQLAlchemyStagedUploadRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    _seed(sqlite_session_factory, _file(), _row(status=Status.CLAIMING, control_space_id=_SPACE))

    with pytest.raises(KnowledgeFSStagedUploadConflictError):
        _begin(repository, space=_OTHER_SPACE)
    assert _stored(sqlite_session_factory).row_version == 0


@pytest.mark.parametrize("missing", ["row", "file", "owner"])
def test_a_claim_of_a_row_or_file_the_account_does_not_own_is_not_found(
    repository: SQLAlchemyStagedUploadRepository, sqlite_session_factory: sessionmaker[Session], missing: str
) -> None:
    items: list[object] = []
    if missing != "row":
        items.append(_row())
    if missing == "owner":
        items.append(_file(account_id=_OTHER_SPACE))

    _seed(sqlite_session_factory, *items)

    with pytest.raises(KnowledgeFSStagedUploadNotFoundError):
        _begin(repository)


@pytest.mark.parametrize(
    ("state", "knowledge_space_id", "expected"),
    [
        (KnowledgeFSControlSpaceState.ACTIVE, _KNOWLEDGE_SPACE, _KNOWLEDGE_SPACE),
        (KnowledgeFSControlSpaceState.PROVISIONING, _KNOWLEDGE_SPACE, None),
    ],
)
def test_only_an_active_space_names_its_knowledge_space(
    repository: SQLAlchemyStagedUploadRepository,
    sqlite_session_factory: sessionmaker[Session],
    state: KnowledgeFSControlSpaceState,
    knowledge_space_id: str,
    expected: str | None,
) -> None:
    space = KnowledgeFSControlSpace(
        tenant_id=_WORKSPACE,
        owner_account_id=_ACCOUNT,
        provisioning_key="provision",
        knowledge_space_id=knowledge_space_id,
        state=state,
    )
    space.id = _SPACE
    _seed(sqlite_session_factory, space)

    assert repository.active_knowledge_space_id(workspace_id=_WORKSPACE, control_space_id=_SPACE) == expected
    assert repository.active_knowledge_space_id(workspace_id=_WORKSPACE, control_space_id=_OTHER_SPACE) is None


@pytest.mark.parametrize(("status", "recorded"), [(Status.CLAIMING, True), (Status.FAILED, False)])
def test_an_upload_session_is_recorded_only_while_the_claim_holds_the_row(
    repository: SQLAlchemyStagedUploadRepository,
    sqlite_session_factory: sessionmaker[Session],
    status: Status,
    recorded: bool,
) -> None:
    _seed(sqlite_session_factory, _file(), _row(status=status, control_space_id=_SPACE))

    result = repository.record_upload_session(
        workspace_id=_WORKSPACE,
        account_id=_ACCOUNT,
        upload_id=_UPLOAD,
        control_space_id=_SPACE,
        knowledge_space_id=_KNOWLEDGE_SPACE,
        upload_session_id="session-1",
    )

    assert result is recorded
    assert _stored(sqlite_session_factory).upload_session_id == ("session-1" if recorded else None)


def test_finishing_a_claim_marks_the_row_and_its_file_used(
    repository: SQLAlchemyStagedUploadRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    _seed(sqlite_session_factory, _file(), _row(status=Status.CLAIMING, upload_session_id="session-1"))

    def finish() -> ClaimedDocument:
        return repository.finish_claim(
            workspace_id=_WORKSPACE,
            account_id=_ACCOUNT,
            upload_id=_UPLOAD,
            document_asset_id="asset-1",
            compilation_job_id="job-1",
            now=_NOW,
        )

    first = finish()
    second = finish()

    assert first == ClaimedDocument(upload_id=_UPLOAD, document_asset_id="asset-1", compilation_job_id="job-1")
    assert second == first
    stored = _stored(sqlite_session_factory)
    assert (stored.status, stored.claimed_at) == (Status.CLAIMED, datetime(2026, 8, 10, 12))
    with sqlite_session_factory() as session:
        file = session.get(UploadFile, _FILE)
        assert file is not None
        assert (file.used, file.used_by) == (True, _ACCOUNT)


def test_finishing_a_missing_claim_is_not_found(repository: SQLAlchemyStagedUploadRepository) -> None:
    with pytest.raises(KnowledgeFSStagedUploadNotFoundError):
        _finish(repository)


@pytest.mark.parametrize("status", [Status.FAILED, Status.ABORTED])
def test_finishing_a_claim_that_left_claiming_changes_nothing(
    repository: SQLAlchemyStagedUploadRepository, sqlite_session_factory: sessionmaker[Session], status: Status
) -> None:
    _seed(sqlite_session_factory, _file(), _row(status=status, upload_session_id="session-1"))

    with pytest.raises(KnowledgeFSStagedUploadConflictError):
        _finish(repository)
    assert _stored(sqlite_session_factory).row_version == 0


def test_a_claim_finished_before_answers_with_its_documents(
    repository: SQLAlchemyStagedUploadRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    _seed(sqlite_session_factory, _file(), _row(status=Status.CLAIMING, upload_session_id="session-1"))
    _finish(repository)

    assert _begin(repository) == ClaimReplay(
        document=ClaimedDocument(upload_id=_UPLOAD, document_asset_id="asset-1", compilation_job_id="job-1")
    )


def test_a_resumed_claim_names_its_prepared_session(
    repository: SQLAlchemyStagedUploadRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    _seed(
        sqlite_session_factory,
        _file(),
        _row(status=Status.CLAIMING, control_space_id=_SPACE, upload_session_id="session-1"),
    )

    beginning = _begin(repository)

    assert isinstance(beginning, ClaimToRun)
    assert beginning.prepared_session == PreparedUploadSession(
        upload_session_id="session-1", knowledge_space_id=_KNOWLEDGE_SPACE
    )


def _finish(repository: SQLAlchemyStagedUploadRepository) -> ClaimedDocument:
    return repository.finish_claim(
        workspace_id=_WORKSPACE,
        account_id=_ACCOUNT,
        upload_id=_UPLOAD,
        document_asset_id="asset-1",
        compilation_job_id="job-1",
        now=_NOW,
    )


@pytest.mark.parametrize(("status", "after"), [(Status.CLAIMING, Status.FAILED), (Status.CLAIMED, Status.CLAIMED)])
def test_a_failed_claim_is_recorded_unless_the_row_was_claimed(
    repository: SQLAlchemyStagedUploadRepository,
    sqlite_session_factory: sessionmaker[Session],
    status: Status,
    after: Status,
) -> None:
    _seed(sqlite_session_factory, _file(), _row(status=status, upload_session_id="session-1"))

    repository.record_claim_failure(workspace_id=_WORKSPACE, account_id=_ACCOUNT, upload_id=_UPLOAD, error_code="E")
    repository.record_claim_failure(workspace_id=_WORKSPACE, account_id=_ACCOUNT, upload_id="missing", error_code="E")

    stored = _stored(sqlite_session_factory)
    assert stored.status is after
    assert stored.last_error_code == ("E" if after is Status.FAILED else None)


def test_discarding_removes_the_bytes_once(
    repository: SQLAlchemyStagedUploadRepository,
    sqlite_session_factory: sessionmaker[Session],
    storage: RecordingStorage,
) -> None:
    _seed(sqlite_session_factory, _file(), _row())

    def abort() -> StagedUploadAbortStep | None:
        return repository.abort(workspace_id=_WORKSPACE, account_id=_ACCOUNT, upload_id=_UPLOAD)

    assert abort() is StagedUploadAbortStep.ABORT
    assert abort() is StagedUploadAbortStep.ALREADY_ENDED
    assert repository.abort(workspace_id=_WORKSPACE, account_id=_ACCOUNT, upload_id="missing") is None
    assert storage.deleted == [_KEY]
    stored = _stored(sqlite_session_factory)
    assert (stored.status, stored.last_error_code) == (Status.ABORTED, None)


def test_a_discard_commits_even_when_storage_fails_and_cleanup_retries_the_file(
    repository: SQLAlchemyStagedUploadRepository,
    sqlite_session_factory: sessionmaker[Session],
    storage: RecordingStorage,
) -> None:
    _seed(sqlite_session_factory, _file(), _row())
    storage.failing = True

    step = repository.abort(workspace_id=_WORKSPACE, account_id=_ACCOUNT, upload_id=_UPLOAD)

    assert step is StagedUploadAbortStep.ABORT
    stored = _stored(sqlite_session_factory)
    assert (stored.status, stored.last_error_code) == (Status.ABORTED, StagedUploadFileRelease.PENDING)

    storage.failing = False
    assert repository.expire_unclaimed(now=_NOW, limit=10) == 0
    assert repository.expire_unclaimed(now=_NOW, limit=10) == 0
    assert storage.deleted == [_KEY]
    assert _stored(sqlite_session_factory).last_error_code is None


def test_a_prepared_row_keeps_its_bytes(
    repository: SQLAlchemyStagedUploadRepository,
    sqlite_session_factory: sessionmaker[Session],
    storage: RecordingStorage,
) -> None:
    _seed(sqlite_session_factory, _file(), _row(status=Status.FAILED, upload_session_id="session-1"))

    step = repository.abort(workspace_id=_WORKSPACE, account_id=_ACCOUNT, upload_id=_UPLOAD)

    assert step is StagedUploadAbortStep.PREPARED
    assert storage.deleted == []


@pytest.mark.parametrize(
    ("row", "expired"),
    [
        (_row(expires_at=datetime(2026, 8, 10, 12)), 1),
        (_row(expires_at=datetime(2026, 7, 1, 12)), 1),
        (_row(), 0),
        (_row(expires_at=datetime(2026, 8, 10, 11), upload_session_id="session-1"), 0),
        (_row(status=Status.CLAIMING, expires_at=datetime(2026, 8, 10, 11)), 0),
    ],
)
def test_cleanup_expires_only_unclaimed_rows_past_their_time_without_a_session(
    repository: SQLAlchemyStagedUploadRepository,
    sqlite_session_factory: sessionmaker[Session],
    storage: RecordingStorage,
    row: KnowledgeFSStagedUpload,
    expired: int,
) -> None:
    _seed(sqlite_session_factory, _file(), row)

    assert repository.expire_unclaimed(now=_NOW, limit=10) == expired
    assert storage.deleted == [_KEY] * expired
    stored = _stored(sqlite_session_factory)
    assert (stored.status is Status.EXPIRED) is bool(expired)
    assert stored.last_error_code is None


def test_cleanup_keeps_the_mark_while_storage_fails(
    repository: SQLAlchemyStagedUploadRepository,
    sqlite_session_factory: sessionmaker[Session],
    storage: RecordingStorage,
) -> None:
    _seed(sqlite_session_factory, _file(), _row(expires_at=datetime(2026, 8, 10, 12)))
    storage.failing = True

    assert repository.expire_unclaimed(now=_NOW, limit=10) == 1

    stored = _stored(sqlite_session_factory)
    assert (stored.status, stored.last_error_code) == (Status.EXPIRED, StagedUploadFileRelease.PENDING)


@pytest.mark.parametrize(
    ("row", "removed"),
    [
        (_row(status=Status.EXPIRED, last_error_code=StagedUploadFileRelease.PENDING), True),
        (
            _row(
                status=Status.ABORTED,
                expires_at=datetime(2026, 8, 3, 13),
                last_error_code=StagedUploadFileRelease.PENDING,
            ),
            True,
        ),
        (
            _row(
                status=Status.EXPIRED,
                expires_at=datetime(2026, 8, 3, 12),
                last_error_code=StagedUploadFileRelease.PENDING,
            ),
            False,
        ),
        (_row(status=Status.EXPIRED), False),
        (_row(status=Status.ABORTED, last_error_code="UploadFailed"), False),
        (
            _row(
                status=Status.EXPIRED,
                upload_session_id="session-1",
                last_error_code=StagedUploadFileRelease.PENDING,
            ),
            False,
        ),
        (_row(status=Status.FAILED, last_error_code=StagedUploadFileRelease.PENDING), False),
    ],
)
def test_cleanup_retries_only_marked_ended_rows_within_the_window(
    repository: SQLAlchemyStagedUploadRepository,
    sqlite_session_factory: sessionmaker[Session],
    storage: RecordingStorage,
    row: KnowledgeFSStagedUpload,
    removed: bool,
) -> None:
    _seed(sqlite_session_factory, _file(), row)

    assert repository.expire_unclaimed(now=_NOW, limit=10) == 0

    assert storage.deleted == ([_KEY] if removed else [])
    assert (_stored(sqlite_session_factory).last_error_code is None) is (removed or row.last_error_code is None)
