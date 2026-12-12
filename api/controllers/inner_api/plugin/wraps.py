from collections.abc import Callable
from functools import wraps

from flask import current_app, request
from flask_login import user_logged_in
from pydantic import BaseModel
from sqlalchemy.orm import sessionmaker

from extensions.ext_database import db
from libs.login import current_user
from models.account import Tenant
from models.enums import DEFAULT_END_USER_SESSION_ID
from models.model import EndUser
from repositories.plugin_end_user_repository import resolve_plugin_end_user_in_session


class TenantUserPayload(BaseModel):
    tenant_id: str
    user_id: str


def get_user(tenant_id: str, user_id: str | None) -> EndUser:
    """Resolve an untrusted plugin user id within the caller's tenant.

    The legacy plugin wrapper requires a committed, detached EndUser model.
    Shared persistence resolution treats the id only as an end user; failures
    continue to surface as ValueError("user not found").
    """
    try:
        with sessionmaker(db.engine, expire_on_commit=False).begin() as session:
            return resolve_plugin_end_user_in_session(session, tenant_id=tenant_id, user_id=user_id)
    except Exception as exc:
        raise ValueError("user not found") from exc


def get_user_tenant[**P, R](view_func: Callable[P, R]) -> Callable[P, R]:
    """Inject the request's tenant and end user into the wrapped plugin view.

    Precondition: the request JSON carries ``tenant_id`` and optionally ``user_id``.
    Postcondition: the view receives ``tenant_model`` (detached, fully loaded) and
    ``user_model``. Both lookups use short sessions that are closed before the view
    runs, so the view starts with no open transaction from this decorator; plugin
    views may stream for a long time.
    Failure: raises ``pydantic.ValidationError`` for a malformed payload, and
    ``ValueError`` when ``tenant_id`` is empty or the tenant does not exist.
    """

    @wraps(view_func)
    def decorated_view(*args: P.args, **kwargs: P.kwargs) -> R:
        payload = TenantUserPayload.model_validate(request.get_json(silent=True) or {})

        user_id = payload.user_id
        tenant_id = payload.tenant_id

        if not tenant_id:
            raise ValueError("tenant_id is required")

        if not user_id:
            user_id = DEFAULT_END_USER_SESSION_ID

        with sessionmaker(db.engine, expire_on_commit=False).begin() as session:
            tenant_model = session.get(Tenant, tenant_id)

        if not tenant_model:
            raise ValueError("tenant not found")

        kwargs["tenant_model"] = tenant_model

        user = get_user(tenant_id, user_id)
        kwargs["user_model"] = user

        current_app.login_manager._update_request_context_with_user(user)  # type: ignore
        user_logged_in.send(current_app._get_current_object(), user=current_user)  # type: ignore

        return view_func(*args, **kwargs)

    return decorated_view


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
