"""Temporary gray-build timings. A task attempt never shares counters with another worker."""

import logging
from collections import defaultdict
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from time import perf_counter

logger = logging.getLogger(__name__)
_SLOW_MS = 500


@dataclass(slots=True)
class LogDeletionDiagnostics:
    """Track cursor execution and streaming work separately for one task attempt."""

    task_id: str
    statements: int = 0
    cursor_active: bool = False
    sql_ms: defaultdict[str, float] = field(default_factory=lambda: defaultdict(float))
    scan_ms: defaultdict[str, float] = field(default_factory=lambda: defaultdict(float))

    def record_sql(self, group: str, operation: str, table: str, elapsed_ms: float, *, failed: bool) -> None:
        """Accumulate one driver call. Callers supply metadata labels only, never SQL or parameter values."""
        self.statements += 1
        self.sql_ms[group] += elapsed_ms
        if elapsed_ms > _SLOW_MS:
            logger.warning(
                "Slow log deletion SQL: task=%s group=%s operation=%s table=%s elapsed_ms=%.1f failed=%s",
                self.task_id,
                group,
                operation,
                table,
                elapsed_ms,
                failed,
            )

    def report(self) -> None:
        """Log bounded totals on exit, including the time spent on failed or interrupted attempts."""
        if self.statements:
            logger.info(
                "Log deletion SQL totals: task=%s statements=%s sql_ms=%.1f conversation_ms=%.1f message_ms=%.1f "
                "workflow_ms=%.1f node_ms=%.1f file_ms=%.1f other_ms=%.1f",
                self.task_id,
                self.statements,
                sum(self.sql_ms.values()),
                self.sql_ms["conversation"],
                self.sql_ms["message"],
                self.sql_ms["workflow"],
                self.sql_ms["node"],
                self.sql_ms["file"],
                self.sql_ms["other"],
            )
        if self.scan_ms:
            logger.info(
                "Log deletion input scans: task=%s conversations_ms=%.1f messages_ms=%.1f",
                self.task_id,
                self.scan_ms["conversations"],
                self.scan_ms["messages"],
            )


current_diagnostics: ContextVar[LogDeletionDiagnostics | None] = ContextVar("log_deletion_diagnostics", default=None)


@contextmanager
def log_deletion_diagnostics(task_id: str) -> Generator[LogDeletionDiagnostics]:
    """Collect timings for a trusted task ID and restore the enclosing context even if execution raises."""
    diagnostics = LogDeletionDiagnostics(task_id)
    token = current_diagnostics.set(diagnostics)
    try:
        yield diagnostics
    finally:
        current_diagnostics.reset(token)
        diagnostics.report()


@contextmanager
def measure_input_scan(table: str) -> Generator[None]:
    """Time the entire server cursor lifecycle and parsing, excluding already measured SQL execution."""
    diagnostics = current_diagnostics.get()
    if diagnostics is None:
        yield
        return

    prior_sql_ms = sum(diagnostics.sql_ms.values())
    started = perf_counter()
    try:
        yield
    finally:
        # On a driver failure after_cursor_execute never fires. The transaction
        # exit hook owns this interval, so do not count it again as a fetch.
        if not diagnostics.cursor_active:
            elapsed_ms = (perf_counter() - started) * 1000
            execute_ms = sum(diagnostics.sql_ms.values()) - prior_sql_ms
            scan_ms = max(0.0, elapsed_ms - execute_ms)
            diagnostics.scan_ms[table] += scan_ms
            if scan_ms > _SLOW_MS:
                logger.warning(
                    "Slow log deletion input scan: task=%s table=%s elapsed_ms=%.1f",
                    diagnostics.task_id,
                    table,
                    scan_ms,
                )
