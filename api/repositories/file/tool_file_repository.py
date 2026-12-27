"""Tenant-scoped persistence for tool-generated file metadata."""

from collections.abc import Collection

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from models.tools import ToolFile
from services.entities.file_access import ToolFileMetadata


class ToolFileRepository:
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._sessions = session_factory

    def owned_mp4_ids(self, *, tenant_id: str, user_id: str, file_ids: Collection[str]) -> set[str]:
        """Return only stored MP4 IDs owned by the given workspace and user, without loading file contents."""
        if not file_ids:
            return set()
        with self._sessions() as session:
            return set(
                session.scalars(
                    select(ToolFile.id).where(
                        ToolFile.tenant_id == tenant_id,
                        ToolFile.user_id == user_id,
                        ToolFile.mimetype == "video/mp4",
                        ToolFile.id.in_(file_ids),
                    )
                )
            )

    def read_metadata(self, *, tenant_id: str, file_ids: Collection[str]) -> dict[str, ToolFileMetadata]:
        """Return the tenant's committed metadata in a fresh, independently owned read session.

        Missing or foreign file IDs are omitted. An empty collection performs
        no query. Closing the session leaves only detached metadata.
        """
        if not file_ids:
            return {}
        with self._sessions() as session:
            rows = session.execute(
                select(ToolFile.id, ToolFile.name, ToolFile.mimetype, ToolFile.size).where(
                    ToolFile.tenant_id == tenant_id,
                    ToolFile.id.in_(file_ids),
                )
            )
            return {
                file_id: ToolFileMetadata(id=file_id, name=name, mime_type=mime_type, size=size)
                for file_id, name, mime_type, size in rows
            }
