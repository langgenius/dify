"""Workflow input grants, file ownership and extractor reads."""

import json
from collections.abc import Iterator
from typing import Any

from dify_runner_core.constants import (
    FILE_START_VARIABLE_TYPES,
)
from dify_runner_core.file_reference import resolve_local_file_record_id
from dify_runner_core.tool_files import MAX_TEXT_BYTES
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from configs import dify_config
from core.app.workflow.file_runtime import create_dify_workflow_file_runtime
from enums.creator import CreatorUserRole
from models.model import EndUser, UploadFile
from models.tools import ToolFile
from models.workflow import (
    Workflow,
)
from repositories.file.upload_file_repository import get_upload_files_in_session
from repositories.workflow.runtime_pins import (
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


def _walk_file_dicts(raw: object) -> Iterator[dict[str, Any]]:
    if isinstance(raw, dict):
        if raw.get("transfer_method") in {"local_file", "remote_url", "tool_file"}:
            yield raw
            return
        for val in raw.values():
            yield from _walk_file_dicts(val)
    elif isinstance(raw, list):
        for item in raw:
            yield from _walk_file_dicts(item)


def _collect_all_local_file_ids(raw_json: str) -> set[str]:
    try:
        parsed = json.loads(raw_json or "{}")
    except (TypeError, ValueError):
        return set()
    ids: set[str] = set()
    for item in _walk_file_dicts(parsed):
        if item.get("transfer_method") == "local_file":
            fid = item.get("upload_file_id") or item.get("related_id") or resolve_local_file_record_id(item)
            if isinstance(fid, str) and fid:
                ids.add(fid)
    return ids


def _collect_all_remote_urls(raw_json: str) -> set[str]:
    try:
        parsed = json.loads(raw_json or "{}")
    except (TypeError, ValueError):
        return set()
    urls: set[str] = set()
    for item in _walk_file_dicts(parsed):
        if item.get("transfer_method") == "remote_url":
            u = item.get("url") or item.get("remote_url")
            if isinstance(u, str) and u.startswith(("http://", "https://")):
                urls.add(u)
    return urls


def _run_uploads(
    policy: RuntimePolicy,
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
    if not policy.allow_uploads or len(ids) > 32:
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
                        (UploadFile.created_by_role == CreatorUserRole.ACCOUNT) & (UploadFile.created_by == linked_acc),
                    ]
                )
        stmt = stmt.where(or_(*owner_clauses))
    rows = session.scalars(stmt)
    file_runtime = create_dify_workflow_file_runtime() if sign_urls else None
    uploads = [
        Upload(
            f.id,
            f.key,
            f.size,
            f.name or "",
            f.mime_type or "",
            f.extension or "",
            signed_url=file_runtime.resolve_upload_file_url(upload_file_id=f.id) if file_runtime else "",
            transfer_method="local_file" if sign_urls else "",
        )
        for f in rows
    ]
    if len(uploads) != len(ids):
        raise MissingPublicationError("Upload unavailable")
    return uploads


def _text_uploads(
    policy: RuntimePolicy,
    session: Session,
    run: Run,
    ids: set[str],
    *,
    created_by_role: CreatorUserRole = CreatorUserRole.END_USER,
) -> list[Upload]:
    """Return bounded, tenant- and actor-owned text uploads or reject the entire set."""
    if not ids:
        return []
    if not policy.allow_uploads or not (policy.allow_tools or policy.allow_workflow_tools) or len(ids) > 32:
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


def run_file_grants(
    policy: RuntimePolicy,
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
    tool_ids: set[str] = set()
    for item in top_files:
        method = item.get("transfer_method") or "local_file"
        if method == "remote_url":
            if any(item.get(key) for key in ("upload_file_id", "tool_file_id", "related_id")):
                raise MissingPublicationError("Invalid remote file")
            continue
        if method == "tool_file" and not item.get("upload_file_id"):
            fid = item.get("tool_file_id") or item.get("related_id")
            ids = tool_ids
        elif method == "local_file" and not item.get("tool_file_id"):
            fid = item.get("upload_file_id") or item.get("related_id") or resolve_local_file_record_id(item)
            ids = top_local_file_ids
        else:
            raise MissingPublicationError("Invalid file reference")
        if not isinstance(fid, str) or not fid or (item.get("related_id") and item["related_id"] != fid):
            raise MissingPublicationError("Invalid file reference")
        ids.add(fid)
    if tool_ids:
        if not policy.allow_uploads or len(tool_ids) > 32:
            raise UnsupportedWorkflowError("Standalone uploads unavailable")
        owned = session.scalars(
            select(ToolFile.id).where(
                ToolFile.id.in_(tool_ids),
                ToolFile.tenant_id == run.revision.tenant_id,
                ToolFile.agent_run_id.is_(None),
                ToolFile.user_id == run.end_user_id,
            )
        )
        if set(owned) != tool_ids:
            raise MissingPublicationError("Tool file unavailable")
    if publication.tools and not policy.allow_tools:
        uploads = _text_uploads(
            policy,
            session,
            run,
            set(named_uploads(workflow.graph, inputs).values()) | top_local_file_ids,
            created_by_role=role,
        )
    else:
        input_file_ids = (
            _collect_input_file_ids(workflow.graph, inputs)
            | _collect_all_local_file_ids(inputs)
            | top_local_file_ids
            | extra_file_ids
        )
        uploads = (
            _run_uploads(
                policy,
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
