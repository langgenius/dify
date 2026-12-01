"""Validated Tokener metering payloads without transport or persistence dependencies."""

from typing import Annotated, Literal, NotRequired, TypedDict

from pydantic import Field

from enums.model_billing import TokenerEntitlementStatus

_UnsignedDecimalString = Annotated[str, Field(pattern=r"^\d+$")]
_CanonicalUnsignedDecimalString = Annotated[str, Field(pattern=r"^(0|[1-9]\d*)$")]
_SignedDecimalString = Annotated[str, Field(pattern=r"^-?\d+$")]
_PostedAmount = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]*)$")]
_PurchasedBalance = Annotated[str, Field(pattern=r"^(0|-?[1-9][0-9]*)$")]
_IsoDateString = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]


class TokenerCurrentMonthAvailableMetering(TypedDict):
    status: Literal["available"]
    start_date: _IsoDateString
    end_date: _IsoDateString
    billed_usd_micro: _UnsignedDecimalString
    request_count: _UnsignedDecimalString


class TokenerCurrentMonthUnavailableMetering(TypedDict):
    status: Literal["unavailable"]
    start_date: _IsoDateString
    end_date: _IsoDateString
    error_code: Annotated[str, Field(pattern=r"^[a-z0-9_]{1,100}$")]


TokenerCurrentMonthMetering = TokenerCurrentMonthAvailableMetering | TokenerCurrentMonthUnavailableMetering


class TokenerAllowanceMetering(TypedDict):
    window_id: str
    source_ref: str
    amount_usd_micro: _CanonicalUnsignedDecimalString
    available_usd_micro: _CanonicalUnsignedDecimalString
    starts_at: str
    ends_at: str


class TokenerPostedPlanAllowanceMetering(TypedDict):
    """Latest posted ledger amounts without a dated window or readiness guarantee."""

    version: Annotated[int, Field(gt=0)]
    amount_usd_micro: _PostedAmount
    used_usd_micro: _PostedAmount
    available_usd_micro: _PostedAmount


class TokenerTenantMeteringResponse(TypedDict):
    tenant_id: str
    currency: Literal["USD"]
    available_usd_micro: _SignedDecimalString
    current_month: TokenerCurrentMonthMetering
    balance_generated_at: str
    usage_generated_at: NotRequired[str]
    allowance: NotRequired[TokenerAllowanceMetering | None]
    # Absent or null means no posted ledger projection was supplied.
    posted_plan_allowance: NotRequired[TokenerPostedPlanAllowanceMetering | None]
    # Absent or null means unknown; "0" means the independent balance is zero.
    purchased_available_usd_micro: NotRequired[_PurchasedBalance | None]
    entitlement_status: NotRequired[TokenerEntitlementStatus | None]
    entitlement_error_code: NotRequired[Annotated[str, Field(pattern=r"^[a-z0-9_]{1,100}$")]]
