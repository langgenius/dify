from collections.abc import Callable, Generator
from contextlib import contextmanager
from functools import wraps
from typing import Concatenate

from flask import request
from flask_restx import Resource
from werkzeug.exceptions import NotFound, Unauthorized

from constants import HEADER_NAME_APP_CODE
from controllers.web.error import (
    WebAppAccessServiceUnavailableError,
    WebAppAuthAccessDeniedError,
    WebAppAuthRequiredError,
    WebAppNotFoundError,
)
from core.logging.context import set_identity_context
from extensions.ext_application_services import application_services
from libs.token import extract_webapp_cookie_token, extract_webapp_passport
from models.model import App, EndUser
from repositories.web_passport_repository import is_web_passport_app_quota_disabled
from services.app_definition_query_service import AppExecutionUnavailableError
from services.entities.passport_entities import WebPassportIdentity
from services.web_passport_service import (
    WebPassportAccessDeniedError,
    WebPassportAuthenticationRequiredError,
    WebPassportNotFoundError,
    WebPassportUnauthorizedError,
    WebPassportUserNotFoundError,
)
from services.webapp_access_query_service import (
    WebAppAccessAppNotFoundError,
    WebAppAccessUnavailableError,
    WebAppQuotaDisabledError,
)


def set_web_identity(end_user: EndUser) -> None:
    set_identity_context(tenant_id=end_user.tenant_id, user_id=end_user.id, user_type=end_user.type or "end_user")


def validate_jwt_token[**P, R](
    view: Callable[Concatenate[App, EndUser, P], R] | None = None,
) -> Callable[P, R] | Callable[[Callable[Concatenate[App, EndUser, P], R]], Callable[P, R]]:
    def decorator(view: Callable[Concatenate[App, EndUser, P], R]) -> Callable[P, R]:
        @wraps(view)
        def decorated(*args: P.args, **kwargs: P.kwargs) -> R:
            app_model, end_user = decode_jwt_token()
            set_web_identity(end_user)
            try:
                return view(app_model, end_user, *args, **kwargs)
            except AppExecutionUnavailableError as exc:
                app_code = request.headers.get(HEADER_NAME_APP_CODE)
                if app_code and is_web_passport_app_quota_disabled(
                    tenant_id=app_model.tenant_id, app_id=app_model.id, app_code=app_code
                ):
                    raise WebAppQuotaDisabledError from exc
                raise WebAppNotFoundError() from exc

        return decorated

    if view:
        return decorator(view)
    return decorator


@contextmanager
def web_app_access_errors() -> Generator[None]:
    """Translate app lookup failures at the WebApp authentication boundary."""
    try:
        yield
    except WebPassportAccessDeniedError as exc:
        raise WebAppAuthAccessDeniedError(str(exc) or None) from None
    except (WebAppAccessAppNotFoundError, WebPassportNotFoundError):
        raise WebAppNotFoundError() from None
    except WebPassportUserNotFoundError:
        raise NotFound() from None
    except WebPassportAuthenticationRequiredError:
        raise WebAppAuthRequiredError() from None
    except WebPassportUnauthorizedError as exc:
        raise Unauthorized(str(exc)) from None
    except WebAppAccessUnavailableError:
        raise WebAppAccessServiceUnavailableError() from None


def decode_jwt_token(app_code: str | None = None, user_id: str | None = None) -> tuple[App, EndUser]:
    """Preserve the identity contract used by existing Web handlers."""
    return decode_web_passport(app_code, user_id).value


def decode_web_passport(
    app_code: str | None = None, user_id: str | None = None
) -> WebPassportIdentity[tuple[App, EndUser]]:
    """Keep the verified grant separate from the persisted end user."""
    code = app_code or request.headers.get(HEADER_NAME_APP_CODE)
    with web_app_access_errors():
        return application_services().web_passport.resolve_identity(
            app_code=code,
            passport=extract_webapp_passport(code, request) if code else None,
            login_token=extract_webapp_cookie_token(request),
            user_id=user_id,
        )


class WebApiResource(Resource):
    method_decorators = [validate_jwt_token]
