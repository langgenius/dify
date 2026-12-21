from __future__ import annotations

from collections.abc import Callable
from typing import override

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.sql import Select

from core.db.session_factory import session_factory
from models import ToolFile, UploadFile
from repositories.file.file_grant_repository import apply_tool_file_filters, apply_upload_file_filters
from services.entities.file_access import FileAccessScopeView

from .protocols import FileAccessControllerProtocol
from .scope import get_current_file_access_scope


def require_scoped_upload_file_access(upload_file_id: str, controller: FileAccessControllerProtocol) -> None:
    """When a file access scope is active, require the upload to exist and be visible in that scope."""
    if controller.current_scope() is None:
        return
    with session_factory.create_session() as session:
        if controller.get_upload_file(session=session, file_id=upload_file_id) is None:
            raise ValueError(f"Upload file {upload_file_id} not found")


class DatabaseFileAccessController(FileAccessControllerProtocol):
    """Workflow-layer authorization helper for database-backed file lookups.

    Tenant scoping remains mandatory. When the current execution belongs to an
    end user, the lookup is additionally constrained to that end user's file
    ownership markers, plus upload and tool files explicitly granted by the
    current execution context.
    """

    _scope_getter: Callable[[], FileAccessScopeView | None]

    def __init__(
        self,
        *,
        scope_getter: Callable[[], FileAccessScopeView | None] = get_current_file_access_scope,
    ) -> None:
        """Accept a trusted scope provider; retain it without reading or changing grants."""
        self._scope_getter = scope_getter

    @override
    def current_scope(self) -> FileAccessScopeView | None:
        """Read the configured provider; return its current scope without changing grants."""
        return self._scope_getter()

    @override
    def apply_upload_file_filters(
        self,
        stmt: Select[tuple[UploadFile]],
        *,
        scope: FileAccessScopeView | None = None,
    ) -> Select[tuple[UploadFile]]:
        """Constrain an upload query using trusted scope facts; preserve all existing predicates."""
        return apply_upload_file_filters(stmt, scope=scope or self.current_scope())

    @override
    def apply_tool_file_filters(
        self,
        stmt: Select[tuple[ToolFile]],
        *,
        scope: FileAccessScopeView | None = None,
    ) -> Select[tuple[ToolFile]]:
        """Constrain a tool-file query using trusted scope facts; preserve all existing predicates."""
        return apply_tool_file_filters(stmt, scope=scope or self.current_scope())

    @override
    def get_upload_file(
        self,
        *,
        session: Session,
        file_id: str,
        scope: FileAccessScopeView | None = None,
    ) -> UploadFile | None:
        """Given an open session and trusted scope, return the authorized upload or None without writes."""
        resolved_scope = scope or self.current_scope()
        if resolved_scope is None:
            return session.get(UploadFile, file_id)

        stmt = self.apply_upload_file_filters(
            select(UploadFile).where(UploadFile.id == file_id),
            scope=resolved_scope,
        )
        return session.scalar(stmt)

    @override
    def get_tool_file(
        self,
        *,
        session: Session,
        file_id: str,
        scope: FileAccessScopeView | None = None,
    ) -> ToolFile | None:
        """Given an open session and trusted scope, return the authorized tool file or None without writes."""
        resolved_scope = scope or self.current_scope()
        if resolved_scope is None:
            return session.get(ToolFile, file_id)

        stmt = self.apply_tool_file_filters(
            select(ToolFile).where(ToolFile.id == file_id),
            scope=resolved_scope,
        )
        return session.scalar(stmt)
