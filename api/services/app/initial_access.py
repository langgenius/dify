"""The web app access a new app starts with. The enterprise server treats an app without a setting as public."""

import logging

from sqlalchemy import update

from configs import dify_config
from core.db.session_factory import session_factory
from enums import WebAppAccessMode
from models.model import App
from services.enterprise.enterprise_service import EnterpriseService
from services.errors.enterprise import EnterpriseServiceError
from services.system_feature_service import SystemFeatureService

logger = logging.getLogger(__name__)


class InitialAccessNotSavedError(EnterpriseServiceError):
    """The app was taken offline because its web app access could not be saved."""


def start_private(app_id: str) -> None:
    """Make a committed new app private, or take it offline and raise."""
    if SystemFeatureService.is_webapp_auth_enabled():
        _set_access(app_id, WebAppAccessMode.PRIVATE)


def start_like_source(source_app_id: str, app_id: str) -> None:
    """Give a committed copy its source's access, or private when that is unreadable or public is not allowed here."""
    if not SystemFeatureService.is_webapp_auth_enabled():
        return
    try:
        access_mode = EnterpriseService.WebAppAuth.get_app_access_mode_by_id(source_app_id).access_mode
    except Exception:
        logger.warning("Web app access of App %s could not be read; its copy starts private", source_app_id)
        access_mode = WebAppAccessMode.PRIVATE
    if access_mode == WebAppAccessMode.PUBLIC and not dify_config.WEBAPP_PUBLIC_ACCESS_ENABLED:
        access_mode = WebAppAccessMode.PRIVATE
    _set_access(app_id, access_mode)


def _set_access(app_id: str, access_mode: str) -> None:
    try:
        EnterpriseService.WebAppAuth.update_app_access_mode(app_id, access_mode)
    except Exception as error:
        _take_offline(app_id)
        raise InitialAccessNotSavedError(str(error)) from error


def _take_offline(app_id: str) -> None:
    with session_factory.create_session() as session, session.begin():
        session.execute(update(App).where(App.id == app_id).values(enable_site=False, enable_api=False))
