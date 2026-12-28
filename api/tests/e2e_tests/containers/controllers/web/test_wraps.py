"""Testcontainers integration tests for controllers.web.wraps — JWT auth decorator and validation helpers."""

from __future__ import annotations

from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from flask import Flask
from sqlalchemy.orm import Session
from werkzeug.exceptions import NotFound, Unauthorized

from controllers.web.error import WebAppNotFoundError
from controllers.web.wraps import (
    decode_jwt_token,
)
from models.enums import EndUserType

pytestmark = pytest.mark.usefixtures("db_session_with_containers")


class TestDecodeJwtToken:
    @pytest.fixture
    def app(self, flask_app_with_containers: Flask):
        return flask_app_with_containers

    def _create_app_site_enduser(self, db_session: Session, *, enable_site: bool = True):
        from models.model import App, AppMode, AppModelConfig, CustomizeTokenStrategy, EndUser, Site

        tenant_id = str(uuid4())
        app_model = App(
            tenant_id=tenant_id,
            mode=AppMode.CHAT,
            name="test-app",
            enable_site=enable_site,
            enable_api=True,
        )
        db_session.add(app_model)
        db_session.commit()
        db_session.expire_all()

        # The happy-path fixture represents a published public App.
        config = AppModelConfig(app_id=app_model.id)
        db_session.add(config)
        db_session.flush()
        app_model.app_model_config_id = config.id
        db_session.commit()

        site = Site(
            app_id=app_model.id,
            title="test-site",
            default_language="en-US",
            customize_token_strategy=CustomizeTokenStrategy.NOT_ALLOW,
            code="code1",
        )
        db_session.add(site)
        db_session.commit()
        db_session.expire_all()

        end_user = EndUser(
            tenant_id=tenant_id,
            app_id=app_model.id,
            type=EndUserType.BROWSER,
            session_id="sess-1",
        )
        db_session.add(end_user)
        db_session.commit()
        db_session.expire_all()

        return app_model, site, end_user

    @patch("libs.passport.PassportService.verify")
    @patch("controllers.web.wraps.extract_webapp_passport")
    def test_happy_path(
        self,
        mock_extract: MagicMock,
        verify: MagicMock,
        app: Flask,
        db_session_with_containers: Session,
    ) -> None:
        app_model, site, end_user = self._create_app_site_enduser(db_session_with_containers)

        mock_extract.return_value = "jwt-token"
        verify.return_value = {
            "sub": "Web API Passport",
            "app_code": site.code,
            "app_id": app_model.id,
            "end_user_id": end_user.id,
        }

        with app.test_request_context("/", headers={"X-App-Code": site.code}):
            result_app, result_user = decode_jwt_token()

        assert result_app.id == app_model.id
        assert result_user.id == end_user.id

    @patch("controllers.web.wraps.extract_webapp_passport")
    def test_missing_token_raises_unauthorized(self, mock_extract: MagicMock, app) -> None:
        mock_extract.return_value = None

        with app.test_request_context("/", headers={"X-App-Code": "code1"}):
            with pytest.raises(Unauthorized):
                decode_jwt_token()

    @patch("libs.passport.PassportService.verify")
    @patch("controllers.web.wraps.extract_webapp_passport")
    def test_missing_app_raises_not_found(
        self,
        mock_extract: MagicMock,
        verify: MagicMock,
        app: Flask,
    ) -> None:
        non_existent_id = str(uuid4())
        mock_extract.return_value = "jwt-token"
        verify.return_value = {
            "sub": "Web API Passport",
            "app_code": "code1",
            "app_id": non_existent_id,
            "end_user_id": str(uuid4()),
        }

        with app.test_request_context("/", headers={"X-App-Code": "code1"}):
            with pytest.raises(WebAppNotFoundError):
                decode_jwt_token()

    @patch("libs.passport.PassportService.verify")
    @patch("controllers.web.wraps.extract_webapp_passport")
    def test_disabled_site_raises_app_not_found(
        self,
        mock_extract: MagicMock,
        verify: MagicMock,
        app: Flask,
        db_session_with_containers: Session,
    ) -> None:
        app_model, site, end_user = self._create_app_site_enduser(db_session_with_containers, enable_site=False)

        mock_extract.return_value = "jwt-token"
        verify.return_value = {
            "sub": "Web API Passport",
            "app_code": site.code,
            "app_id": app_model.id,
            "end_user_id": end_user.id,
        }

        with app.test_request_context("/", headers={"X-App-Code": site.code}):
            with pytest.raises(WebAppNotFoundError):
                decode_jwt_token()

    @patch("libs.passport.PassportService.verify")
    @patch("controllers.web.wraps.extract_webapp_passport")
    def test_missing_end_user_raises_not_found(
        self,
        mock_extract: MagicMock,
        verify: MagicMock,
        app: Flask,
        db_session_with_containers: Session,
    ) -> None:
        app_model, site, _ = self._create_app_site_enduser(db_session_with_containers)
        non_existent_eu = str(uuid4())

        mock_extract.return_value = "jwt-token"
        verify.return_value = {
            "sub": "Web API Passport",
            "app_code": site.code,
            "app_id": app_model.id,
            "end_user_id": non_existent_eu,
        }

        with app.test_request_context("/", headers={"X-App-Code": site.code}):
            with pytest.raises(NotFound):
                decode_jwt_token()

    @patch("libs.passport.PassportService.verify")
    @patch("controllers.web.wraps.extract_webapp_passport")
    def test_user_id_mismatch_raises_unauthorized(
        self,
        mock_extract: MagicMock,
        verify: MagicMock,
        app: Flask,
        db_session_with_containers: Session,
    ) -> None:
        app_model, site, end_user = self._create_app_site_enduser(db_session_with_containers)

        mock_extract.return_value = "jwt-token"
        verify.return_value = {
            "sub": "Web API Passport",
            "app_code": site.code,
            "app_id": app_model.id,
            "end_user_id": end_user.id,
        }

        with app.test_request_context("/", headers={"X-App-Code": site.code}):
            with pytest.raises(Unauthorized, match="expired"):
                decode_jwt_token(user_id="different-user")
