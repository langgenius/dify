"""Pure domain value object for resolved Cloud Apps quota policy."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AppQuotaAllowance:
    """Authoritative Cloud Apps quota policy resolved outside a write transaction.

    ``limit`` is ``None`` for non-Cloud deployments and unlimited Cloud plans, or a
    strictly positive integer cap for finite Cloud plans.
    """

    limit: int | None
    # Only opted-in Cloud admissions consult the committed local capacity under the tenant lock.
    guard_transitions: bool = False

    def __post_init__(self) -> None:
        if self.limit is not None and self.limit <= 0:
            raise ValueError("Finite AppQuotaAllowance limit must be positive")


UNLIMITED_APP_QUOTA = AppQuotaAllowance(limit=None)
