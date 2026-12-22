from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel
from werkzeug.exceptions import HTTPException


class BaseHTTPException(HTTPException):
    error_code: str = "unknown"
    data: dict[str, Any] | None = None

    def __init__(self, description=None, response=None):
        super().__init__(description, response)

        self.data = {
            "code": self.error_code,
            "message": self.description,
            "status": self.code,
        }


class QuotaDisabledResourceDetails(BaseModel):
    """Minimal display identity returned on Console quota-disabled resource errors."""

    id: str
    name: str
    icon_type: str | None = None
    icon: str | None = None
    icon_background: str | None = None
    icon_url: str | None = None


class AppQuotaDisabledDetails(QuotaDisabledResourceDetails):
    """Minimal display identity and export permission returned on Console quota-disabled App errors."""

    can_export: bool | None = None


class AgentQuotaDisabledDetails(QuotaDisabledResourceDetails):
    """Minimal display identity and export permission returned on Console quota-disabled Agent errors."""

    can_export: bool | None = None


class WorkspaceMemberDisabledError(BaseHTTPException):
    """The account's seat in the target workspace is disabled by plan quota."""

    error_code = "workspace_member_disabled"
    description = "Your access to this workspace is disabled."
    code = 403


class RelayedHTTPError(BaseHTTPException):
    """An error whose ``code`` and status are relayed from a downstream service at runtime.

    Emits the standard error body, but its codes cannot be listed per class. Declaring it
    with ``error_responses`` keeps the operation's error codes and statuses open.
    """

    def __init__(self, *, status: int, error_code: str, message: str, details: Mapping[str, Any] | None = None) -> None:
        self.code = status
        self.error_code = error_code
        super().__init__(description=message)
        if details:
            assert self.data is not None
            self.data["details"] = dict(details)
