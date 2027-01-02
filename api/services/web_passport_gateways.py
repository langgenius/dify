"""Outer gateways used by the web passport application service."""

from collections.abc import Mapping
from typing import Any

from werkzeug.exceptions import Unauthorized

from libs.passport import PassportService
from services.web_passport_service import WebPassportUnauthorizedError


class PassportTokenGateway:
    def __init__(self, *, passport: PassportService) -> None:
        self._passport = passport

    def verify(self, token: str) -> Mapping[str, Any]:
        try:
            return self._passport.verify(token)
        except Unauthorized as exc:
            description = exc.description or "Invalid token."
            raise WebPassportUnauthorizedError(description) from exc

    def issue(self, payload: Mapping[str, Any]) -> str:
        return self._passport.issue(dict(payload))
