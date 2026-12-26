"""Coordinate file locking with owner-domain reference checks."""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from time import monotonic
from typing import Protocol

from psycopg2.errors import LockNotAvailable
from pymysql.err import OperationalError as PyMySQLOperationalError
from sqlalchemy import event, exists, or_, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, SessionTransaction, sessionmaker

from graphon.file import FileTransferMethod
from models.model import App, Message, MessageFile
from models.skill import SkillDraftFile, SkillVersion
from models.tools import ToolFile
from repositories.file.reference_queries import (
    FileReclamationContext,
    candidate_batches,
    payload_reference_predicate,
)
from repositories.file.upload_file_repository import UploadFileRepository
from services.entities.upload_file import UploadFileReferenceCandidate
from services.file_reference_parser import referenced_candidate_ids

_MYSQL_LOCK_NOWAIT_ERROR = 3572
_PENDING_DELETIONS = "upload_file_blob_deletions"
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _PendingBlobDeletion:
    transaction: SessionTransaction
    files: tuple[UploadFileReferenceCandidate, ...]
    delete_blob: Callable[[str], None]


@dataclass
class _PendingBlobDeletions:
    items: list[_PendingBlobDeletion]


def _get_pending_blob_deletions(session: Session) -> _PendingBlobDeletions:
    """Return the transaction-local deferred deletion holder.

    Preconditions: ``session.info`` is owned by this Session; an existing value under the private key must have
    been created by this module. Postconditions: return the existing holder or install an empty one; incompatible
    state raises ``TypeError`` without scheduling a deletion.
    """
    value = session.info.get(_PENDING_DELETIONS)
    if value is None:
        pending = _PendingBlobDeletions([])
        session.info[_PENDING_DELETIONS] = pending
        return pending
    if not isinstance(value, _PendingBlobDeletions):
        raise TypeError(f"Invalid {_PENDING_DELETIONS} Session state")
    return value


def _delete_committed_blobs(session: Session) -> None:
    """Publish blob deletions after the outer database transaction commits.

    Preconditions: SQLAlchemy invokes this for a Session that may contain module-owned pending deletions.
    Postconditions: nested commits do nothing. An outer commit consumes the holder and logs failed or
    skipped storage deletes by key because metadata is already durable. Log deletion also records the tenant and task.
    """
    # A released savepoint also emits after_commit. Its outer transaction can
    # still roll back, so only the outermost commit may publish this effect.
    if session.in_nested_transaction():
        return
    value = session.info.pop(_PENDING_DELETIONS, None)
    if value is None:
        return
    if not isinstance(value, _PendingBlobDeletions):
        raise TypeError(f"Invalid {_PENDING_DELETIONS} Session state")
    context = FileReclamationContext.from_session(session)
    for deletion in value.items:
        for file in deletion.files:
            if context is not None and monotonic() >= context.deadline:
                logger.warning(
                    "Skipped blob deletion after cleanup deadline: tenant=%s task=%s file_id=%s key=%s",
                    context.tenant_id,
                    context.task_id,
                    file.id,
                    file.key,
                    extra={"tenant_id": context.tenant_id, "task_id": context.task_id},
                )
            else:
                try:
                    deletion.delete_blob(file.key)
                except FileNotFoundError:
                    pass
                except Exception:
                    # Orphan storage maintenance can discover the unowned blob by key.
                    if context is None:
                        logger.exception(
                            "Committed upload deletion left an orphaned blob, file_id=%s key=%s", file.id, file.key
                        )
                    else:
                        logger.exception(
                            "Committed upload deletion left an orphaned blob, tenant=%s task=%s file_id=%s key=%s",
                            context.tenant_id,
                            context.task_id,
                            file.id,
                            file.key,
                            extra={"tenant_id": context.tenant_id, "task_id": context.task_id},
                        )


def _discard_rolled_back_blobs(session: Session, rolled_back: SessionTransaction) -> None:
    """Discard effects owned by a rolled-back transaction subtree.

    Preconditions: ``rolled_back`` belongs to ``session``. Postconditions: only deletions whose owning transaction
    remains outside that subtree stay scheduled; no storage operation is performed.
    """
    value = session.info.get(_PENDING_DELETIONS)
    if value is None:
        return
    if not isinstance(value, _PendingBlobDeletions):
        raise TypeError(f"Invalid {_PENDING_DELETIONS} Session state")
    retained: list[_PendingBlobDeletion] = []
    for deletion in value.items:
        transaction: SessionTransaction | None = deletion.transaction
        while transaction is not None and transaction is not rolled_back:
            transaction = transaction.parent
        if transaction is None:
            retained.append(deletion)
    value.items = retained


def _discard_finished_transaction_blobs(session: Session, transaction: SessionTransaction) -> None:
    """Clear abandoned effects when an outer transaction finishes.

    Preconditions: SQLAlchemy invokes this after transaction completion. Postconditions: finishing an outer
    transaction removes module state so a reused Session cannot publish an earlier transaction's effects.
    """
    # close() can roll back without after_soft_rollback. A reused Session must
    # never execute effects from the transaction it previously abandoned.
    if transaction.parent is None:
        session.info.pop(_PENDING_DELETIONS, None)


def _delete_blobs_after_commit(
    session: Session,
    files: tuple[UploadFileReferenceCandidate, ...],
    delete_blob: Callable[[str], None],
) -> None:
    """Schedule candidate blobs for deletion after the caller commits metadata.

    Preconditions: non-empty ``files`` requires an active Session transaction. Postconditions: the effect is
    attached to that transaction and publishes only after its outer commit; rollback or Session close discards it.
    """
    if not files:
        return
    transaction = session.get_nested_transaction() or session.get_transaction()
    assert transaction is not None
    if not event.contains(session, "after_commit", _delete_committed_blobs):
        event.listen(session, "after_commit", _delete_committed_blobs)
        event.listen(session, "after_soft_rollback", _discard_rolled_back_blobs)
        event.listen(session, "after_transaction_end", _discard_finished_transaction_blobs)
    pending = _get_pending_blob_deletions(session)
    pending.items.append(_PendingBlobDeletion(transaction, files, delete_blob))


def _is_owner_lock_not_available(error: OperationalError) -> bool:
    original = error.orig
    if isinstance(original, LockNotAvailable):
        return True
    return bool(
        isinstance(original, PyMySQLOperationalError) and original.args and original.args[0] == _MYSQL_LOCK_NOWAIT_ERROR
    )


class UploadFileReferenceQuery(Protocol):
    """Return candidate ids referenced by one owning domain."""

    def __call__(
        self,
        session: Session,
        *,
        tenant_id: str,
        candidates: Sequence[UploadFileReferenceCandidate],
    ) -> set[str]: ...


def find_referenced_upload_file_ids_in_session(
    session: Session,
    *,
    tenant_id: str,
    candidates: Sequence[UploadFileReferenceCandidate],
    reference_queries: Sequence[UploadFileReferenceQuery],
    retry_on_contention: bool,
) -> set[str]:
    """Return live candidates using the same owner registry as reclamation."""

    referenced_ids: set[str] = set()
    remaining = tuple(candidates)
    for query in reference_queries:
        try:
            with session.begin_nested():
                newly_referenced = query(session, tenant_id=tenant_id, candidates=remaining)
        except OperationalError as error:
            if not _is_owner_lock_not_available(error):
                raise
            if retry_on_contention:
                raise
            # An owner row is changing while maintenance is checking candidates.
            # Without a trustworthy current read, retain every remaining file.
            referenced_ids.update(candidate.id for candidate in remaining)
            break
        referenced_ids.update(newly_referenced)
        remaining = tuple(candidate for candidate in remaining if candidate.id not in newly_referenced)
        if not remaining:
            break
    return referenced_ids


def _lock_tool_file_candidates(
    session: Session, *, tenant_id: str, tool_file_ids: Sequence[str]
) -> tuple[ToolFile, ...]:
    """Lock tool files from deleted conversations, excluding Skill assets and legacy URL references.

    The caller owns the transaction and must still check the remaining files against all owner domains.
    Query failures propagate before any metadata or blobs are removed.
    """
    if not tool_file_ids:
        return ()
    tools = session.scalars(
        select(ToolFile)
        .where(
            ToolFile.tenant_id == tenant_id,
            ToolFile.id.in_(tool_file_ids),
            ToolFile.file_key != "",
            ~exists().where(SkillDraftFile.tool_file_id == ToolFile.id),
            ~exists().where(SkillVersion.archive_tool_file_id == ToolFile.id),
        )
        .order_by(ToolFile.id)
        .with_for_update()
    ).all()
    # Only legacy tool attachments and remote inputs rely on the URL. Modern
    # attachments are checked by their indexed file ID in the chat owner query.
    referenced: set[str] = set()
    for batch in candidate_batches([UploadFileReferenceCandidate(tool.id, tool.file_key) for tool in tools]):
        urls = session.scalars(
            select(MessageFile.url)
            .join(Message, Message.id == MessageFile.message_id)
            .join(App, App.id == Message.app_id)
            .where(
                App.tenant_id == tenant_id,
                MessageFile.url.is_not(None),
                or_(MessageFile.upload_file_id.is_(None), MessageFile.transfer_method == FileTransferMethod.REMOTE_URL),
                payload_reference_predicate((MessageFile.url,), batch),
            )
            .with_for_update(read=True, nowait=True, of=MessageFile)
        )
        referenced.update(referenced_candidate_ids(urls, batch))
    return tuple(tool for tool in tools if tool.id not in referenced)


class SQLAlchemyUploadFileReclaimer:
    """Reclaim candidate files only after every owning domain releases them."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        files: UploadFileRepository,
        reference_queries: Sequence[UploadFileReferenceQuery],
    ) -> None:
        self._session_factory = session_factory
        self._files = files
        self._reference_queries = tuple(reference_queries)

    def delete_unreferenced_files(
        self,
        *,
        tenant_id: str,
        file_ids: Sequence[str],
        delete_blob: Callable[[str], None],
        tool_file_ids: Sequence[str] = (),
        retry_on_contention: bool = True,
    ) -> tuple[str, ...]:
        """Commit unreferenced metadata removal before deleting its blobs.

        Supply separate upload and tool IDs from the same tenant. Only IDs
        released by all owners are returned. A database rollback retains the blob.
        Storage failures leave unowned objects for orphan-storage maintenance.
        Owner-lock contention raises by default so a caller-owned deletion
        transaction rolls back with its durable candidate evidence intact.
        """

        with self._session_factory.begin() as session:
            return self.delete_unreferenced_files_in_session(
                session,
                tenant_id=tenant_id,
                file_ids=file_ids,
                tool_file_ids=tool_file_ids,
                delete_blob=delete_blob,
                retry_on_contention=retry_on_contention,
            )

    def delete_unreferenced_files_in_session(
        self,
        session: Session,
        *,
        tenant_id: str,
        file_ids: Sequence[str],
        delete_blob: Callable[[str], None],
        tool_file_ids: Sequence[str] = (),
        retry_on_contention: bool = True,
    ) -> tuple[str, ...]:
        """Check tenant-scoped candidates together under file locks in the caller's transaction.

        Return IDs staged for removal. Only an outer commit publishes blob deletions.
        """

        files = self._files.lock_reclamation_candidates_in_session(
            session,
            tenant_id=tenant_id,
            file_ids=file_ids,
        )
        tools = _lock_tool_file_candidates(session, tenant_id=tenant_id, tool_file_ids=tool_file_ids)
        candidates = [UploadFileReferenceCandidate(file.id, file.key) for file in files]
        candidates.extend(UploadFileReferenceCandidate(tool.id, tool.file_key) for tool in tools)
        if not candidates:
            return ()
        referenced_ids = find_referenced_upload_file_ids_in_session(
            session,
            tenant_id=tenant_id,
            candidates=candidates,
            reference_queries=self._reference_queries,
            retry_on_contention=retry_on_contention,
        )

        for file in files:
            if file.id not in referenced_ids:
                self._files.delete_in_session(session, file)
        for tool in tools:
            if tool.id not in referenced_ids:
                session.delete(tool)
        deleted_files = tuple(candidate for candidate in candidates if candidate.id not in referenced_ids)
        _delete_blobs_after_commit(session, deleted_files, delete_blob)
        return tuple(file.id for file in deleted_files)
