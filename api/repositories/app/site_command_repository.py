"""SQLAlchemy persistence adapter for Console app site management."""

from dataclasses import asdict
from typing import override

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from libs.datetime_utils import naive_utc_now
from models.model import App, IconType, Site
from repositories.app.console_visibility import resolve_console_app
from repositories.file.upload_file_repository import lock_and_validate_owned_upload_files_in_session
from services.app_site_service import (
    AppSiteAppNotFoundError,
    AppSiteChanges,
    AppSiteCommandResult,
    AppSiteNotFoundError,
    AppSiteStore,
)


class AppSiteCommandRepository(AppSiteStore):
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def update_site(
        self,
        *,
        workspace_id: str,
        app_id: str,
        actor_id: str,
        changes: AppSiteChanges,
    ) -> AppSiteCommandResult:
        with self._session_factory.begin() as session:
            site = self._get_site(session, workspace_id, app_id)
            previous_icon_id = site.icon if site.icon_type == IconType.IMAGE else None
            for field_name, value in asdict(changes).items():
                if value is not None:
                    setattr(site, field_name, value)

            current_icon_id = site.icon if site.icon_type == IconType.IMAGE else None
            if current_icon_id is not None and current_icon_id != previous_icon_id:
                lock_and_validate_owned_upload_files_in_session(
                    session,
                    tenant_id=workspace_id,
                    upload_file_ids=(current_icon_id,),
                )

            site.updated_by = actor_id
            site.updated_at = naive_utc_now()
            session.flush()
            return self._to_command_result(site)

    @override
    def reset_access_token(
        self,
        *,
        workspace_id: str,
        app_id: str,
        actor_id: str,
    ) -> AppSiteCommandResult:
        with self._session_factory.begin() as session:
            site = self._get_site(session, workspace_id, app_id)
            site.code = Site.generate_code(16, session=session)
            site.updated_by = actor_id
            site.updated_at = naive_utc_now()
            session.flush()
            return self._to_command_result(site)

    @staticmethod
    def _get_site(session: Session, workspace_id: str, app_id: str) -> Site:
        site = resolve_console_app(
            session,
            select(Site).join(App, App.id == Site.app_id).with_for_update(),
            workspace_id=workspace_id,
            app_id=app_id,
        )
        if site is not None:
            return site
        app_exists = resolve_console_app(session, select(App.id), workspace_id=workspace_id, app_id=app_id)
        if app_exists is None:
            raise AppSiteAppNotFoundError
        raise AppSiteNotFoundError

    @staticmethod
    def _to_command_result(site: Site) -> AppSiteCommandResult:
        return AppSiteCommandResult(
            app_id=site.app_id,
            code=site.code,
            title=site.title,
            icon=site.icon,
            icon_background=site.icon_background,
            description=site.description,
            default_language=site.default_language,
            customize_domain=site.customize_domain,
            copyright=site.copyright,
            privacy_policy=site.privacy_policy,
            input_placeholder=site.input_placeholder,
            custom_disclaimer=site.custom_disclaimer,
            customize_token_strategy=str(site.customize_token_strategy),
            prompt_public=site.prompt_public,
            show_workflow_steps=site.show_workflow_steps,
            use_icon_as_answer_icon=site.use_icon_as_answer_icon,
        )
