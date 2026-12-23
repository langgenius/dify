"""Reads and writes shared by the per-mode app-settings routes. Agent apps get their own
builders: their cards add the bound agent's role and whether a published version can serve."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import asdict, replace
from enum import StrEnum
from typing import Any, Final, cast

from flask import request
from pydantic import BaseModel
from werkzeug.exceptions import Forbidden, NotFound

from configs import dify_config
from controllers.openapi._errors import (
    WebAppAccessUnavailable,
    WebAppPublicAccessDisabled,
)
from controllers.openapi._models import (
    AgentAppInfo,
    AgentAppInfoPatch,
    AgentServiceApi,
    AgentWebApp,
    WebAppAccess,
    WebAppAccessGroup,
    WebAppAccessMember,
    WebAppAccessPayload,
    WebAppAccessResult,
    WebAppToken,
)
from controllers.openapi.auth.context import Context
from enums import WebAppAccessMode
from extensions.ext_application_services import application_services
from models import AppMode
from services.agent.agent_app_contracts import AgentAppAccessNotReadyError, AgentAppNameConflictError
from services.agent.errors import AgentAccessNotReadyError, AgentNameConflictError
from services.app.run_access import AppTarget
from services.app.webapp_access_settings import (
    PublicWebAppAccessDisabledError,
    WebAppAccessChange,
    WebAppAccessSettingsRefusedError,
)
from services.app_site_service import AppSiteAppNotFoundError, AppSiteChanges, AppSiteNotFoundError
from services.entities.app_entities import AppFieldChanges, AppRecord
from services.errors.app import ConsoleAppNotFoundError
from services.webapp_access_query_service import WebAppAccessUnavailableError

REGULAR_MODES: Final = (
    AppMode.WORKFLOW,
    AppMode.ADVANCED_CHAT,
    AppMode.CHAT,
    AppMode.AGENT_CHAT,
    AppMode.COMPLETION,
)

_ACCESS_REFUSED: Final = "You may not read or change who opens this app."


class WebAppPath(StrEnum):
    """The web app's URL segment and the app modes served under it, as the console builds the share link."""

    modes: frozenset[AppMode]

    CHAT = "chat", (AppMode.CHAT, AppMode.ADVANCED_CHAT, AppMode.AGENT_CHAT)
    COMPLETION = "completion", (AppMode.COMPLETION,)
    WORKFLOW = "workflow", (AppMode.WORKFLOW,)
    AGENT = "agent", (AppMode.AGENT,)

    def __new__(cls, segment: str, modes: tuple[AppMode, ...]) -> WebAppPath:
        member = str.__new__(cls, segment)
        member._value_ = segment
        member.modes = frozenset(modes)
        return member

    @classmethod
    def of(cls, mode: str) -> WebAppPath:
        for path in cls:
            if mode in path.modes:
                return path
        raise ValueError(f"No web app path for app mode {mode!r}")

    def url(self, base_url: str, code: str | None) -> str | None:
        return f"{base_url}/{self}/{code}" if code else None


def app_base_url() -> str:
    return dify_config.APP_WEB_URL or request.url_root.rstrip("/")


def app_info[T: BaseModel](ctx: Context, model: type[T]) -> T:
    return model.model_validate(asdict(application_services().apps.console.get(ctx.request_context, ctx.app.id)))


def update_app_info[T: BaseModel](ctx: Context, patch: BaseModel, model: type[T]) -> T:
    return model.model_validate(asdict(_update_app_info(ctx, patch.model_dump(exclude_unset=True, exclude_none=True))))


def _stored_role(ctx: Context) -> str | None:
    return application_services().apps.console.agent_role(ctx.request_context, ctx.app.id)


def _agent_app_info(record: AppRecord, role: str | None) -> AgentAppInfo:
    return AgentAppInfo.model_validate({**asdict(record), "role": role})


def agent_app_info(ctx: Context) -> AgentAppInfo:
    record = application_services().apps.console.get(ctx.request_context, ctx.app.id)
    return _agent_app_info(record, _stored_role(ctx))


def update_agent_app_info(ctx: Context, patch: AgentAppInfoPatch) -> AgentAppInfo:
    record = _update_app_info(ctx, patch.model_dump(exclude_unset=True, exclude_none=True))
    return _agent_app_info(record, _stored_role(ctx))


def _update_app_info(ctx: Context, changes: dict[str, Any]) -> AppRecord:
    try:
        return application_services().apps.console.update_fields(
            ctx.request_context, ctx.app.id, cast(AppFieldChanges, changes)
        )
    except AgentAppNameConflictError as error:
        raise AgentNameConflictError from error


def _access_ready(ctx: Context) -> bool:
    return application_services().apps.console.access_ready(ctx.request_context, ctx.app.id)


def _service_api(ctx: Context, enabled: bool) -> dict[str, Any]:
    return {"enabled": enabled, "base_url": ctx.app.api_base_url}


def service_api[T: BaseModel](ctx: Context, model: type[T]) -> T:
    return model.model_validate(_service_api(ctx, ctx.app.enable_api))


def update_service_api[T: BaseModel](ctx: Context, enabled: bool, model: type[T]) -> T:
    record = application_services().apps.console.set_api_enabled(ctx.request_context, ctx.app.id, enabled)
    return model.model_validate(_service_api(ctx, record.enable_api))


def _agent_service_api(ctx: Context, enabled: bool) -> AgentServiceApi:
    ready = _access_ready(ctx)
    return AgentServiceApi(
        **_service_api(ctx, enabled and ready),
        access_ready=ready,
        api_rpm=ctx.app.api_rpm or 0,
        api_rph=ctx.app.api_rph or 0,
    )


def agent_service_api(ctx: Context) -> AgentServiceApi:
    return _agent_service_api(ctx, ctx.app.enable_api)


def update_agent_service_api(ctx: Context, enabled: bool) -> AgentServiceApi:
    try:
        record = application_services().apps.console.set_api_enabled(ctx.request_context, ctx.app.id, enabled)
    except AgentAppAccessNotReadyError as error:
        raise AgentAccessNotReadyError from error
    return _agent_service_api(ctx, record.enable_api)


def _webapp(ctx: Context) -> dict[str, Any]:
    app = application_services().apps.console.get(ctx.request_context, ctx.app.id)
    site = app.site or {}
    base_url = app_base_url()
    return {
        **site,
        "enabled": app.enable_site,
        "access_token": site.get("code"),
        "app_base_url": base_url,
        "url": WebAppPath.of(ctx.app.mode).url(base_url, site.get("code")),
    }


def webapp[T: BaseModel](ctx: Context, model: type[T]) -> T:
    return model.model_validate(_webapp(ctx))


def agent_webapp(ctx: Context) -> AgentWebApp:
    data = _webapp(ctx)
    ready = _access_ready(ctx)
    return AgentWebApp.model_validate({**data, "enabled": data["enabled"] and ready, "access_ready": ready})


def _update_site(ctx: Context, patch: BaseModel) -> None:
    changes = patch.model_dump(exclude_unset=True, exclude_none=True)
    enabled = changes.pop("enabled", None)
    try:
        if changes:
            application_services().app_sites.update(ctx.request_context, ctx.app.id, AppSiteChanges(**changes))
    except (AppSiteNotFoundError, AppSiteAppNotFoundError) as error:
        raise NotFound(str(error)) from error
    if enabled is not None:
        try:
            application_services().apps.console.set_site_enabled(ctx.request_context, ctx.app.id, enabled)
        except AgentAppAccessNotReadyError as error:
            raise AgentAccessNotReadyError from error


def update_webapp[T: BaseModel](ctx: Context, patch: BaseModel, model: type[T]) -> T:
    _update_site(ctx, patch)
    return webapp(ctx, model)


def update_agent_webapp(ctx: Context, patch: BaseModel) -> AgentWebApp:
    _update_site(ctx, patch)
    return agent_webapp(ctx)


def reset_webapp(ctx: Context) -> WebAppToken:
    try:
        site = application_services().app_sites.reset_access_token(ctx.request_context, ctx.app.id)
    except (AppSiteNotFoundError, AppSiteAppNotFoundError) as error:
        raise NotFound(str(error)) from error
    base_url = app_base_url()
    return WebAppToken(
        access_token=site.code, app_base_url=base_url, url=WebAppPath.of(ctx.app.mode).url(base_url, site.code)
    )


def _member_and_app(ctx: Context) -> tuple[str, AppTarget]:
    return ctx.request_context.account_id, AppTarget(workspace_id=str(ctx.workspace.id), app_id=ctx.app.id)


@contextmanager
def _access_errors() -> Generator[None]:
    try:
        yield
    except ConsoleAppNotFoundError as error:
        raise NotFound(str(error)) from error
    except WebAppAccessSettingsRefusedError as error:
        raise Forbidden(_ACCESS_REFUSED) from error
    except PublicWebAppAccessDisabledError as error:
        raise WebAppPublicAccessDisabled() from error
    except WebAppAccessUnavailableError as error:
        raise WebAppAccessUnavailable() from error


def webapp_access(ctx: Context) -> WebAppAccess:
    access = application_services().apps.webapp_access_settings
    with _access_errors():
        mode = access.get_mode(*_member_and_app(ctx))
        if mode is not WebAppAccessMode.PRIVATE:
            return WebAppAccess(access_mode=mode)
        allowed = access.get_allowed_subjects(*_member_and_app(ctx))
    return WebAppAccess(
        access_mode=mode,
        members=[WebAppAccessMember.model_validate(member) for member in allowed.members],
        groups=[WebAppAccessGroup.model_validate(group) for group in allowed.groups],
    )


def update_webapp_access(ctx: Context, body: WebAppAccessPayload) -> WebAppAccessResult:
    """A private save replaces both lists, so the groups, and members not sent, are saved again as they are."""
    access = application_services().apps.webapp_access_settings
    change = WebAppAccessChange(mode=body.access_mode)
    with _access_errors():
        if body.access_mode is WebAppAccessMode.PRIVATE:
            allowed = access.get_allowed_subjects(*_member_and_app(ctx))
            kept = [member.id for member in allowed.members]
            change = replace(
                change,
                group_ids=[group.id for group in allowed.groups],
                member_ids=kept if body.member_ids is None else body.member_ids,
            )
        access.update(*_member_and_app(ctx), change)
    return WebAppAccessResult(access_mode=body.access_mode)
