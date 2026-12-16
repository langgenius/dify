"""Pure domain value object for resolved Cloud Apps quota policy."""

from dataclasses import dataclass
from enum import StrEnum


class ResourceKind(StrEnum):
    """The two resource kinds counted against the Apps quota."""

    APP = "app"
    ROSTER_AGENT = "agent"


@dataclass(frozen=True, slots=True)
class AppQuotaAllowance:
    """Authoritative Cloud Apps quota policy resolved outside a write transaction.

    ``limit`` is ``None`` for non-Cloud deployments and unlimited Cloud plans, or a
    strictly positive integer cap for finite Cloud plans.
    """

    limit: int | None

    def __post_init__(self) -> None:
        if self.limit is not None and self.limit <= 0:
            raise ValueError("Finite AppQuotaAllowance limit must be positive")


UNLIMITED_APP_QUOTA = AppQuotaAllowance(limit=None)
