"""Tenant-scope validator for file refs produced by Agent backend outputs.

Agent outputs can point at tenant-owned ``upload_files`` or ``tool_files``
records. Protected ToolFiles additionally require a scoped publication grant
from the admitted run. Cross-tenant and malformed identifiers are rejected. ``PerOutputTypeChecker`` accepts a
``FileTenantValidator`` Protocol so unit tests can stub the check without
hitting Postgres.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.exc import DataError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.sql import Select

from core.app.file_access import get_current_file_access_scope
from graphon.file import FileTransferMethod
from models import ToolFile
from models.model import UploadFile


def scoped_tool_file_output(*, file_id: str, tenant_id: str) -> Select[tuple[ToolFile]]:
    """Constrain a ToolFile request to legacy records or explicit verified output grants."""
    scope = get_current_file_access_scope()
    granted = scope.granted_tool_file_ids if scope is not None and scope.tenant_id == tenant_id else frozenset()
    return select(ToolFile).where(
        ToolFile.id == file_id,
        ToolFile.tenant_id == tenant_id,
        or_(ToolFile.agent_run_id.is_(None), ToolFile.id.in_(granted)),
    )


class DatabaseFileTenantValidator:
    """Production ``FileTenantValidator`` backed by file ownership tables and workflow grants.

    Returns ``False`` (rejects the file) on any pathological input: empty
    file_id/tenant_id, non-UUID file_id format, DB errors. The Agent backend
    may produce arbitrary strings inside file refs since the schema only
    asserts ``{type: string}``; treating malformed refs as invalid keeps the
    workflow node from crashing on garbage backend output.
    """

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        """Capture the composing runtime's session maker without opening a transaction."""
        self._sessions = sessions

    def legacy_output_grants(self, tenant_id: str, candidates: frozenset[str]) -> frozenset[str]:
        """Retain only this tenant's pre-granted legacy files. Never promote protected files on DB errors."""
        if not candidates:
            return frozenset()
        try:
            with self._sessions() as session:
                return frozenset(
                    session.scalars(
                        select(ToolFile.id).where(
                            ToolFile.tenant_id == tenant_id,
                            ToolFile.id.in_(candidates),
                            ToolFile.agent_run_id.is_(None),
                        )
                    )
                )
        except SQLAlchemyError:
            return frozenset()

    def is_accessible_file_mapping(
        self,
        *,
        file_id: str,
        tenant_id: str,
        transfer_method: FileTransferMethod,
    ) -> bool:
        if not file_id or not tenant_id:
            return False
        try:
            UUID(file_id)
        except (ValueError, TypeError):
            return False

        try:
            with self._sessions() as session:
                if transfer_method in {FileTransferMethod.LOCAL_FILE, FileTransferMethod.DATASOURCE_FILE}:
                    owner_tenant_id = session.scalar(select(UploadFile.tenant_id).where(UploadFile.id == file_id))
                elif transfer_method == FileTransferMethod.TOOL_FILE:
                    return session.scalar(scoped_tool_file_output(file_id=file_id, tenant_id=tenant_id)) is not None
                else:
                    return False
        except (DataError, SQLAlchemyError):
            return False
        return owner_tenant_id == tenant_id


AgentOutputFileTenantValidator = DatabaseFileTenantValidator
UploadFileTenantValidator = DatabaseFileTenantValidator
