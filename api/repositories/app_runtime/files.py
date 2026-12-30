"""Workflow input grants, file ownership and extractor reads."""

import base64
import hashlib
import hmac
import json
import os
import time
import urllib.parse
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from dify_runner_core.constants import (
    FILE_START_VARIABLE_TYPES,
)
from dify_runner_core.file_reference import resolve_local_file_record_id
from dify_runner_core.tool_files import MAX_TEXT_BYTES
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from enums.creator import CreatorUserRole
from graphon.enums import BuiltinNodeTypes, WorkflowExecutionStatus
from models.dataset import SegmentAttachmentBinding
from models.model import EndUser, UploadFile
from models.tools import ToolFile
from models.workflow import (
    Workflow,
    WorkflowDraftVariable,
    WorkflowRun,
)
from repositories.file.upload_file_repository import get_upload_files_in_session
from repositories.workflow.runtime_pins import (
    extractor_upload,
    named_uploads,
)
from services.app_runtime import (
    MissingPublicationError,
    Publication,
    Run,
    RuntimePolicy,
    UnsupportedWorkflowError,
    Upload,
)

from .scope import (
    _require_run_actor,
    run_owner,
)


@dataclass
class SQLRunFileStore:
    _sessions: sessionmaker[Session]
    _policy: RuntimePolicy

    @staticmethod
    def _collect_input_file_ids(graph: str, inputs: str) -> set[str]:
        """Collect local upload_file_ids from declared Start file/file-list inputs and sys.files."""
        parsed = json.loads(inputs or "{}")
        if not isinstance(parsed, dict):
            return set()
        file_ids: set[str] = set()
        start_file_vars: set[str] = set()
        for node in json.loads(graph).get("nodes", []):
            if isinstance(node, dict) and node.get("data", {}).get("type") == "start":
                for var in node["data"].get("variables", []):
                    if isinstance(var, dict) and var.get("type") in FILE_START_VARIABLE_TYPES:
                        name = var.get("variable")
                        if isinstance(name, str):
                            start_file_vars.add(name)

        def _extract_id(item: object) -> None:
            if not isinstance(item, dict):
                return
            if item.get("transfer_method") == "local_file":
                fid = item.get("upload_file_id") or resolve_local_file_record_id(item)
                if isinstance(fid, str) and fid:
                    file_ids.add(fid)

        for key in (*start_file_vars, "sys.files"):
            val = parsed.get(key)
            if isinstance(val, dict):
                _extract_id(val)
            elif isinstance(val, list):
                for entry in val:
                    _extract_id(entry)
        return file_ids

    @staticmethod
    def sign_upload_file_url(upload_file_id: str) -> str:
        timestamp = str(int(time.time()))
        nonce = os.urandom(16).hex()
        payload = f"file-preview|{upload_file_id}|{timestamp}|{nonce}"
        secret = (dify_config.SECRET_KEY or "").encode()
        sign = base64.urlsafe_b64encode(hmac.new(secret, payload.encode(), hashlib.sha256).digest()).decode()
        query = urllib.parse.urlencode({"timestamp": timestamp, "nonce": nonce, "sign": sign})
        base = (dify_config.FILES_URL or "").rstrip("/")
        return f"{base}/files/{upload_file_id}/file-preview?{query}"

    @classmethod
    def _walk_file_dicts(cls, raw: object) -> Iterator[dict[str, Any]]:
        if isinstance(raw, dict):
            if raw.get("transfer_method") in {"local_file", "remote_url", "tool_file"}:
                yield raw
                return
            for val in raw.values():
                yield from cls._walk_file_dicts(val)
        elif isinstance(raw, list):
            for item in raw:
                yield from cls._walk_file_dicts(item)

    @classmethod
    def _collect_all_local_file_ids(cls, raw_json: str) -> set[str]:
        try:
            parsed = json.loads(raw_json or "{}")
        except (TypeError, ValueError):
            return set()
        ids: set[str] = set()
        for item in cls._walk_file_dicts(parsed):
            if item.get("transfer_method") == "local_file":
                fid = item.get("upload_file_id") or item.get("related_id") or resolve_local_file_record_id(item)
                if isinstance(fid, str) and fid:
                    ids.add(fid)
        return ids

    @classmethod
    def _collect_all_remote_urls(cls, raw_json: str) -> set[str]:
        try:
            parsed = json.loads(raw_json or "{}")
        except (TypeError, ValueError):
            return set()
        urls: set[str] = set()
        for item in cls._walk_file_dicts(parsed):
            if item.get("transfer_method") == "remote_url":
                u = item.get("url") or item.get("remote_url")
                if isinstance(u, str) and u.startswith(("http://", "https://")):
                    urls.add(u)
        return urls

    def _run_uploads(
        self,
        session: Session,
        run: Run,
        ids: set[str],
        *,
        created_by_role: CreatorUserRole = CreatorUserRole.END_USER,
        sign_urls: bool = False,
    ) -> list[Upload]:
        """Return bounded, tenant- and actor-owned uploads of any allowed format."""
        if not ids:
            return []
        if not self._policy.allow_uploads or len(ids) > 32:
            raise UnsupportedWorkflowError("Standalone uploads unavailable")
        stmt = select(UploadFile).where(
            UploadFile.tenant_id == run.revision.tenant_id,
            UploadFile.id.in_(ids),
            UploadFile.size.between(0, 32 << 20),
        )
        if created_by_role == CreatorUserRole.END_USER:
            owner_clauses = [
                (UploadFile.created_by_role == CreatorUserRole.END_USER) & (UploadFile.created_by == run.end_user_id)
            ]
            if dify_config.WEBAPP_ACCOUNT_PASSPORT_ENABLED:
                linked_acc = session.scalar(
                    select(EndUser.account_id).where(
                        EndUser.id == run.end_user_id,
                        EndUser.tenant_id == run.revision.tenant_id,
                    )
                )
                if linked_acc is not None:
                    sibling_eu_ids = select(EndUser.id).where(
                        EndUser.tenant_id == run.revision.tenant_id,
                        EndUser.account_id == linked_acc,
                    )
                    owner_clauses.extend(
                        [
                            (UploadFile.created_by_role == CreatorUserRole.END_USER)
                            & UploadFile.created_by.in_(sibling_eu_ids),
                            (UploadFile.created_by_role == CreatorUserRole.ACCOUNT)
                            & (UploadFile.created_by == linked_acc),
                        ]
                    )
            stmt = stmt.where(or_(*owner_clauses))
        rows = session.scalars(stmt)
        uploads = [
            Upload(
                f.id,
                f.key,
                f.size,
                f.name or "",
                f.mime_type or "",
                f.extension or "",
                signed_url=self.sign_upload_file_url(f.id) if sign_urls else "",
                transfer_method="local_file" if sign_urls else "",
            )
            for f in rows
        ]
        if len(uploads) != len(ids):
            raise MissingPublicationError("Upload unavailable")
        return uploads

    def _text_uploads(
        self,
        session: Session,
        run: Run,
        ids: set[str],
        *,
        created_by_role: CreatorUserRole = CreatorUserRole.END_USER,
    ) -> list[Upload]:
        """Return bounded, tenant- and actor-owned text uploads or reject the entire set."""
        if not ids:
            return []
        if (
            not self._policy.allow_uploads
            or not (self._policy.allow_tools or self._policy.allow_workflow_tools)
            or len(ids) > 32
        ):
            raise UnsupportedWorkflowError("Standalone uploads unavailable")
        rows = get_upload_files_in_session(session, tenant_id=run.revision.tenant_id, upload_file_ids=sorted(ids))
        uploads = [
            Upload(f.id, f.key, f.size)
            for f in rows.values()
            if f.created_by_role == created_by_role
            and f.created_by == run.end_user_id
            and f.mime_type == "text/plain"
            and f.extension == "txt"
            and 0 <= f.size <= MAX_TEXT_BYTES
        ]
        if len(uploads) != len(ids):
            raise MissingPublicationError("Upload unavailable")
        return uploads

    def extractor_file(self, run: Run, path: tuple[str, ...], node_id: str, file_id: str) -> Upload:
        """Recheck live standalone ownership and exact variable forwarding before opening storage."""
        with self._sessions() as session:
            record = session.scalar(
                select(WorkflowRun).where(
                    *run_owner(run),
                    WorkflowRun.status == WorkflowExecutionStatus.RUNNING,
                    WorkflowRun.stop_requested_at.is_(None),
                )
            )
            if not record or not record.graph or not record.inputs or not self._policy.allow_uploads:
                raise MissingPublicationError("Upload unavailable")
            _require_run_actor(
                session,
                run.revision,
                run.end_user_id,
                internal_source=run.internal_source,
                created_by_role=record.created_by_role,
                version=record.version,
                triggered_from=record.triggered_from,
            )
            if path:
                if not (self._policy.allow_tools or self._policy.allow_workflow_tools):
                    raise MissingPublicationError("Upload unavailable")
                if extractor_upload(session, run.revision, record.graph, record.inputs, path, node_id) != file_id:
                    raise MissingPublicationError("Upload unavailable")
                return self._text_uploads(session, run, {file_id}, created_by_role=record.created_by_role)[0]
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
            allowed_ids = self._collect_input_file_ids(record.graph, record.inputs) | self._collect_all_local_file_ids(
                record.inputs
            )
            if file_id not in allowed_ids:
                raise MissingPublicationError("Upload unavailable")
            return self._run_uploads(session, run, {file_id}, created_by_role=record.created_by_role)[0]

    def runtime_file(
        self,
        run: Run,
        file_id: str,
        transfer_method: str = "local_file",
        remote_url: str = "",
    ) -> Upload:
        """Authorize a local_file, tool_file, or admitted remote_url for an active run's file runtime."""
        with self._sessions() as session:
            record = session.scalar(
                select(WorkflowRun).where(
                    *run_owner(run),
                    WorkflowRun.status == WorkflowExecutionStatus.RUNNING,
                    WorkflowRun.stop_requested_at.is_(None),
                )
            )
            if not record or not record.graph or not record.inputs or not self._policy.allow_uploads:
                raise MissingPublicationError("Upload unavailable")
            _require_run_actor(
                session,
                run.revision,
                run.end_user_id,
                internal_source=run.internal_source,
                created_by_role=record.created_by_role,
                version=record.version,
                triggered_from=record.triggered_from,
            )
            if transfer_method == "remote_url":
                if not remote_url.startswith(("http://", "https://")):
                    raise MissingPublicationError("Remote file unavailable")
                allowed_urls = self._collect_all_remote_urls(record.inputs)
                if remote_url not in allowed_urls and record.version == Workflow.VERSION_DRAFT:
                    for dv in session.scalars(
                        select(WorkflowDraftVariable).where(
                            WorkflowDraftVariable.app_id == record.app_id,
                            WorkflowDraftVariable.user_id == run.end_user_id,
                        )
                    ).all():
                        allowed_urls |= self._collect_all_remote_urls(
                            json.dumps(dv.get_value(session=session).to_object())
                        )
                if remote_url not in allowed_urls:
                    raise MissingPublicationError("Remote file unavailable")
                return Upload(file_id="", key="", size=-1, transfer_method="remote_url", remote_url=remote_url)

            if transfer_method == "tool_file":
                tf_stmt = select(ToolFile).where(
                    ToolFile.id == file_id,
                    ToolFile.tenant_id == record.tenant_id,
                    ToolFile.agent_run_id.is_(None),
                )
                if record.created_by_role == CreatorUserRole.END_USER:
                    tf_stmt = tf_stmt.where(ToolFile.user_id == run.end_user_id)
                tf = session.scalar(tf_stmt)
                if tf is None:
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

            if transfer_method != "local_file":
                raise MissingPublicationError("Upload unavailable")
            allowed_local = self._collect_input_file_ids(
                record.graph, record.inputs
            ) | self._collect_all_local_file_ids(record.inputs)
            if file_id not in allowed_local and record.version == Workflow.VERSION_DRAFT:
                for dv in session.scalars(
                    select(WorkflowDraftVariable).where(
                        WorkflowDraftVariable.app_id == record.app_id,
                        WorkflowDraftVariable.user_id == run.end_user_id,
                    )
                ).all():
                    allowed_local |= self._collect_all_local_file_ids(
                        json.dumps(dv.get_value(session=session).to_object())
                    )
            if file_id in allowed_local:
                return self._run_uploads(session, run, {file_id}, created_by_role=record.created_by_role)[0]
            # Check authorized retriever segment image attachment in the run's tenant.
            bound_uf = session.scalar(
                select(UploadFile)
                .join(SegmentAttachmentBinding, SegmentAttachmentBinding.attachment_id == UploadFile.id)
                .where(
                    UploadFile.id == file_id,
                    UploadFile.tenant_id == record.tenant_id,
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

    def grants(
        self,
        session: Session,
        run: Run,
        workflow: Workflow,
        inputs: str,
        role: CreatorUserRole,
        publication: Publication,
        top_files: list[dict[str, Any]],
        extra_file_ids: set[str],
    ) -> list[Upload]:
        """Bind declared and submitted uploads to the admitted actor in the start transaction."""
        top_local_file_ids: set[str] = set()
        for item in top_files:
            if item.get("transfer_method") == "local_file":
                fid = item.get("upload_file_id") or item.get("related_id") or resolve_local_file_record_id(item)
                if isinstance(fid, str) and fid:
                    top_local_file_ids.add(fid)
        if publication.tools and not self._policy.allow_tools:
            uploads = self._text_uploads(
                session, run, set(named_uploads(workflow.graph, inputs).values()), created_by_role=role
            )
        else:
            input_file_ids = (
                self._collect_input_file_ids(workflow.graph, inputs)
                | self._collect_all_local_file_ids(inputs)
                | top_local_file_ids
                | extra_file_ids
            )
            uploads = (
                self._run_uploads(
                    session,
                    run,
                    input_file_ids,
                    created_by_role=role,
                    sign_urls=True,
                )
                if input_file_ids
                else []
            )

        return uploads
