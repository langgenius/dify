"""Best-effort file reclamation for one worker claim, independent of log checkpoints."""

import logging
import re
from dataclasses import dataclass, field
from itertools import batched

from .contracts import LogDeletionBatchResult
from .ports import LogDeletionFileReclaimer

logger = logging.getLogger(__name__)

_MAX_BATCHES = 5
_MAX_FILES = 500


@dataclass(slots=True)
class LogDeletionFileCleanup:
    """Buffer committed IDs for one claim. Never carry lock or ownership decisions between batches."""

    tenant_id: str
    task_id: str
    attempt: int
    reclaim: LogDeletionFileReclaimer
    _uploads: set[str] = field(default_factory=set, init=False)
    _tools: set[str] = field(default_factory=set, init=False)
    _batches: int = field(default=0, init=False)
    _paused: bool = field(default=False, init=False)
    _skipped: int = field(default=0, init=False)

    def add_batch(self, batch: LogDeletionBatchResult) -> None:
        """Accept only committed candidates. Flush bounded groups and the final partial group.

        Record IDs before buffering so a hard stop can be investigated. A timed-out
        ownership check suspends later groups for this claim, never log deletion.
        """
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
                    self._flush()
        if self._batches >= _MAX_BATCHES or not batch.has_more:
            self._flush()

    def _flush(self) -> None:
        """Consume buffered IDs once. Report failed groups without retrying committed log work."""
        self._batches = 0
        if not self._uploads and not self._tools:
            return
        uploads, tools = tuple(sorted(self._uploads)), tuple(sorted(self._tools))
        if self._paused:
            self._skipped += len(uploads) + len(tools)
            self._log_ids("skipped", "upload", uploads)
            self._log_ids("skipped", "tool", tools)
        else:
            self._check(uploads, tools)
        self._uploads.clear()
        self._tools.clear()

    def _check(self, uploads: tuple[str, ...], tools: tuple[str, ...]) -> None:
        """Recheck a bounded group. Keep it buffered until the call returns in case the worker exits."""
        try:
            released = self.reclaim(tenant_id=self.tenant_id, upload_file_ids=uploads, tool_file_ids=tools)
        except Exception as error:
            self._paused = isinstance(error, TimeoutError)
            logger.warning(
                "File reclamation failed after log deletion: tenant=%s task=%s attempt=%s error=%s paused=%s",
                self.tenant_id,
                self.task_id,
                self.attempt,
                type(error).__name__,
                self._paused,
                exc_info=True,
            )
            self._log_ids("failed", "upload", uploads)
            self._log_ids("failed", "tool", tools)
        else:
            logger.info(
                "Log deletion files checked: tenant=%s task=%s attempt=%s checked=%s released=%s",
                self.tenant_id,
                self.task_id,
                self.attempt,
                len(uploads) + len(tools),
                len(released),
            )

    def report_pending(self) -> None:
        """Report unprocessed IDs on exit. Do not start new work after cancellation or loss of a lease."""
        self._log_ids("unprocessed", "upload", tuple(sorted(self._uploads)))
        self._log_ids("unprocessed", "tool", tuple(sorted(self._tools)))
        if self._skipped:
            logger.warning(
                "Log deletion file checks suspended after timeout: tenant=%s task=%s attempt=%s skipped=%s",
                self.tenant_id,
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
                "Log deletion file candidates: tenant=%s task=%s attempt=%s status=%s kind=%s ids=%s",
                self.tenant_id,
                self.task_id,
                self.attempt,
                status,
                kind,
                ",".join(chunk),
            )
