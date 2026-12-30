"""Persist and resolve file access grants within their owner scope."""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from enums.creator import CreatorUserRole
from graphon.enums import BuiltinNodeTypes
from models.dataset import AppDatasetJoin, SegmentAttachmentBinding
from models.enums import EndUserType
from models.model import App, EndUser, UploadFile
from models.tools import ToolFile
from models.workflow import Workflow
from services.entities.file_grant_entities import (
    FileContentRecord,
    FileGrantContext,
    FileKind,
    FileRef,
    ResolvedFile,
)

if TYPE_CHECKING:
    from services.app_runtime import Run, RuntimePolicy, Upload


def find_file_row(
    session: Session, *, file_id: str, kind: FileKind, tenant_id: str | None
) -> UploadFile | ToolFile | None:
    """Read the requested file kind in the caller's session and transaction.

    An absent or foreign file returns None. A None tenant is reserved for a
    signed file ID whose authorization has already been verified by the caller.
    """
    model: type[UploadFile] | type[ToolFile]
    match kind:
        case FileKind.UPLOAD:
            model = UploadFile
        case FileKind.TOOL:
            model = ToolFile
        case _:
            return None
    statement = select(model).where(model.id == file_id)
    if kind == FileKind.TOOL:
        statement = statement.where(ToolFile.agent_run_id.is_(None))
    if tenant_id is not None:
        statement = statement.where(model.tenant_id == tenant_id)
    return session.scalar(statement.limit(1))


class FileGrantRepository:
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def extractor_file(
        self, run: Run, path: tuple[str, ...], node_id: str, file_id: str, *, policy: RuntimePolicy
    ) -> Upload:
        """Recheck live standalone ownership and exact variable forwarding before opening storage."""
        from repositories.app_runtime.files import (
            _collect_all_local_file_ids,
            _collect_input_file_ids,
            _run_uploads,
            _text_uploads,
        )
        from repositories.app_runtime.scope import active_snapshot
        from repositories.workflow.runtime_pins import extractor_upload
        from services.app_runtime import MissingPublicationError

        with self._session_factory() as session:
            if not policy.allow_uploads:
                raise MissingPublicationError("Upload unavailable")
            record = active_snapshot(session, run)
            if path:
                if not (policy.allow_tools or policy.allow_workflow_tools):
                    raise MissingPublicationError("Upload unavailable")
                if extractor_upload(session, run.revision, record.graph, record.inputs, path, node_id) != file_id:
                    raise MissingPublicationError("Upload unavailable")
                return _text_uploads(policy, session, run, {file_id}, created_by_role=record.created_by_role)[0]
            # Direct root graph access (document-extractor, http-request, llm vision):
            nodes = {
                n.get("id"): n.get("data", {}) for n in json.loads(record.graph).get("nodes", []) if isinstance(n, dict)
            }
            node_data = nodes.get(node_id)
            if not isinstance(node_data, dict) or node_data.get("type") not in {
                BuiltinNodeTypes.DOCUMENT_EXTRACTOR,
                BuiltinNodeTypes.HTTP_REQUEST,
                BuiltinNodeTypes.LLM,
                BuiltinNodeTypes.QUESTION_CLASSIFIER,
                BuiltinNodeTypes.PARAMETER_EXTRACTOR,
            }:
                raise MissingPublicationError("Upload node unavailable")
            allowed_ids = _collect_input_file_ids(record.graph, record.inputs) | _collect_all_local_file_ids(
                record.inputs
            )
            if file_id not in allowed_ids:
                raise MissingPublicationError("Upload unavailable")
            return _run_uploads(policy, session, run, {file_id}, created_by_role=record.created_by_role)[0]

    def runtime_file(
        self,
        run: Run,
        file_id: str,
        transfer_method: str = "local_file",
        remote_url: str = "",
        *,
        policy: RuntimePolicy,
    ) -> Upload:
        """Authorize only files associated with the active run."""
        from repositories.app_runtime.files import (
            _collect_all_local_file_ids,
            _collect_all_remote_urls,
            _collect_input_file_ids,
            _run_uploads,
        )
        from repositories.app_runtime.scope import active_snapshot
        from repositories.workflow.draft_variable_repository import draft_variables_in_session
        from services.app_runtime import MissingPublicationError, Upload

        with self._session_factory() as session:
            if not policy.allow_uploads:
                raise MissingPublicationError("Upload unavailable")
            record = active_snapshot(session, run)
            if transfer_method == "remote_url":
                if not remote_url.startswith(("http://", "https://")):
                    raise MissingPublicationError("Remote file unavailable")
                allowed_urls = _collect_all_remote_urls(record.inputs)
                if remote_url not in allowed_urls and record.version == Workflow.VERSION_DRAFT:
                    for dv in draft_variables_in_session(
                        session,
                        tenant_id=run.revision.tenant_id,
                        app_id=record.app_id,
                        workflow_id=run.revision.revision_id,
                        user_id=run.end_user_id,
                    ):
                        allowed_urls |= _collect_all_remote_urls(json.dumps(dv.get_value(session=session).to_object()))
                if remote_url not in allowed_urls:
                    raise MissingPublicationError("Remote file unavailable")
                return Upload(file_id="", key="", size=-1, transfer_method="remote_url", remote_url=remote_url)

            if transfer_method == "tool_file":
                return self._tool_upload(session, run, file_id, record.created_by_role)

            if transfer_method != "local_file":
                raise MissingPublicationError("Upload unavailable")
            allowed_local = _collect_input_file_ids(record.graph, record.inputs) | _collect_all_local_file_ids(
                record.inputs
            )
            if file_id not in allowed_local and record.version == Workflow.VERSION_DRAFT:
                for dv in draft_variables_in_session(
                    session,
                    tenant_id=run.revision.tenant_id,
                    app_id=record.app_id,
                    workflow_id=run.revision.revision_id,
                    user_id=run.end_user_id,
                ):
                    allowed_local |= _collect_all_local_file_ids(json.dumps(dv.get_value(session=session).to_object()))
            if file_id in allowed_local:
                return _run_uploads(policy, session, run, {file_id}, created_by_role=record.created_by_role)[0]
            if not policy.allow_knowledge:
                raise MissingPublicationError("Upload unavailable")
            return self._segment_upload(session, run.revision.tenant_id, run.revision.app_id, file_id)

    @staticmethod
    def _tool_upload(session: Session, run: Run, file_id: str, role: CreatorUserRole) -> Upload:
        from services.app_runtime import MissingPublicationError, UnsupportedWorkflowError, Upload

        tf = find_file_row(session, file_id=file_id, kind=FileKind.TOOL, tenant_id=run.revision.tenant_id)
        if not isinstance(tf, ToolFile) or (role == CreatorUserRole.END_USER and tf.user_id != run.end_user_id):
            raise MissingPublicationError("Tool file unavailable")
        tf_size = int(tf.size) if tf.size is not None and 0 <= tf.size <= 32 << 20 else -1
        if tf.size is not None and tf.size > 32 << 20:
            raise UnsupportedWorkflowError("Tool file too large")
        return Upload(
            tf.id,
            tf.file_key,
            tf_size,
            tf.name or "",
            tf.mimetype or "",
            "",
            transfer_method="tool_file",
        )

    @staticmethod
    def _segment_upload(session: Session, tenant_id: str, app_id: str, file_id: str) -> Upload:
        from services.app_runtime import MissingPublicationError, Upload

        # Check authorized retriever segment image attachment in the run's tenant.
        bound_uf = session.scalar(
            select(UploadFile)
            .join(SegmentAttachmentBinding, SegmentAttachmentBinding.attachment_id == UploadFile.id)
            .join(AppDatasetJoin, AppDatasetJoin.dataset_id == SegmentAttachmentBinding.dataset_id)
            .where(
                AppDatasetJoin.app_id == app_id,
                UploadFile.id == file_id,
                UploadFile.tenant_id == tenant_id,
                SegmentAttachmentBinding.tenant_id == tenant_id,
                UploadFile.size.between(0, 32 << 20),
            )
        )
        if bound_uf is not None:
            return Upload(
                bound_uf.id,
                bound_uf.key,
                bound_uf.size,
                bound_uf.name or "",
                bound_uf.mime_type or "",
                bound_uf.extension or "",
                transfer_method="local_file",
            )
        raise MissingPublicationError("Upload unavailable")

    def get_or_create_subject(
        self,
        *,
        tenant_id: str,
        app_id: str,
        session_id: str,
        external_user_id: str,
        is_anonymous: bool,
    ) -> str | None:
        with self._session_factory() as session:
            end_user = session.scalar(
                self._subject_statement(
                    tenant_id=tenant_id,
                    app_id=app_id,
                    session_id=session_id,
                    require_app=True,
                ).limit(1)
            )
            if end_user is not None:
                return end_user.id

        with self._session_factory.begin() as session:
            app = session.scalar(select(App).where(App.id == app_id, App.tenant_id == tenant_id).with_for_update())
            if app is None:
                return None

            end_user = session.scalar(
                self._subject_statement(
                    tenant_id=tenant_id,
                    app_id=app_id,
                    session_id=session_id,
                    require_app=False,
                ).limit(1)
            )
            if end_user is None:
                end_user = EndUser(
                    tenant_id=tenant_id,
                    app_id=app_id,
                    type=EndUserType.APP_DEPLOY,
                    _is_anonymous=is_anonymous,
                    session_id=session_id,
                    external_user_id=external_user_id,
                )
                session.add(end_user)
                session.flush()
            return end_user.id

    def subject_exists(self, context: FileGrantContext) -> bool:
        with self._session_factory() as session:
            return (
                session.scalar(
                    select(EndUser.id)
                    .where(
                        EndUser.id == context.end_user_id,
                        EndUser.tenant_id == context.tenant_id,
                        EndUser.app_id == context.app_id,
                        EndUser.type == EndUserType.APP_DEPLOY,
                    )
                    .limit(1)
                )
                is not None
            )

    def get_end_user(self, context: FileGrantContext) -> EndUser | None:
        with self._session_factory(expire_on_commit=False) as session:
            return session.scalar(
                select(EndUser)
                .where(
                    EndUser.id == context.end_user_id,
                    EndUser.tenant_id == context.tenant_id,
                    EndUser.app_id == context.app_id,
                    EndUser.type == EndUserType.APP_DEPLOY,
                )
                .limit(1)
            )

    def resolve_owned_files(
        self,
        *,
        context: FileGrantContext,
        refs: Sequence[FileRef],
    ) -> list[ResolvedFile | None]:
        upload_ids = {ref.id for ref in refs if ref.kind == FileKind.UPLOAD}
        tool_ids = {ref.id for ref in refs if ref.kind == FileKind.TOOL}

        with self._session_factory() as session:
            uploads = self._load_uploads(session, context=context, file_ids=upload_ids)
            tool_files = self._load_tool_files(session, context=context, file_ids=tool_ids)

        return [uploads.get(ref.id) if ref.kind == FileKind.UPLOAD else tool_files.get(ref.id) for ref in refs]

    def get_content_record(self, *, file_id: str, kind: FileKind) -> FileContentRecord | None:
        """Return detached metadata once the caller has verified the signed file ID and kind."""
        return self._get_content_record(file_id=file_id, kind=kind, tenant_id=None)

    def get_workspace_content_record(self, *, tenant_id: str, file_id: str, kind: FileKind) -> FileContentRecord | None:
        """Read an admitted workspace file by ID and kind, irrespective of who uploaded it.

        The caller must authorize access to the workspace resource referencing
        the file. Missing, foreign, or different-kind files return None. The
        metadata is detached before the caller can read storage.
        """
        return self._get_content_record(file_id=file_id, kind=kind, tenant_id=tenant_id)

    def _get_content_record(self, *, file_id: str, kind: FileKind, tenant_id: str | None) -> FileContentRecord | None:
        """Read metadata for one kind and close its session, optionally applying the workspace scope."""
        with self._session_factory() as session:
            file = find_file_row(session, file_id=file_id, kind=kind, tenant_id=tenant_id)
            if file is None:
                return None
            if isinstance(file, UploadFile):
                return FileContentRecord(
                    name=file.name,
                    size=file.size,
                    mime_type=file.mime_type,
                    storage_key=file.key,
                )
            return FileContentRecord(
                name=file.name or "",
                size=file.size,
                mime_type=file.mimetype,
                storage_key=file.file_key,
            )

    @staticmethod
    def _subject_statement(*, tenant_id: str, app_id: str, session_id: str, require_app: bool):
        statement = select(EndUser)
        if require_app:
            statement = statement.join(App, App.id == EndUser.app_id)
        predicates = [
            EndUser.tenant_id == tenant_id,
            EndUser.app_id == app_id,
            EndUser.session_id == session_id,
            EndUser.type == EndUserType.APP_DEPLOY,
        ]
        if require_app:
            predicates.append(App.tenant_id == tenant_id)
        return statement.where(*predicates)

    @staticmethod
    def _load_uploads(
        session: Session,
        *,
        context: FileGrantContext,
        file_ids: set[str],
    ) -> dict[str, ResolvedFile]:
        if not file_ids:
            return {}
        rows = session.scalars(
            select(UploadFile).where(
                UploadFile.id.in_(file_ids),
                UploadFile.tenant_id == context.tenant_id,
                UploadFile.created_by_role == CreatorUserRole.END_USER,
                UploadFile.created_by == context.end_user_id,
            )
        ).all()
        return {
            row.id: ResolvedFile(
                id=row.id,
                kind=FileKind.UPLOAD,
                name=row.name,
                size=row.size,
                extension=row.extension,
                mime_type=row.mime_type,
            )
            for row in rows
        }

    @staticmethod
    def _load_tool_files(
        session: Session,
        *,
        context: FileGrantContext,
        file_ids: set[str],
    ) -> dict[str, ResolvedFile]:
        if not file_ids:
            return {}
        rows = session.scalars(
            select(ToolFile).where(
                ToolFile.id.in_(file_ids),
                ToolFile.tenant_id == context.tenant_id,
                ToolFile.user_id == context.end_user_id,
                ToolFile.agent_run_id.is_(None),
            )
        ).all()
        return {
            row.id: ResolvedFile(
                id=row.id,
                kind=FileKind.TOOL,
                name=row.name or "",
                size=row.size,
                extension=os.path.splitext(row.name or "")[1].lstrip(".").lower(),
                mime_type=row.mimetype,
            )
            for row in rows
        }


__all__ = ["FileGrantRepository", "find_file_row"]
