"""Precision-preserving data for displaying a metered workspace wallet."""

import re
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class MeteredCreditBalance:
    bucket: str
    signed_balance: str
    display_signed_balance: str
    effective_quota: str
    display_effective_quota: str
    debt_amount: str
    display_debt_amount: str
    in_flight_reserved: str
    available_for_reserve: str
    is_unlimited: bool
    # Absent for funded or unlimited wallets and for cycles without a scheduled reset, respectively.
    exhausted_at: str | None = None
    period_end: str | None = None
    unit_version: Literal["v2_micro_1e6"] = "v2_micro_1e6"
    is_metered_v2: Literal[True] = True


def display_microcredits(amount: int, *upstream_labels: str | None) -> str:
    """Use a six-place display value or format an exact integer number of microcredits."""
    for label in upstream_labels:
        if label is not None and re.fullmatch(r"-?[0-9]+\.[0-9]{6}", label):
            return label
    credits, fractional = divmod(abs(amount), 1_000_000)
    return f"{'-' if amount < 0 else ''}{credits}.{fractional:06d}"
