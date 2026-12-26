"""Message-owned references to shared upload files."""

from collections.abc import Sequence
from itertools import islice

from sqlalchemy import select
from sqlalchemy.orm import Session

from models import App, MessageFile
from models.model import Conversation, Message
from repositories.file.reference_queries import (
    candidate_batches,
    payload_reference_predicate,
)
from services.entities.upload_file import UploadFileReferenceCandidate
from services.file_reference_parser import referenced_candidate_ids

# Online deletion holds upload locks. Larger legacy histories are checked by
# the existing clear-orphaned-file-records maintenance command.
_ONLINE_HISTORY_LIMIT = 256


def _has_online_history_overflow(
    session: Session, *, tenant_id: str, model: type[Conversation] | type[Message]
) -> bool:
    """Probe only IDs in the tenant; a negative result is not a current-read guarantee."""
    query = select(model.id).join(App, App.id == model.app_id).where(App.tenant_id == tenant_id)
    return session.scalar(query.offset(_ONLINE_HISTORY_LIMIT).limit(1)) is not None


def get_upload_file_ids_deferred_by_large_history(
    session: Session,
    *,
    tenant_id: str,
    candidates: Sequence[UploadFileReferenceCandidate],
) -> set[str]:
    """Return all candidates if online chat history exceeds its limit, otherwise none.

    This non-locking probe runs before expensive owner scans. It only retains files;
    a negative result still requires all existing owner checks, including bounded
    locking chat reads, before metadata or blobs may be removed.
    """
    if candidates and any(
        _has_online_history_overflow(session, tenant_id=tenant_id, model=model) for model in (Conversation, Message)
    ):
        return {candidate.id for candidate in candidates}
    return set()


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
    referenced: set[str] = set()
    for batch in candidate_batches(candidates):
        referenced.update(
            file_id
            for file_id in session.scalars(
                select(MessageFile.upload_file_id)
                .where(MessageFile.upload_file_id.in_(tuple(candidate.id for candidate in batch)))
                .with_for_update(read=True, nowait=True)
            )
            if file_id is not None
        )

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
            if _has_online_history_overflow(session, tenant_id=tenant_id, model=model):
                return {candidate.id for candidate in candidates}
            bounded = query.limit(_ONLINE_HISTORY_LIMIT + 1).with_for_update(read=True, nowait=True)
            with session.execute(bounded.execution_options(yield_per=16)) as rows:
                payloads = (value for row in islice(rows, _ONLINE_HISTORY_LIMIT) for value in row)
                referenced.update(referenced_candidate_ids(payloads, remaining))
                if rows.fetchone() is not None:
                    return {candidate.id for candidate in candidates}
    return referenced
