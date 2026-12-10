"""Pure domain value object for resolved Cloud Apps quota policy."""

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AppQuotaAllowance:
    """Authoritative Cloud Apps quota policy resolved outside a write transaction.

    ``limit`` is ``None`` for non-Cloud deployments and unlimited Cloud plans, or a
    strictly positive integer cap for finite Cloud plans.
    """

    limit: int | None
    # Cloud admissions may need to refresh an allowance obtained before the workspace lock.
    refresh_limit: Callable[[str], int | None] | None = None

    def __post_init__(self) -> None:
        if self.limit is not None and self.limit <= 0:
            raise ValueError("Finite AppQuotaAllowance limit must be positive")


UNLIMITED_APP_QUOTA = AppQuotaAllowance(limit=None)
