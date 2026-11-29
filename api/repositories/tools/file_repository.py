"""Read committed tool file metadata after invocation has released its transaction."""

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from models import ToolFile


def load_tool_file_metadata(
    sessions: sessionmaker[Session], tenant_id: str, file_ids: set[str]
) -> dict[str, tuple[str, str, str, int]]:
    with sessions() as session:
        rows = session.execute(
            select(ToolFile.id, ToolFile.name, ToolFile.mimetype, ToolFile.size).where(
                ToolFile.tenant_id == tenant_id, ToolFile.id.in_(file_ids)
            )
        )
        return {row_id: (row_id, name, mimetype, size) for row_id, name, mimetype, size in rows}
