from typing import Literal

from pydantic import Field

from fields.base import ResponseModel
from services.billing_client.billing import HostedCreditsBucket


class MeteredCreditBalanceResponse(ResponseModel):
    """The exact v2 wallet for the Console alongside legacy credit totals."""

    unit_version: Literal["v2_micro_1e6"]
    is_metered_v2: Literal[True]
    bucket: HostedCreditsBucket
    signed_balance: str
    display_signed_balance: str
    effective_quota: str
    display_effective_quota: str
    debt_amount: str
    display_debt_amount: str
    in_flight_reserved: str
    available_for_reserve: str
    is_unlimited: bool
    exhausted_at: str | None = Field(default=None, exclude_if=lambda value: value is None)
    period_end: str | None = Field(default=None, exclude_if=lambda value: value is None)
