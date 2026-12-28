from __future__ import annotations

from collections.abc import Callable
from typing import override

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql import Select

from core.db.session_factory import session_factory
from enums.creator import CreatorUserRole
from models import ToolFile, UploadFile
from services.entities.file_access import FileAccessScopeView

from .protocols import FileAccessControllerProtocol
from .scope import get_current_file_access_scope, get_effective_granted_upload_file_ids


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
        resolved_scope = scope or self.current_scope()
        if resolved_scope is None:
            return stmt

        scoped_stmt = stmt.where(UploadFile.tenant_id == resolved_scope.tenant_id)
        if not resolved_scope.requires_user_ownership:
            return scoped_stmt

        user_owned_filter = and_(
            UploadFile.created_by_role == CreatorUserRole.END_USER,
            UploadFile.created_by == resolved_scope.user_id,
        )
        granted_upload_file_ids = get_effective_granted_upload_file_ids(resolved_scope)
        if not granted_upload_file_ids:
            return scoped_stmt.where(user_owned_filter)

        return scoped_stmt.where(
            or_(
                user_owned_filter,
                UploadFile.id.in_(granted_upload_file_ids),
            )
        )

    @override
    def apply_tool_file_filters(
        self,
        stmt: Select[tuple[ToolFile]],
        *,
        scope: FileAccessScopeView | None = None,
    ) -> Select[tuple[ToolFile]]:
        """Constrain a tool-file query using trusted scope facts; preserve all existing predicates."""
        resolved_scope = scope or self.current_scope()
        if resolved_scope is None:
            return stmt.where(ToolFile.agent_run_id.is_(None))

        permitted_tool_ids = resolved_scope.granted_tool_file_ids
        scoped_stmt = stmt.where(
            ToolFile.tenant_id == resolved_scope.tenant_id,
            or_(ToolFile.agent_run_id.is_(None), ToolFile.id.in_(permitted_tool_ids)),
        )
        if not resolved_scope.requires_user_ownership:
            return scoped_stmt

        user_owned_filter = ToolFile.user_id == resolved_scope.user_id
        if not resolved_scope.granted_tool_file_ids:
            return scoped_stmt.where(user_owned_filter)

        return scoped_stmt.where(
            or_(
                user_owned_filter,
                ToolFile.id.in_(resolved_scope.granted_tool_file_ids),
            )
        )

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
        stmt = self.apply_tool_file_filters(
            select(ToolFile).where(ToolFile.id == file_id),
            scope=resolved_scope,
        )
        return session.scalar(stmt)
