from unittest.mock import patch

import pytest
from flask import Flask

from controllers.web import human_input_form_access_request as controller
from libs.exception import BaseHTTPException
from services.human_input_v2.email_otp_service import AccessChallenge, EmailOtpService


def test_access_returns_challenge_without_changing_public_contract(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    challenge = AccessChallenge(challenge_token="opaque-challenge", expires_in_seconds=600, resend_after_seconds=60)
    monkeypatch.setattr(EmailOtpService, "request_access", lambda _self, _form_token, **_kwargs: challenge)
    with app.test_request_context("/api/form/human-input/v2/public/form-token/access-request", method="POST"):
        response = controller.FormAccessRequestApi().post("form-token")
    assert response == {
        "challenge_token": "opaque-challenge",
        "expires_in_seconds": 600,
        "resend_after_seconds": 60,
    }


@pytest.mark.parametrize(
    ("payload", "locale"),
    [(None, "en-US"), ({}, "en-US"), ({"language": "ja-JP"}, "ja-JP"), ({"language": "zh-Hans"}, "zh-Hans")],
)
def test_access_uses_page_locale_or_english_default(app: Flask, payload: dict[str, str] | None, locale: str) -> None:
    challenge = AccessChallenge(challenge_token="opaque-challenge", expires_in_seconds=600, resend_after_seconds=60)
    with (
        patch.object(controller, "build_email_otp_service", autospec=True) as build,
        app.test_request_context(
            "/api/form/human-input/v2/public/form-token/access-request",
            method="POST",
            json=payload,
            headers={"Accept-Language": "zh-TW, zh;q=0.9"},
        ),
    ):
        build.return_value.request_access.return_value = challenge
        controller.FormAccessRequestApi().post("form-token")

    build.assert_called_once_with(language_code=locale)


def test_access_rate_limit_preserves_error_code_and_retry_after(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:

    from services.human_input_v2.email_otp_service import EmailOtpError, OtpFailure

    def rate_limited(_self: EmailOtpService, form_token: str, *, ip_address: str | None = None) -> AccessChallenge:
        assert form_token == "form-token"
        del ip_address
        raise EmailOtpError(OtpFailure.RATE_LIMIT, 45)

    monkeypatch.setattr(EmailOtpService, "request_access", rate_limited)
    with app.test_request_context("/api/form/human-input/v2/public/form-token/access-request", method="POST"):
        with pytest.raises(BaseHTTPException) as error:
            controller.FormAccessRequestApi().post("form-token")
    assert error.value.code == 429
    assert error.value.data is not None
    assert error.value.data["code"] == "human_input_access_rate_limit_exceeded"
    assert ("Retry-After", "45") in error.value.get_headers()


def test_access_request_returns_403_app_disabled_with_no_store(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    from services.human_input_service import HUMAN_INPUT_APP_DISABLED_MESSAGE
    from services.human_input_v2.email_otp_service import EmailOtpError, OtpFailure

    def app_disabled(_self: EmailOtpService, form_token: str, *, ip_address: str | None = None) -> AccessChallenge:
        assert form_token == "form-token"
        del ip_address
        raise EmailOtpError(OtpFailure.APP_DISABLED)

    monkeypatch.setattr(EmailOtpService, "request_access", app_disabled)
    with app.test_request_context("/api/form/human-input/v2/public/form-token/access-request", method="POST"):
        with pytest.raises(BaseHTTPException) as error:
            controller.FormAccessRequestApi().post("form-token")
    assert error.value.code == 403
    assert error.value.data is not None
    assert error.value.data["code"] == "human_input_app_disabled"
    assert error.value.data["message"] == HUMAN_INPUT_APP_DISABLED_MESSAGE
    assert ("Cache-Control", "no-store") in error.value.get_headers()
