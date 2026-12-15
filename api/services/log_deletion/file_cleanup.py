"""Best-effort file reclamation for one worker claim, independent of log checkpoints."""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from itertools import batched
from time import monotonic

from domain.log_deletion import ensure_naive_utc_datetime

from .contracts import LogDeletionBatchResult
from .ports import LogDeletionFileReclaimer

logger = logging.getLogger(__name__)

_MAX_BATCHES = 5
_MAX_FILES = 100
_CLEANUP_SECONDS = 45
_LEASE_MARGIN_SECONDS = 15


def error_sqlstate(error: Exception) -> str:
    """Extract only a five-character SQLSTATE from a database failure or its retry/timeout wrapper."""
    for cause in (error, error.__cause__):
        original = getattr(cause, "orig", cause)
        code = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
        if isinstance(code, str) and re.fullmatch(r"[A-Z0-9]{5}", code):
            return code
    return "-"


@dataclass(slots=True)
class LogDeletionFileCleanup:
    """Buffer committed IDs for one claim. Never carry lock or ownership decisions between batches."""

    tenant_id: str
    app_id: str
    task_id: str
    attempt: int
    reclaim: LogDeletionFileReclaimer
    _uploads: set[str] = field(default_factory=set, init=False)
    _tools: set[str] = field(default_factory=set, init=False)
    _batches: int = field(default=0, init=False)
    _group: int = field(default=0, init=False)
    _paused: bool = field(default=False, init=False)
    _skipped: int = field(default=0, init=False)

    def add_batch(self, batch: LogDeletionBatchResult, *, now: datetime) -> None:
        """Accept only committed candidates. Flush bounded groups and the final partial group.

        All groups between checkpoints share the time left after log deletion and
        exclusive cleanup. Keep time for the worker to reach its next checkpoint.
        Exhausting the budget suspends file checks for this claim only.
        """
        if batch.task is None:
            return
        expiry = batch.task.lease_expires_at
        remaining = (expiry - ensure_naive_utc_datetime(now)).total_seconds() if expiry is not None else 0
        deadline = monotonic() + min(_CLEANUP_SECONDS, remaining - _LEASE_MARGIN_SECONDS)
        self._batches += 1
        for kind, ids, pending in (
            ("upload", batch.upload_file_ids, self._uploads),
            ("tool", batch.tool_file_ids, self._tools),
        ):
            if not self._paused:
                self._log_ids("pending", kind, ids)
            for file_id in ids:
                pending.add(file_id)
                if len(self._uploads) + len(self._tools) >= _MAX_FILES:
                    self._flush(deadline)
        # A partial group left by a split already includes this commit.
        if self._batches == 0 and (self._uploads or self._tools):
            self._batches = 1
        if self._paused or self._batches >= _MAX_BATCHES or not batch.has_more:
            self._flush(deadline)

    def _flush(self, deadline: float) -> None:
        """Consume a buffered group once. Report skipped IDs without starting work past the deadline."""
        self._batches = 0
        if not self._uploads and not self._tools:
            return
        uploads, tools = tuple(sorted(self._uploads)), tuple(sorted(self._tools))
        if monotonic() >= deadline:
            self._paused = True
        if self._paused:
            self._skipped += len(uploads) + len(tools)
            self._log_ids("skipped", "upload", uploads)
            self._log_ids("skipped", "tool", tools)
        else:
            self._check(uploads, tools, deadline)
        self._uploads.clear()
        self._tools.clear()

    def _check(self, uploads: tuple[str, ...], tools: tuple[str, ...], deadline: float) -> None:
        """Time one group of committed candidates. Report errors by type and code, never by SQL or parameters."""
        self._group += 1
        started = monotonic()
        try:
            released = self.reclaim(
                tenant_id=self.tenant_id,
                task_id=self.task_id,
                upload_file_ids=uploads,
                tool_file_ids=tools,
                deadline=deadline,
            )
        except Exception as error:
            finished = monotonic()
            self._paused = isinstance(error, TimeoutError) or finished >= deadline
            logger.warning(
                "File reclamation failed after log deletion: tenant=%s app=%s task=%s attempt=%s group=%s "
                "candidates=%s elapsed_ms=%.1f budget_ms=%.1f error=%s sqlstate=%s paused=%s",
                self.tenant_id,
                self.app_id,
                self.task_id,
                self.attempt,
                self._group,
                len(uploads) + len(tools),
                (finished - started) * 1000,
                (deadline - started) * 1000,
                type(error).__name__,
                error_sqlstate(error),
                self._paused,
            )
            self._log_ids("failed", "upload", uploads)
            self._log_ids("failed", "tool", tools)
        else:
            # Blob removal can finish late after a successful metadata commit.
            finished = monotonic()
            self._paused = finished >= deadline
            logger.info(
                "Log deletion files checked: tenant=%s app=%s task=%s attempt=%s group=%s "
                "checked=%s released=%s elapsed_ms=%.1f budget_ms=%.1f paused=%s",
                self.tenant_id,
                self.app_id,
                self.task_id,
                self.attempt,
                self._group,
                len(uploads) + len(tools),
                len(released),
                (finished - started) * 1000,
                (deadline - started) * 1000,
                self._paused,
            )

    def report_pending(self) -> None:
        """Report unprocessed IDs on exit. Do not start new work after cancellation or loss of a lease."""
        self._log_ids("unprocessed", "upload", tuple(sorted(self._uploads)))
        self._log_ids("unprocessed", "tool", tuple(sorted(self._tools)))
        if self._skipped:
            logger.warning(
                "Log deletion file checks suspended after timeout: tenant=%s app=%s task=%s attempt=%s skipped=%s",
                self.tenant_id,
                self.app_id,
                self.task_id,
                self.attempt,
                self._skipped,
            )

    def _log_ids(self, status: str, kind: str, ids: tuple[str, ...]) -> None:
        """Keep diagnostic lines bounded. IDs identify candidates to recheck, never permission to delete."""
        # A malformed ID from historical input JSON may contain arbitrary user text.
        file_ids = (value for value in ids if re.fullmatch(r"[0-9a-fA-F-]{32,36}", value))
        for chunk in batched(file_ids, 100, strict=False):
            logger.log(
                logging.INFO if status == "pending" else logging.WARNING,
                "Log deletion file candidates: tenant=%s app=%s task=%s attempt=%s status=%s kind=%s ids=%s",
                self.tenant_id,
                self.app_id,
                self.task_id,
                self.attempt,
                status,
                kind,
                ",".join(chunk),
            )
