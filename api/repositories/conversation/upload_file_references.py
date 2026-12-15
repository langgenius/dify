"""Message-owned references to shared upload files."""

from collections.abc import Iterable, Iterator, Sequence
from itertools import batched, islice
from time import monotonic

from sqlalchemy import String, or_, select
from sqlalchemy.orm import Session

from models import App, MessageFile
from models.model import Conversation, Message
from repositories.file.reference_queries import (
    candidate_batches,
    check_reclamation_deadline,
    file_reclamation_deadline,
    payload_reference_predicate,
)
from services.entities.upload_file import UploadFileReferenceCandidate
from services.file_reference_parser import (
    CANONICAL_FILE_REFERENCE_PREFIX,
    referenced_candidate_ids,
    referenced_input_file_ids,
)
from services.log_deletion.diagnostics import measure_input_scan

# Online deletion holds upload locks. Larger legacy histories are checked by
# the existing clear-orphaned-file-records maintenance command.
_ONLINE_HISTORY_LIMIT = 256
_INPUT_APP_BATCH_SIZE = 500
_INPUT_SCAN_SECONDS = 30


def _attached_file_ids(session: Session, candidates: Sequence[UploadFileReferenceCandidate]) -> set[str]:
    """Return surviving attachment IDs for locked tenant files. Propagate current-read errors."""
    return {
        file_id
        for batch in candidate_batches(candidates)
        for file_id in session.scalars(
            select(MessageFile.upload_file_id)
            .where(MessageFile.upload_file_id.in_(tuple(candidate.id for candidate in batch)))
            .with_for_update(read=True, nowait=True)
        )
        if file_id is not None
    }


def _bounded_inputs(pages: Iterable[Sequence[object]], deadline: float) -> Iterator[object]:
    """Yield fetched pages until the shared deadline. Never treat a partial scan as proof of no references."""
    for page in pages:
        check_reclamation_deadline(deadline)
        yield from page
        check_reclamation_deadline(deadline)


def get_log_deletion_file_reference_ids(
    session: Session, *, tenant_id: str, candidates: Sequence[UploadFileReferenceCandidate]
) -> set[str]:
    """Check surviving uses in a fresh transaction after locking the committed batch's file candidates.

    Check attachments and both initial and per-turn file inputs across all apps in this tenant.
    Links in chat or annotation text do not establish ownership. Raise on a failed read or exhaustion
    of either the input or reclamation budget so the caller retains the files.
    """
    referenced = _attached_file_ids(session, candidates)
    remaining = tuple(candidate for candidate in candidates if candidate.id not in referenced)
    if not remaining:
        return referenced

    # A server cursor can keep fetching pages without hitting a per-statement
    # timeout. Share one deadline across the two tables and all app groups.
    deadline = monotonic() + _INPUT_SCAN_SECONDS
    if (group_deadline := file_reclamation_deadline(session)) is not None:
        deadline = min(deadline, group_deadline)
    check_reclamation_deadline(deadline)
    # Explicit app IDs let both tables use their app_id index prefix before filtering JSON.
    app_ids = session.scalars(select(App.id).where(App.tenant_id == tenant_id)).all()
    check_reclamation_deadline(deadline)
    for model in (Conversation, Message):
        # Read the input snapshots after taking the file locks. FOR SHARE here would
        # lock every unrelated turn with a file input for the remainder of cleanup.
        inputs = model._inputs.cast(String)
        has_file_input = or_(
            inputs.contains('"transfer_method"', autoescape=True),
            inputs.contains('file_id"', autoescape=True),
            inputs.contains(CANONICAL_FILE_REFERENCE_PREFIX),
        )
        for batch in batched(app_ids, _INPUT_APP_BATCH_SIZE, strict=False):
            check_reclamation_deadline(deadline)
            input_query = select(model._inputs).where(model.app_id.in_(batch), has_file_input)
            with (
                measure_input_scan(model.__tablename__),
                session.execute(input_query.execution_options(yield_per=64)) as rows,
            ):
                pages = rows.scalars().partitions(64)
                referenced.update(referenced_input_file_ids(_bounded_inputs(pages, deadline), remaining))
            # Empty results and early matches can both bypass the end of the page iterator.
            check_reclamation_deadline(deadline)
            remaining = tuple(candidate for candidate in remaining if candidate.id not in referenced)
            if not remaining:
                return referenced

    return referenced


def get_referenced_upload_file_ids(
    session: Session,
    *,
    tenant_id: str,
    candidates: Sequence[UploadFileReferenceCandidate],
    scan_full_history: bool = False,
) -> set[str]:
    """Keep directly linked files and candidates whose text ownership cannot be ruled out.

    Online callers bound each legacy history read. Maintenance may request a full
    check, using the same parser and current reads before it deletes metadata.
    """
    referenced = _attached_file_ids(session, candidates)

    for model, columns in (
        (Conversation, (Conversation._inputs, Conversation.introduction, Conversation.system_instruction)),
        (Message, (Message._inputs, Message.message, Message.answer)),
    ):
        remaining = tuple(candidate for candidate in candidates if candidate.id not in referenced)
        if not remaining:
            return referenced

        query = select(*columns).join(App, App.id == model.app_id).where(App.tenant_id == tenant_id)
        if scan_full_history:
            for batch in candidate_batches(remaining):
                matches = query.where(payload_reference_predicate(columns, batch)).with_for_update(
                    read=True, nowait=True
                )
                referenced.update(
                    referenced_candidate_ids((value for row in session.execute(matches) for value in row), batch)
                )
        else:
            # A cheap ID-only probe avoids fetching bodies for a large tenant.
            # Under InnoDB REPEATABLE READ it can see an old snapshot, so the
            # locking body read must enforce the same limit independently.
            overflow = session.scalar(query.with_only_columns(model.id).offset(_ONLINE_HISTORY_LIMIT).limit(1))
            if overflow is not None:
                return {candidate.id for candidate in candidates}
            bounded = query.limit(_ONLINE_HISTORY_LIMIT + 1).with_for_update(read=True, nowait=True)
            with session.execute(bounded.execution_options(yield_per=16)) as rows:
                payloads = (value for row in islice(rows, _ONLINE_HISTORY_LIMIT) for value in row)
                referenced.update(referenced_candidate_ids(payloads, remaining))
                if rows.fetchone() is not None:
                    return {candidate.id for candidate in candidates}

    return referenced
