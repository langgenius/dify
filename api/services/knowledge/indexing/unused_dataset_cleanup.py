"""Coordinate unused index deletion without keeping a SQL transaction open during provider I/O."""

import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from typing import Protocol

from enums import CloudPlan
from enums.knowledge import IndexStructureType, IndexTechniqueType
from services.knowledge.indexing.contracts import DatasetIndex, IndexDataset, UnusedDatasetCandidate

logger = logging.getLogger(__name__)


class CleanupStore(Protocol):
    """Yield detached inactive datasets, closing each read before plan lookup or provider I/O.

    Disable documents, add requested logs and remove keyword rows atomically within the tenant.
    Return whether keyword file deletion is needed after commit. Propagate transaction failures.
    """

    def candidates(self, cutoff: datetime) -> Iterator[UnusedDatasetCandidate]: ...
    def disable(self, dataset: IndexDataset, *, add_logs: bool, delete_keywords: bool) -> bool: ...


@dataclass(frozen=True, slots=True)
class UnusedDatasetCleanupService:
    """Release discovery reads before invoking the index provider."""

    store: CleanupStore
    open_index: Callable[[str], DatasetIndex]
    delete_keywords: Callable[[IndexDataset, Callable[[], bool]], None]
    workspace_plan: Callable[[str], str]
    all_plans_age: timedelta
    sandbox_age: timedelta

    def run(self, now: datetime) -> None:
        """Apply both inactivity windows at the supplied time. Isolate failures to one candidate."""
        self._clean_candidates(now - self.all_plans_age, sandbox_only=False)
        self._clean_candidates(now - self.sandbox_age, sandbox_only=True)

    def _clean_candidates(self, cutoff: datetime, *, sandbox_only: bool) -> None:
        """Only the unrestricted pass records automatic disablement logs. Discovery errors propagate."""
        for candidate in self.store.candidates(cutoff):
            dataset = candidate.dataset
            try:
                if not sandbox_only or self.workspace_plan(dataset.tenant_id) == CloudPlan.SANDBOX:
                    self.clean(candidate, add_logs=not sandbox_only)
            except Exception:
                logger.exception("Failed to clean unused dataset %s in tenant %s", dataset.id, dataset.tenant_id)

    def clean(self, candidate: UnusedDatasetCandidate, *, add_logs: bool) -> None:
        """Disable after successful vector deletion, or commit keyword removal with the disable."""
        dataset = candidate.dataset
        form = candidate.doc_form or IndexStructureType.PARAGRAPH_INDEX
        if form == IndexStructureType.PARAGRAPH_INDEX and dataset.indexing_technique != IndexTechniqueType.HIGH_QUALITY:
            disable = partial(self.store.disable, dataset, add_logs=add_logs, delete_keywords=True)
            self.delete_keywords(dataset, disable)
            return
        self.open_index(form).clean(dataset, with_keywords=True)
        self.store.disable(dataset, add_logs=add_logs, delete_keywords=False)
