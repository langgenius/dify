from collections.abc import Callable
from functools import wraps
from typing import overload

from flask import current_app, request
from flask_login import user_logged_in
from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker

from core.db.session_factory import session_factory
from libs.login import current_user
from models.account import Tenant
from models.enums import DEFAULT_END_USER_SESSION_ID
from models.model import EndUser
from repositories.plugin_end_user_repository import resolve_plugin_end_user_in_session


class TenantUserPayload(BaseModel):
    tenant_id: str
    user_id: str


def get_user(
    tenant_id: str,
    user_id: str | None,
    *,
    session_maker: sessionmaker[Session] | None = None,
) -> EndUser:
    """Resolve an untrusted plugin user id within the caller's tenant.

    The legacy plugin wrapper requires a committed, detached EndUser model.
    Shared persistence resolution treats the id only as an end user; failures
    continue to surface as ValueError("user not found").
    """
    maker = session_maker or session_factory.get_session_maker()
    try:
        with maker.begin() as session:
            return resolve_plugin_end_user_in_session(session, tenant_id=tenant_id, user_id=user_id)
    except Exception as exc:
        raise ValueError("user not found") from exc


@overload
def get_user_tenant[**P, R](view_func: Callable[P, R]) -> Callable[P, R]: ...


@overload
def get_user_tenant[**P, R](
    view_func: None = None,
    *,
    session_maker: sessionmaker[Session] | None = None,
) -> Callable[[Callable[P, R]], Callable[P, R]]: ...


def get_user_tenant[**P, R](
    view_func: Callable[P, R] | None = None,
    *,
    session_maker: sessionmaker[Session] | None = None,
) -> Callable[P, R] | Callable[[Callable[P, R]], Callable[P, R]]:
    def decorator(target_view: Callable[P, R]) -> Callable[P, R]:
        @wraps(target_view)
        def decorated_view(*args: P.args, **kwargs: P.kwargs) -> R:
            payload = TenantUserPayload.model_validate(request.get_json(silent=True) or {})

            user_id = payload.user_id
            tenant_id = payload.tenant_id

            if not tenant_id:
                raise ValueError("tenant_id is required")

            if not user_id:
                user_id = DEFAULT_END_USER_SESSION_ID

            maker = session_maker or session_factory.get_session_maker()
            with maker() as session:
                tenant_model = session.get(Tenant, tenant_id)

            if not tenant_model:
                raise ValueError("tenant not found")

            kwargs["tenant_model"] = tenant_model

            user = get_user(tenant_id, user_id, session_maker=maker)
            kwargs["user_model"] = user

            current_app.login_manager._update_request_context_with_user(user)  # type: ignore
            user_logged_in.send(current_app._get_current_object(), user=current_user)  # type: ignore

            return target_view(*args, **kwargs)

        return decorated_view

    if view_func is None:
        return decorator
    return decorator(view_func)


def plugin_data[**P, R](
    *,
    payload_type: type[BaseModel],
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    def decorator(view_func: Callable[P, R]) -> Callable[P, R]:
        @wraps(view_func)
        def decorated_view(*args: P.args, **kwargs: P.kwargs) -> R:
            try:
                data = request.get_json()
            except Exception as e:
                raise ValueError("invalid json") from e

            try:
                payload = payload_type.model_validate(data)
            except Exception as e:
                raise ValueError(f"invalid payload: {str(e)}") from e

            kwargs["payload"] = payload
            return view_func(*args, **kwargs)

        return decorated_view

    return decorator
