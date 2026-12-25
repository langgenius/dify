from sqlalchemy.orm import Session, sessionmaker

from models.tools import ToolFile
from repositories.file.tool_file_repository import ToolFileRepository
from services.entities.file_access import ToolFileMetadata


def test_read_metadata_returns_only_committed_tenant_files(sqlite_session_factory: sessionmaker[Session]) -> None:
    """Project a batch of matching records without returning ORM instances or foreign metadata."""
    owned = ToolFile(
        tenant_id="tenant-1",
        user_id="user-1",
        conversation_id=None,
        file_key="tools/report.png",
        name="report.png",
        mimetype="image/png",
        size=42,
    )
    foreign = ToolFile(
        tenant_id="tenant-2",
        user_id="user-2",
        conversation_id=None,
        file_key="tools/foreign.png",
        name="foreign.png",
        mimetype="image/png",
        size=100,
    )
    owned_id, foreign_id = owned.id, foreign.id
    with sqlite_session_factory.begin() as session:
        session.add_all([owned, foreign])

    repository = ToolFileRepository(session_factory=sqlite_session_factory)
    assert repository.read_metadata(tenant_id="tenant-1", file_ids=[]) == {}
    metadata = repository.read_metadata(tenant_id="tenant-1", file_ids=[owned_id, foreign_id, "missing-file"])
    assert metadata == {
        owned_id: ToolFileMetadata(id=owned_id, name="report.png", mime_type="image/png", size=42),
    }


def test_owned_mp4_ids_scopes_to_tenant_user_and_mp4_mimetype(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Return only committed MP4 IDs owned by both the tenant and user."""
    owned_mp4 = ToolFile(
        tenant_id="tenant-1",
        user_id="user-1",
        conversation_id=None,
        file_key="tools/clip.mp4",
        name="clip.mp4",
        mimetype="video/mp4",
        size=128,
    )
    other_tenant_mp4 = ToolFile(
        tenant_id="tenant-2",
        user_id="user-1",
        conversation_id=None,
        file_key="tools/other-tenant.mp4",
        name="other-tenant.mp4",
        mimetype="video/mp4",
        size=64,
    )
    other_user_mp4 = ToolFile(
        tenant_id="tenant-1",
        user_id="user-2",
        conversation_id=None,
        file_key="tools/other-user.mp4",
        name="other-user.mp4",
        mimetype="video/mp4",
        size=64,
    )
    non_mp4 = ToolFile(
        tenant_id="tenant-1",
        user_id="user-1",
        conversation_id=None,
        file_key="tools/frame.png",
        name="frame.png",
        mimetype="image/png",
        size=32,
    )
    ids = [owned_mp4.id, other_tenant_mp4.id, other_user_mp4.id, non_mp4.id]
    owned_mp4_id = owned_mp4.id
    with sqlite_session_factory.begin() as session:
        session.add_all([owned_mp4, other_tenant_mp4, other_user_mp4, non_mp4])

    repository = ToolFileRepository(session_factory=sqlite_session_factory)
    assert repository.owned_mp4_ids(tenant_id="tenant-1", user_id="user-1", file_ids=[]) == set()
    assert repository.owned_mp4_ids(
        tenant_id="tenant-1",
        user_id="user-1",
        file_ids=[*ids, "missing-id"],
    ) == {owned_mp4_id}
