"""Workflow-domain references to shared upload files."""

import json
import logging
from collections.abc import Collection, Generator, Iterable, Mapping, Sequence

from sqlalchemy import ColumnElement, or_, select, true
from sqlalchemy.orm import Session

from extensions.ext_storage import storage
from models import App, UploadFile
from models.workflow import (
    ConversationVariable,
    Workflow,
    WorkflowDraftVariable,
    WorkflowDraftVariableFile,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionOffload,
    WorkflowPause,
    WorkflowRun,
)
from repositories.file.reference_queries import (
    candidate_batches,
    check_reclamation_deadline,
    file_reclamation_deadline,
    payload_reference_predicate,
)
from repositories.file.upload_file_repository import lock_and_validate_owned_upload_files_in_session
from services.entities.upload_file import UploadFileReferenceCandidate
from services.file_reference_parser import (
    TextFileReferenceId,
    TextLinkedUploadFileId,
    referenced_candidate_ids,
    trusted_upload_file_ids,
)

logger = logging.getLogger(__name__)

# Bound each SQL page and each payload buffer, rather than the tenant's total
# state. A storage adapter may buffer internally before yielding its chunks.
_OPAQUE_PAYLOAD_PAGE_SIZE = 100
_OPAQUE_PAYLOAD_BYTE_LIMIT = 16 * 1024 * 1024


def _decode_payload(payload: object) -> object:
    if isinstance(payload, Mapping):
        return {key: _decode_payload(value) for key, value in payload.items()}
    if isinstance(payload, (list, tuple)):
        return [_decode_payload(value) for value in payload]
    if isinstance(payload, str):
        try:
            decoded = json.loads(payload)
        except (TypeError, ValueError):
            return payload
        if decoded == payload:
            return payload
        return _decode_payload(decoded)
    return payload


def lock_new_workflow_upload_file_references(
    session: Session,
    *,
    tenant_id: str,
    previous_payloads: Iterable[object] = (),
    current_payloads: Iterable[object] = (),
    previous_result_payloads: Iterable[object] = (),
    current_result_payloads: Iterable[object] = (),
    direct_upload_file_ids: Iterable[str] = (),
    optional_upload_file_ids: Sequence[str] = (),
) -> set[str]:
    """Fence new file references in one workflow-domain write transaction.

    Existing payload references are deliberately excluded so unrelated updates to
    historical workflow rows do not fail merely because one old reference no
    longer resolves. Use result payloads for execution outputs and execution data
    that may contain untyped references to tool artifacts. A new explicit upload
    reference must still be validated if the previous value was text-only.
    Direct upload IDs always require validation. Return locked UploadFile IDs;
    an unresolved required reference raises UploadFileReferenceNotFoundError.
    """

    previous_ids = trusted_upload_file_ids(
        [_decode_payload(payload) for payload in previous_payloads],
        execution_results=[_decode_payload(payload) for payload in previous_result_payloads],
    )
    current_ids = trusted_upload_file_ids(
        [_decode_payload(payload) for payload in current_payloads],
        execution_results=[_decode_payload(payload) for payload in current_result_payloads],
    )
    previous_checked = {file_id for file_id in previous_ids if not isinstance(file_id, TextLinkedUploadFileId)}
    previous_required = {file_id for file_id in previous_checked if not isinstance(file_id, TextFileReferenceId)}
    new_ids = [
        file_id
        for file_id in current_ids
        if file_id not in previous_required
        and (not isinstance(file_id, TextFileReferenceId) or file_id not in previous_checked)
        and (not isinstance(file_id, TextLinkedUploadFileId) or file_id not in previous_ids)
    ]
    new_ids.extend(file_id for file_id in direct_upload_file_ids if file_id)
    if not new_ids and not optional_upload_file_ids:
        return set()
    return set(
        lock_and_validate_owned_upload_files_in_session(
            session, tenant_id=tenant_id, upload_file_ids=new_ids, optional_ids=optional_upload_file_ids
        )
    )


def _load_opaque_payload(
    key: str,
    *,
    byte_budget: int,
    deadline: float | None,
) -> tuple[object | None, int, bool]:
    """Accumulate one streamed payload within the repository byte budget.

    Check the optional monotonic deadline before opening storage and between
    reads. Close the stream on timeout. An in-flight read cannot be interrupted.
    The final boolean reports whether the complete object fit in the budget. A
    missing object keeps its historical meaning: it contributes no reference.
    Other storage errors propagate so reclamation fails closed. Whether the
    object is also streamed at the transport layer is the storage adapter's
    responsibility; some adapters may buffer before yielding their first chunk.
    """

    chunks: list[bytes] = []
    bytes_read = 0
    exhausted = False
    within_budget = True
    payload_stream = None
    try:
        check_reclamation_deadline(deadline)
        payload_stream = storage.load_stream(key)
        while not exhausted and within_budget:
            check_reclamation_deadline(deadline)
            try:
                chunk = next(payload_stream)
            except StopIteration:
                exhausted = True
            else:
                bytes_read += len(chunk)
                within_budget = bytes_read <= byte_budget
                if within_budget:
                    chunks.append(chunk)
    except FileNotFoundError:
        return None, bytes_read, True
    finally:
        if payload_stream is not None:
            payload_stream.close()

    check_reclamation_deadline(deadline)
    if not within_budget:
        return None, bytes_read, False
    return _decode_payload(b"".join(chunks).decode()), bytes_read, True


def _opaque_payload_keys(
    session: Session,
    *,
    tenant_id: str,
    node_scope: ColumnElement[bool],
) -> Generator[str]:
    """Yield tenant-owned opaque keys in bounded pages under owner-row locks.

    Preconditions: the caller holds candidate file locks in this transaction.
    Postconditions: exhausting the iterator visits in-scope node payloads,
    bound drafts and open pauses. Keyset pagination bounds each result buffer;
    owner locks remain held until the caller commits or rolls back. Storage
    keys may repeat across owners. Query errors propagate without authorizing
    deletion. New references are fenced by the candidate file locks.
    """

    execution_query = (
        select(WorkflowNodeExecutionOffload.id, UploadFile.key)
        .select_from(UploadFile)
        .join(WorkflowNodeExecutionOffload, WorkflowNodeExecutionOffload.file_id == UploadFile.id)
        .join(
            WorkflowNodeExecutionModel,
            WorkflowNodeExecutionModel.id == WorkflowNodeExecutionOffload.node_execution_id,
        )
        .where(
            UploadFile.tenant_id == tenant_id,
            WorkflowNodeExecutionOffload.tenant_id == tenant_id,
            WorkflowNodeExecutionModel.tenant_id == tenant_id,
            node_scope,
        )
        .with_for_update(read=True, nowait=True)
    )
    draft_query = (
        select(WorkflowDraftVariable.id, UploadFile.key)
        .select_from(UploadFile)
        .join(WorkflowDraftVariableFile, WorkflowDraftVariableFile.upload_file_id == UploadFile.id)
        .join(WorkflowDraftVariable, WorkflowDraftVariable.file_id == WorkflowDraftVariableFile.id)
        .join(App, App.id == WorkflowDraftVariable.app_id)
        .where(
            UploadFile.tenant_id == tenant_id,
            WorkflowDraftVariableFile.tenant_id == tenant_id,
            App.tenant_id == tenant_id,
        )
        .with_for_update(read=True, nowait=True)
    )
    pause_query = (
        select(WorkflowPause.id, WorkflowPause.state_object_key)
        .join(WorkflowRun, WorkflowRun.id == WorkflowPause.workflow_run_id)
        .where(WorkflowRun.tenant_id == tenant_id, WorkflowPause.resumed_at.is_(None))
        .with_for_update(read=True, nowait=True)
    )
    queries = (
        (execution_query, WorkflowNodeExecutionOffload.id),
        (draft_query, WorkflowDraftVariable.id),
        (pause_query, WorkflowPause.id),
    )
    for query, owner_id in queries:
        last_id: str | None = None
        has_more = True
        while has_more:
            page_query = query.order_by(owner_id).limit(_OPAQUE_PAYLOAD_PAGE_SIZE)
            if last_id is not None:
                page_query = page_query.where(owner_id > last_id)
            rows = session.execute(page_query).all()
            for row_id, key in rows:
                yield key
                last_id = row_id
            has_more = len(rows) == _OPAQUE_PAYLOAD_PAGE_SIZE


def _candidate_ids_maybe_referenced_by_opaque_payloads(
    keys: Generator[str],
    *,
    tenant_id: str,
    candidates: Sequence[UploadFileReferenceCandidate],
    deadline: float | None,
) -> set[str]:
    """Resolve opaque references with bounded SQL pages and payload buffers.

    Preconditions: candidate file locks are held in the supplied transaction.
    A shared deadline, when supplied, applies to every page and object.
    Expiry closes the key iterator and propagates TimeoutError. One
    oversized payload conservatively retains unresolved candidates; storage or
    query errors propagate. Each decoded payload is released before loading
    the next, so the byte budget limits a buffer, not total scanning progress.
    Storage adapters may still buffer their transport internally.
    """

    referenced: set[str] = set()
    remaining = tuple(candidates)

    # Keep the candidate and owner-row locks while reading immutable payloads;
    # releasing either side before parsing would reopen the attach/delete race.
    scan_complete = True
    exhausted = False
    try:
        while scan_complete and remaining and not exhausted:
            check_reclamation_deadline(deadline)
            key = next(keys, None)
            exhausted = key is None
            if key is not None:
                payload, _, scan_complete = _load_opaque_payload(
                    key, byte_budget=_OPAQUE_PAYLOAD_BYTE_LIMIT, deadline=deadline
                )
                if payload is not None:
                    referenced.update(referenced_candidate_ids((payload,), remaining))
                    remaining = tuple(candidate for candidate in remaining if candidate.id not in referenced)
                del payload
    finally:
        keys.close()

    check_reclamation_deadline(deadline)
    if not scan_complete:
        logger.warning(
            "Opaque workflow payload scan exceeded the repository byte-buffer limit; "
            "retaining unresolved upload-file candidates, "
            "tenant_id=%s, byte_limit=%s",
            tenant_id,
            _OPAQUE_PAYLOAD_BYTE_LIMIT,
        )
        referenced.update(candidate.id for candidate in remaining)
    return referenced


def get_referenced_upload_file_ids(
    session: Session,
    *,
    tenant_id: str,
    candidates: Sequence[UploadFileReferenceCandidate],
    run_ids: Collection[str] | None = None,
) -> set[str]:
    """Check locked candidates against tenant-owned workflow data in the caller's transaction.

    By default all execution history counts. Log deletion supplies the runs that
    still need their files. Standalone debug nodes, definitions, variables and
    direct storage associations remain protected in either case. Read failures
    and expiration of the session's optional reclamation deadline propagate so
    the caller retains the candidates.
    """

    if not candidates:
        return set()

    run_scope = true() if run_ids is None else WorkflowRun.id.in_(run_ids)
    node_run_id = WorkflowNodeExecutionModel.workflow_run_id
    node_scope = true() if run_ids is None else or_(node_run_id.is_(None), node_run_id.in_(run_ids))
    referenced = _candidate_ids_maybe_referenced_by_opaque_payloads(
        _opaque_payload_keys(session, tenant_id=tenant_id, node_scope=node_scope),
        tenant_id=tenant_id,
        candidates=candidates,
        deadline=file_reclamation_deadline(session),
    )
    if all(candidate.id in referenced for candidate in candidates):
        return referenced

    for batch in candidate_batches(candidates):
        batch_ids = tuple(candidate.id for candidate in batch)
        referenced.update(
            session.scalars(
                select(WorkflowNodeExecutionOffload.file_id)
                .where(
                    WorkflowNodeExecutionOffload.tenant_id == tenant_id,
                    WorkflowNodeExecutionOffload.file_id.in_(batch_ids),
                )
                .with_for_update(read=True, nowait=True)
            )
        )
        referenced.update(
            session.scalars(
                select(WorkflowDraftVariableFile.upload_file_id)
                .where(
                    WorkflowDraftVariableFile.tenant_id == tenant_id,
                    WorkflowDraftVariableFile.upload_file_id.in_(batch_ids),
                )
                .with_for_update(read=True, nowait=True)
            )
        )
        remaining = tuple(candidate for candidate in batch if candidate.id not in referenced)
        if not remaining:
            continue

        run_columns = (WorkflowRun.graph, WorkflowRun.inputs, WorkflowRun.outputs)
        run_rows = session.execute(
            select(*run_columns)
            .where(
                WorkflowRun.tenant_id == tenant_id,
                run_scope,
                payload_reference_predicate(run_columns, remaining),
            )
            .with_for_update(read=True, nowait=True)
        ).all()
        referenced.update(referenced_candidate_ids((payload for row in run_rows for payload in row), remaining))
        remaining = tuple(candidate for candidate in remaining if candidate.id not in referenced)
        if not remaining:
            continue

        execution_columns = (
            WorkflowNodeExecutionModel.inputs,
            WorkflowNodeExecutionModel.process_data,
            WorkflowNodeExecutionModel.outputs,
            WorkflowNodeExecutionModel.execution_metadata,
        )
        execution_rows = session.execute(
            select(*execution_columns)
            .where(
                WorkflowNodeExecutionModel.tenant_id == tenant_id,
                node_scope,
                payload_reference_predicate(execution_columns, remaining),
            )
            .with_for_update(read=True, nowait=True)
        ).all()
        referenced.update(referenced_candidate_ids((payload for row in execution_rows for payload in row), remaining))
        remaining = tuple(candidate for candidate in remaining if candidate.id not in referenced)
        if not remaining:
            continue

        draft_rows = session.scalars(
            select(WorkflowDraftVariable.value)
            .join(App, App.id == WorkflowDraftVariable.app_id)
            .where(
                App.tenant_id == tenant_id,
                payload_reference_predicate((WorkflowDraftVariable.value,), remaining),
            )
            .with_for_update(read=True, nowait=True)
        )
        referenced.update(referenced_candidate_ids(draft_rows, remaining))
        remaining = tuple(candidate for candidate in remaining if candidate.id not in referenced)
        if not remaining:
            continue

        conversation_rows = session.scalars(
            select(ConversationVariable.data)
            .join(App, App.id == ConversationVariable.app_id)
            .where(
                App.tenant_id == tenant_id,
                payload_reference_predicate((ConversationVariable.data,), remaining),
            )
            .with_for_update(read=True, nowait=True)
        )
        referenced.update(referenced_candidate_ids(conversation_rows, remaining))
        remaining = tuple(candidate for candidate in remaining if candidate.id not in referenced)
        if not remaining:
            continue

        workflow_columns = (Workflow.graph, Workflow._conversation_variables)
        workflow_rows = session.execute(
            select(*workflow_columns)
            .where(
                Workflow.tenant_id == tenant_id,
                payload_reference_predicate(workflow_columns, remaining),
            )
            .with_for_update(read=True, nowait=True)
        ).all()
        referenced.update(referenced_candidate_ids((payload for row in workflow_rows for payload in row), remaining))
    return referenced
