"""Reserve one trial across generation or audio inspection, without retaining a transaction."""

from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol


@dataclass(slots=True)
class TrialReservation:
    """A successful request with no generated result can relinquish its trial."""

    cancelled: bool = False

    def cancel(self) -> None:
        self.cancelled = True


class TrialAppUsage(Protocol):
    def reserve(self, *, app_id: str, account_id: str) -> AbstractContextManager[TrialReservation]:
        """Charge before entering, refund on failure or cancellation, and otherwise keep the charge."""
        ...
