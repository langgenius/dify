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
