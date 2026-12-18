"""Infrastructure adapters for Web app access policy queries."""

import json
from datetime import datetime
from typing import Protocol, override

import httpx
from pydantic import AwareDatetime, StrictBool, TypeAdapter, ValidationError

from enums import WebAppAccessMode
from services.enterprise.enterprise_service import EnterpriseService, WebAppSettings
from services.errors.enterprise import EnterpriseServiceError
from services.webapp_access_query_service import WebAppAccessPolicyGateway, WebAppAccessUnavailableError

_POLICY_ERRORS = (EnterpriseServiceError, httpx.RequestError, json.JSONDecodeError, UnicodeDecodeError, ValidationError)
_permission = TypeAdapter(StrictBool)
_sso_time = TypeAdapter(AwareDatetime)


class EnterpriseWebAppAuthService(Protocol):
    def get_app_access_mode_by_id(self, app_id: str) -> WebAppSettings: ...

    def update_app_access_mode(self, app_id: str, access_mode: str) -> object: ...

    def is_user_allowed_to_access_webapp(self, user_id: str, app_id: str) -> object: ...


class EnterpriseWebAppAccessPolicyGateway(WebAppAccessPolicyGateway):
    def __init__(self, *, webapp_auth: EnterpriseWebAppAuthService) -> None:
        self._webapp_auth = webapp_auth

    @override
    def get_access_mode(self, app_id: str) -> WebAppAccessMode:
        """Return a known Enterprise mode for the selected app or report policy unavailability."""
        try:
            settings = self._webapp_auth.get_app_access_mode_by_id(app_id)
        except _POLICY_ERRORS as error:
            raise WebAppAccessUnavailableError from error
        try:
            if "access_mode" not in settings.model_fields_set:
                raise WebAppAccessUnavailableError
            return WebAppAccessMode(settings.access_mode)
        except ValueError as error:
            raise WebAppAccessUnavailableError from error

    def update_access_mode(self, app_id: str, access_mode: WebAppAccessMode) -> None:
        try:
            self._webapp_auth.update_app_access_mode(app_id, access_mode)
        except _POLICY_ERRORS as error:
            raise WebAppAccessUnavailableError from error

    def sso_updated_at(self, *, external: bool) -> datetime:
        """Return an aware timestamp comparable to the passport grant, or fail closed."""
        try:
            updated_at = (
                EnterpriseService.get_app_sso_settings_last_update_time()
                if external
                else EnterpriseService.get_workspace_sso_settings_last_update_time()
            )
            return _sso_time.validate_python(updated_at, strict=True)
        except (EnterpriseServiceError, httpx.RequestError, TypeError, ValueError):
            raise WebAppAccessUnavailableError from None

    @override
    def is_user_allowed(self, *, user_id: str, app_id: str) -> bool:
        """Accept only a boolean decision for this user and app, never a truthy substitute."""
        try:
            decision = self._webapp_auth.is_user_allowed_to_access_webapp(user_id, app_id)
            return _permission.validate_python(decision)
        except _POLICY_ERRORS as error:
            raise WebAppAccessUnavailableError from error
