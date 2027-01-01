"""Unit tests for controllers.web.human_input_form endpoints."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO
from uuid import uuid4

import pytest
from flask import Flask
from sqlalchemy.orm import Session
from werkzeug.exceptions import Forbidden

import controllers.web.human_input_file_upload as upload_module
import controllers.web.human_input_form as human_input_module
from controllers.common.errors import NotFoundError
from controllers.web.human_input_file_upload import HumanInputFileUploadApi, _validate_context
from models import Tenant
from models.account import TenantStatus
from models.enums import CustomizeTokenStrategy
from models.human_input import RecipientType
from models.model import App, AppMode, IconType, Site, UploadFile
from services.human_input_file_upload_service import HumanInputUploadContext, HumanInputUploadToken
from services.human_input_service import FormExpiredError
from services.remote_file_service import RemoteFileUploadResult
from tests.helpers.unit.controllers.error_body import raised_error
from tests.helpers.unit.model_factories import make_account

HumanInputFormApi = human_input_module.HumanInputFormApi
HumanInputFormUploadTokenApi = human_input_module.HumanInputFormUploadTokenApi


@pytest.fixture
def database_session(sqlite_session: Session) -> Session:
    """Return the shared SQLite session bound to core.db.session_factory."""

    return sqlite_session


def _persist_app_site(session: Session, *, include_site: bool = True) -> tuple[Tenant, App, Site | None]:
    tenant = Tenant(name="Tenant", plan="basic")
    tenant.custom_config_dict = {"remove_webapp_brand": True, "replace_webapp_logo": None}
    app_model = App(
        id=str(uuid4()),
        tenant_id=tenant.id,
        name="Human Input App",
        mode=AppMode.CHAT,
        icon_type=IconType.EMOJI,
        icon="robot",
        icon_background="#fff",
        enable_site=True,
        enable_api=False,
    )
    site = None
    models: list[object] = [tenant, app_model]
    if include_site:
        site = Site(
            app_id=app_model.id,
            title="My Site",
            default_language="en",
            customize_token_strategy=CustomizeTokenStrategy.UUID,
            icon_type=IconType.EMOJI,
            icon="robot",
            icon_background="#fff",
            description="desc",
            input_placeholder="Ask the app",
            chat_color_theme="light",
            chat_color_theme_inverted=False,
            custom_disclaimer="",
            prompt_public=False,
            show_workflow_steps=True,
            use_icon_as_answer_icon=False,
        )
        models.append(site)
    session.add_all(models)
    session.commit()
    return tenant, app_model, site


# The form page (GET), the submit (POST), and the upload-token endpoint must give
# the same answer for one token. Each case below makes the form app unavailable.
_UNAVAILABLE_APP_CASES = [
    pytest.param("archived", Forbidden, id="workspace-archived"),
    pytest.param("site_missing", Forbidden, id="site-missing"),
    pytest.param("app_deleted", NotFoundError, id="app-deleted"),
    pytest.param("other_tenant", NotFoundError, id="app-in-other-workspace"),
]


class _FormRef:
    """The stored form fields that the web form endpoints read."""

    def __init__(
        self,
        *,
        app_id: str,
        tenant_id: str,
        recipient_type: RecipientType = RecipientType.STANDALONE_WEB_APP,
    ) -> None:
        self.id = "form-1"
        self.app_id = app_id
        self.tenant_id = tenant_id
        self.recipient_type = recipient_type
        self.expiration_time = datetime(2099, 1, 1, tzinfo=UTC)


class _FormService:
    """A form service that returns one form and records what the endpoint did with it."""

    def __init__(self, form: _FormRef | None, *, active_error: Exception | None = None) -> None:
        self.form = form
        self.active_error = active_error
        self.resolved_inputs = 0
        self.submissions: list[dict[str, object]] = []

    def get_form_by_token(self, _form_token: str) -> _FormRef | None:
        return self.form

    def ensure_form_active(self, _form: _FormRef) -> None:
        if self.active_error is not None:
            raise self.active_error

    def resolve_form_inputs(self, _form: _FormRef) -> list[object]:
        self.resolved_inputs += 1
        return []

    def submit_form_by_token(self, **kwargs: object) -> None:
        self.submissions.append(kwargs)


class _UploadTokens:
    """An upload service that records each upload token request."""

    def __init__(self) -> None:
        self.issued: list[str] = []

    def issue_upload_token(self, form_token: str) -> None:
        self.issued.append(form_token)


@dataclass
class _ApplicationServices:
    human_input_file_uploads: _UploadTokens


class _OpenRateLimiter:
    def is_rate_limited(self, _ip_address: str) -> bool:
        return False

    def increment_rate_limit(self, _ip_address: str) -> None:
        return None


def _unavailable_form(session: Session, case: str) -> _FormRef:
    tenant, app_model, _ = _persist_app_site(session, include_site=case != "site_missing")
    app_id = app_model.id
    tenant_id = app_model.tenant_id
    if case == "archived":
        tenant.status = TenantStatus.ARCHIVE
        session.commit()
    elif case == "app_deleted":
        app_id = str(uuid4())
    elif case == "other_tenant":
        tenant_id = str(uuid4())
    return _FormRef(app_id=app_id, tenant_id=tenant_id)


def _allow_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("_FORM_ACCESS_RATE_LIMITER", "_FORM_SUBMIT_RATE_LIMITER", "_FORM_UPLOAD_TOKEN_RATE_LIMITER"):
        monkeypatch.setattr(human_input_module, name, _OpenRateLimiter())
    monkeypatch.setattr(human_input_module, "extract_remote_ip", lambda req: "203.0.113.10")


def _patch_form_service(monkeypatch: pytest.MonkeyPatch, service: _FormService) -> _FormService:
    monkeypatch.setattr(human_input_module, "HumanInputService", lambda engine: service)
    return service


def _patch_upload_tokens(monkeypatch: pytest.MonkeyPatch) -> _UploadTokens:
    uploads = _UploadTokens()
    monkeypatch.setattr(human_input_module, "application_services", lambda: _ApplicationServices(uploads))
    return uploads


def _submit(app: Flask) -> None:
    with app.test_request_context(
        "/api/form/human_input/token-1",
        method="POST",
        json={"inputs": {}, "action": "approve"},
    ):
        HumanInputFormApi().post("token-1")


def _get(app: Flask) -> None:
    with app.test_request_context("/api/form/human_input/token-1", method="GET"):
        HumanInputFormApi().get("token-1")


def _issue_upload_token(app: Flask) -> None:
    with app.test_request_context("/api/form/human_input/token-1/upload-token", method="POST"):
        HumanInputFormUploadTokenApi().post("token-1")


class _ArchiveCheckUploads:
    """An upload service that issues and accepts one token, and counts the uploads that reach it."""

    def __init__(self, context: HumanInputUploadContext) -> None:
        self.context = context
        self.issued: list[str] = []
        self.validations = 0
        self.uploads = 0

    def issue_upload_token(self, form_token: str) -> HumanInputUploadToken:
        self.issued.append(form_token)
        return HumanInputUploadToken(upload_token="hitl_upload_token-1", expires_at=datetime(2099, 1, 1, tzinfo=UTC))

    def validate_upload_token(self, _upload_token: str) -> HumanInputUploadContext:
        self.validations += 1
        return self.context

    def upload_local_file(self, **_: object) -> UploadFile:
        self.uploads += 1
        raise AssertionError("upload must not run after the form app check failed")

    def upload_remote_file(self, **_: object) -> RemoteFileUploadResult:
        self.uploads += 1
        raise AssertionError("upload must not run after the form app check failed")


@dataclass
class _ArchiveCheckApplicationServices:
    human_input_file_uploads: _ArchiveCheckUploads


def test_upload_token_issued_before_archive_is_rejected_after(
    monkeypatch: pytest.MonkeyPatch, app: Flask, database_session: Session
) -> None:
    tenant, app_model, _ = _persist_app_site(database_session)
    uploads = _ArchiveCheckUploads(
        HumanInputUploadContext(
            tenant_id=tenant.id,
            app_id=app_model.id,
            form_id="form-1",
            recipient_id="recipient-1",
            upload_token_id="token-row-1",
            owner=make_account(account_id="owner-1"),
        )
    )
    services = _ArchiveCheckApplicationServices(uploads)
    monkeypatch.setattr(human_input_module, "application_services", lambda: services)
    monkeypatch.setattr(upload_module, "application_services", lambda: services)
    _allow_requests(monkeypatch)
    _patch_form_service(monkeypatch, _FormService(_FormRef(app_id=app_model.id, tenant_id=tenant.id)))

    with app.test_request_context("/api/form/human_input/form-token-1/upload-token", method="POST"):
        issued, status = HumanInputFormUploadTokenApi().post("form-token-1")

    assert status == 200
    assert issued["upload_token"] == "hitl_upload_token-1"
    assert uploads.issued == ["form-token-1"]
    with app.test_request_context("/api/human-input-forms/files", method="POST"):
        assert _validate_context(uploads, issued["upload_token"]) is uploads.context

    tenant.status = TenantStatus.ARCHIVE
    database_session.commit()

    with app.test_request_context(
        "/api/human-input-forms/files",
        method="POST",
        headers={"Authorization": f"Bearer {issued['upload_token']}"},
        data={"file": (BytesIO(b"content"), "sample.txt")},
        content_type="multipart/form-data",
    ):
        body, status = raised_error(HumanInputFileUploadApi().post)

    assert status == 403
    assert body["code"] == "invalid_upload_token"
    assert uploads.validations == 2
    assert uploads.uploads == 0


@pytest.mark.parametrize(("case", "expected_error"), _UNAVAILABLE_APP_CASES)
def test_get_form_rejects_unavailable_app(
    monkeypatch: pytest.MonkeyPatch, app: Flask, database_session: Session, case: str, expected_error: type
) -> None:
    _allow_requests(monkeypatch)
    service = _patch_form_service(monkeypatch, _FormService(_unavailable_form(database_session, case)))

    with pytest.raises(expected_error):
        _get(app)

    assert service.resolved_inputs == 0


@pytest.mark.parametrize(("case", "expected_error"), _UNAVAILABLE_APP_CASES)
def test_submit_form_rejects_unavailable_app(
    monkeypatch: pytest.MonkeyPatch, app: Flask, database_session: Session, case: str, expected_error: type
) -> None:
    _allow_requests(monkeypatch)
    service = _patch_form_service(monkeypatch, _FormService(_unavailable_form(database_session, case)))

    with pytest.raises(expected_error):
        _submit(app)

    # The form must stay waiting, so the workflow run does not resume.
    assert service.submissions == []


@pytest.mark.parametrize(("case", "expected_error"), _UNAVAILABLE_APP_CASES)
def test_upload_token_rejects_unavailable_app(
    monkeypatch: pytest.MonkeyPatch, app: Flask, database_session: Session, case: str, expected_error: type
) -> None:
    _allow_requests(monkeypatch)
    _patch_form_service(monkeypatch, _FormService(_unavailable_form(database_session, case)))
    uploads = _patch_upload_tokens(monkeypatch)

    with pytest.raises(expected_error):
        _issue_upload_token(app)

    assert uploads.issued == []


@pytest.mark.parametrize("call", [_get, _submit, _issue_upload_token], ids=["get", "submit", "upload-token"])
def test_expired_form_reports_expired_before_app_checks(
    monkeypatch: pytest.MonkeyPatch, app: Flask, database_session: Session, call: Callable[[Flask], None]
) -> None:
    # An expired form in an archived workspace returns 412 from every endpoint,
    # the same as the form page did before this check was shared.
    _allow_requests(monkeypatch)
    service = _patch_form_service(
        monkeypatch,
        _FormService(_unavailable_form(database_session, "archived"), active_error=FormExpiredError("form-1")),
    )
    uploads = _patch_upload_tokens(monkeypatch)

    with pytest.raises(FormExpiredError):
        call(app)

    assert service.submissions == []
    assert uploads.issued == []


@pytest.mark.parametrize("call", [_get, _submit, _issue_upload_token], ids=["get", "submit", "upload-token"])
def test_public_endpoints_return_not_found_for_unknown_token(
    monkeypatch: pytest.MonkeyPatch, app: Flask, database_session: Session, call: Callable[[Flask], None]
) -> None:
    _allow_requests(monkeypatch)
    _patch_form_service(monkeypatch, _FormService(None))
    uploads = _patch_upload_tokens(monkeypatch)

    with pytest.raises(NotFoundError):
        call(app)

    assert uploads.issued == []
