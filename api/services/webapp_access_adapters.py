"""Infrastructure adapters for Web app access policy queries."""

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Protocol, override

import httpx
from pydantic import AwareDatetime, BaseModel, Field, StrictBool, TypeAdapter, ValidationError

from enums import WebAppAccessMode
from services.app.webapp_access_settings import (
    AllowedGroup,
    AllowedMember,
    AllowedSubjects,
    WebAppAccessChange,
    WebAppAccessStore,
)
from services.enterprise.enterprise_service import EnterpriseService, WebAppSettings
from services.errors.enterprise import EnterpriseServiceError
from services.webapp_access_query_service import WebAppAccessPolicyGateway, WebAppAccessUnavailableError

_POLICY_ERRORS = (EnterpriseServiceError, httpx.RequestError, json.JSONDecodeError, UnicodeDecodeError, ValidationError)
_permission = TypeAdapter(StrictBool)
_sso_time = TypeAdapter(AwareDatetime)


class _Group(BaseModel):
    id: str
    name: str
    size: int = Field(alias="groupSize")


class _Member(BaseModel):
    id: str
    name: str
    email: str
    avatar: str


class _AllowedSubjects(BaseModel):
    """The enterprise server's JSON for an app's allowed groups and members."""

    groups: list[_Group]
    members: list[_Member]


class EnterpriseWebAppAuthService(Protocol):
    def get_app_access_mode_by_id(self, app_id: str) -> WebAppSettings: ...

    def get_app_allowed_subjects(self, app_id: str) -> object: ...

    def update_app_access_mode(
        self, app_id: str, access_mode: str, *, group_ids: Sequence[str], member_ids: Sequence[str]
    ) -> None: ...

    def is_user_allowed_to_access_webapp(self, user_id: str, app_id: str) -> object: ...


class EnterpriseWebAppAccessPolicyGateway(WebAppAccessPolicyGateway, WebAppAccessStore):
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

    @override
    def get_allowed_subjects(self, app_id: str) -> AllowedSubjects:
        try:
            subjects = _AllowedSubjects.model_validate(self._webapp_auth.get_app_allowed_subjects(app_id))
        except _POLICY_ERRORS as error:
            raise WebAppAccessUnavailableError from error
        return AllowedSubjects(
            groups=[AllowedGroup(id=group.id, name=group.name, size=group.size) for group in subjects.groups],
            members=[
                AllowedMember(id=member.id, name=member.name, email=member.email, avatar=member.avatar)
                for member in subjects.members
            ],
        )

    @override
    def update_access(self, app_id: str, change: WebAppAccessChange) -> None:
        try:
            self._webapp_auth.update_app_access_mode(
                app_id, change.mode, group_ids=change.group_ids, member_ids=change.member_ids
            )
        except _POLICY_ERRORS as error:
            raise WebAppAccessUnavailableError from error

    @override
    def is_user_allowed(self, *, user_id: str, app_id: str) -> bool:
        """Accept only a boolean decision for this user and app, never a truthy substitute."""
        try:
            decision = self._webapp_auth.is_user_allowed_to_access_webapp(user_id, app_id)
            return _permission.validate_python(decision)
        except _POLICY_ERRORS as error:
            raise WebAppAccessUnavailableError from error

    @override
    def sso_updated_at(self, *, external: bool) -> datetime:
        """Return when the SSO settings last changed as an aware time, or fail closed."""
        try:
            updated_at = (
                EnterpriseService.get_app_sso_settings_last_update_time()
                if external
                else EnterpriseService.get_workspace_sso_settings_last_update_time()
            )
            return _sso_time.validate_python(updated_at, strict=True)
        except (EnterpriseServiceError, httpx.RequestError, TypeError, ValueError) as error:
            raise WebAppAccessUnavailableError from error
