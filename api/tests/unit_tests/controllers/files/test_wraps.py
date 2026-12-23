"""Tests for the Bearer file-grant decorators."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import cast

import jwt
import pytest
from flask import Flask

from controllers.files.wraps import (
    FileGrantInvalidError,
    FileGrantScopeDeniedError,
    file_grant_required,
    upload_grant_required,
)
from libs.passport import PassportService
from services.entities.file_grant_entities import FileGrantClaims, FileGrantScope, GatewayUploadGrantClaims
from services.file_grant_gateways import (
    FILE_GRANT_AUDIENCE,
    GATEWAY_UPLOAD_GRANT_AUDIENCE,
    FileGrantTokenGateway,
)
from tests.helpers.unit.file_grant_test_utils import issue_file_grant, issue_gateway_upload_grant, token_gateway

SECRET_KEY = "file-grant-test-secret-long-enough-for-hs256"
TENANT_ID = "11111111-1111-4111-8111-111111111111"
APP_ID = "22222222-2222-4222-8222-222222222222"
ENVIRONMENT_ID = "33333333-3333-4333-8333-333333333333"
SUBJECT = "AAAAJDExMTExMTExLTExMTEtNDExMS04MTExLTExMTExMTExMTExMQAAABBzZXJ2aWNlX2FwaV91c2VyAAAABWFsaWNl"


@pytest.fixture(autouse=True)
def granted_config(config_overrides: Callable[..., None]) -> None:
    config_overrides(SECRET_KEY=SECRET_KEY)


@dataclass(frozen=True, slots=True)
class _FileGrantApplicationServices:
    file_grants: FileGrantTokenGateway


@pytest.fixture(autouse=True)
def file_grant_service(granted_config: None, monkeypatch: pytest.MonkeyPatch) -> None:
    del granted_config
    gateway = token_gateway()
    monkeypatch.setattr(
        "controllers.files.wraps.application_services",
        lambda: _FileGrantApplicationServices(file_grants=gateway),
    )


@file_grant_required(FileGrantScope.UPLOAD)
def _view(grant: FileGrantClaims) -> FileGrantClaims:
    return grant


@upload_grant_required()
def _upload_view(
    grant: FileGrantClaims | GatewayUploadGrantClaims | None = None,
) -> FileGrantClaims | GatewayUploadGrantClaims:
    assert grant is not None
    return grant


def _call(app: Flask, authorization: str | None) -> FileGrantClaims:
    headers: dict[str, str] = {"Authorization": authorization} if authorization is not None else {}
    with app.test_request_context("/", method="POST", headers=headers):
        return cast(Callable[[], FileGrantClaims], _view)()


def _call_upload(app: Flask, authorization: str | None) -> FileGrantClaims | GatewayUploadGrantClaims:
    headers: dict[str, str] = {"Authorization": authorization} if authorization is not None else {}
    with app.test_request_context("/", method="POST", headers=headers):
        return _upload_view()


def _grant(*scopes: FileGrantScope, ttl_seconds: int = 600, is_anonymous: bool = False) -> str:
    token, _ = issue_file_grant(
        subject=SUBJECT,
        tenant_id=TENANT_ID,
        app_id=APP_ID,
        scopes=scopes,
        ttl_seconds=ttl_seconds,
        is_anonymous=is_anonymous,
    )
    return token


def test_valid_grant_is_injected_into_the_view(app: Flask) -> None:
    claims = _call(app, f"Bearer {_grant(FileGrantScope.UPLOAD, FileGrantScope.RESOLVE, is_anonymous=True)}")

    assert claims.subject == SUBJECT
    assert claims.is_anonymous is True
    assert claims.tenant_id == TENANT_ID
    assert claims.app_id == APP_ID
    assert claims.scopes == [FileGrantScope.UPLOAD, FileGrantScope.RESOLVE]


def test_gateway_upload_grant_is_accepted_by_upload_view_only(app: Flask) -> None:
    token, _ = issue_gateway_upload_grant(tenant_id=TENANT_ID, app_id=APP_ID, environment_id=ENVIRONMENT_ID)

    claims = _call_upload(app, f"Bearer {token}")
    assert isinstance(claims, GatewayUploadGrantClaims)
    assert claims.tenant_id == TENANT_ID
    assert claims.app_id == APP_ID
    assert claims.environment_id == ENVIRONMENT_ID
    assert claims.scopes == [FileGrantScope.UPLOAD]

    with pytest.raises(FileGrantInvalidError):
        _call(app, f"Bearer {token}")


def test_gateway_upload_grant_without_upload_scope_is_denied(app: Flask) -> None:
    token, _ = issue_gateway_upload_grant(
        tenant_id=TENANT_ID,
        app_id=APP_ID,
        environment_id=ENVIRONMENT_ID,
        scopes=(FileGrantScope.RESOLVE,),
    )
    with pytest.raises(FileGrantScopeDeniedError):
        _call_upload(app, f"Bearer {token}")


def test_mixed_gateway_and_subject_audience_is_not_accepted(app: Flask) -> None:
    token = jwt.encode(
        {
            "aud": [FILE_GRANT_AUDIENCE, GATEWAY_UPLOAD_GRANT_AUDIENCE],
            "exp": int(time.time()) + 600,
            "tenant_id": TENANT_ID,
            "app_id": APP_ID,
            "environment_id": ENVIRONMENT_ID,
            "subject": SUBJECT,
            "scopes": ["upload"],
        },
        SECRET_KEY,
        algorithm="HS256",
    )
    with pytest.raises(FileGrantInvalidError):
        _call(app, f"Bearer {token}")
    with pytest.raises(FileGrantInvalidError):
        _call_upload(app, f"Bearer {token}")


def test_missing_authorization_is_rejected(app: Flask) -> None:
    with pytest.raises(FileGrantInvalidError):
        _call(app, None)


def test_non_bearer_authorization_is_rejected(app: Flask) -> None:
    with pytest.raises(FileGrantInvalidError):
        _call(app, f"Basic {_grant(FileGrantScope.UPLOAD)}")


def test_webapp_passport_cannot_be_replayed_as_a_grant(app: Flask) -> None:
    """The passport is signed with the same key, so only ``aud`` separates them."""

    passport = PassportService().issue(
        {
            "iss": "SELF_HOSTED",
            "sub": "Web API Passport",
            "app_id": APP_ID,
            "end_user_id": "55555555-5555-4555-8555-555555555555",
            "exp": int(time.time()) + 600,
        }
    )

    with pytest.raises(FileGrantInvalidError):
        _call(app, f"Bearer {passport}")


def test_legacy_sub_grant_without_subject_is_rejected(app: Flask) -> None:
    """Single new format only: legacy ``sub`` grants are no longer accepted."""
    legacy = jwt.encode(
        {
            "aud": FILE_GRANT_AUDIENCE,
            "sub": "55555555-5555-4555-8555-555555555555",
            "tenant_id": TENANT_ID,
            "app_id": APP_ID,
            "scopes": ["upload"],
            "exp": int(time.time()) + 600,
        },
        SECRET_KEY,
        algorithm="HS256",
    )

    with pytest.raises(FileGrantInvalidError):
        _call(app, f"Bearer {legacy}")


def test_content_token_audience_is_not_accepted_as_a_grant(app: Flask) -> None:
    content_token = jwt.encode(
        {
            "aud": "dify-files-content",
            "kind": "upload",
            "file_id": "66666666-6666-4666-8666-666666666666",
            "exp": int(time.time()) + 600,
        },
        SECRET_KEY,
        algorithm="HS256",
    )

    with pytest.raises(FileGrantInvalidError):
        _call(app, f"Bearer {content_token}")


def test_expired_grant_is_rejected(app: Flask) -> None:
    with pytest.raises(FileGrantInvalidError):
        _call(app, f"Bearer {_grant(FileGrantScope.UPLOAD, ttl_seconds=-1)}")


def test_wrong_scope_is_rejected(app: Flask) -> None:
    with pytest.raises(FileGrantScopeDeniedError):
        _call(app, f"Bearer {_grant(FileGrantScope.RESOLVE)}")


def test_grant_missing_exp_is_rejected(app: Flask) -> None:
    token = jwt.encode(
        {
            "aud": FILE_GRANT_AUDIENCE,
            "subject": SUBJECT,
            "tenant_id": TENANT_ID,
            "app_id": APP_ID,
            "scopes": ["upload"],
        },
        SECRET_KEY,
        algorithm="HS256",
    )

    with pytest.raises(FileGrantInvalidError):
        _call(app, f"Bearer {token}")


def test_gateway_grant_missing_environment_id_is_rejected(app: Flask) -> None:
    token = jwt.encode(
        {
            "aud": GATEWAY_UPLOAD_GRANT_AUDIENCE,
            "tenant_id": TENANT_ID,
            "app_id": APP_ID,
            "scopes": ["upload"],
            "exp": int(time.time()) + 60,
        },
        SECRET_KEY,
        algorithm="HS256",
    )

    with pytest.raises(FileGrantInvalidError):
        _call_upload(app, f"Bearer {token}")
