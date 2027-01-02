"""Unit tests for the outer gateways used by web passport issuance."""

import pytest

from libs.passport import PassportService
from services.enterprise.enterprise_service import WebAppAccessMode
from services.web_passport_gateways import PassportTokenGateway
from services.web_passport_service import WebAppAuthType, WebPassportUnauthorizedError, resolve_web_app_auth_type


def _passport() -> PassportService:
    passport = PassportService()
    passport.sk = "test-secret-key-with-at-least-32-bytes"
    return passport


@pytest.mark.parametrize(
    ("access_mode", "expected"),
    [
        (WebAppAccessMode.PUBLIC, WebAppAuthType.PUBLIC),
        (WebAppAccessMode.PRIVATE, WebAppAuthType.INTERNAL),
        (WebAppAccessMode.PRIVATE_ALL, WebAppAuthType.INTERNAL),
        (WebAppAccessMode.SSO_VERIFIED, WebAppAuthType.EXTERNAL),
    ],
)
def test_access_mode_requires_matching_login_type(
    access_mode: WebAppAccessMode,
    expected: WebAppAuthType,
) -> None:
    assert resolve_web_app_auth_type(access_mode) == expected


def test_passport_token_gateway_delegates_issue_and_verify() -> None:
    passport = _passport()
    gateway = PassportTokenGateway(passport=passport)

    token = gateway.issue({"sub": "account-1"})

    assert gateway.verify(token) == {"sub": "account-1"}


def test_passport_token_gateway_translates_unauthorized() -> None:
    passport = _passport()
    gateway = PassportTokenGateway(passport=passport)
    expired_token = passport.issue({"exp": 0})

    with pytest.raises(WebPassportUnauthorizedError, match="Token has expired"):
        gateway.verify(expired_token)


def test_passport_token_gateway_translates_invalid_token() -> None:
    passport = _passport()
    gateway = PassportTokenGateway(passport=passport)

    with pytest.raises(WebPassportUnauthorizedError, match="Invalid token"):
        gateway.verify("invalid-token")
