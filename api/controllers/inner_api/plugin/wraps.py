from collections.abc import Callable
from functools import wraps
from uuid import UUID

from flask import current_app, request
from flask_login import user_logged_in
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from extensions.ext_database import db
from libs.login import current_user
from models.account import Tenant
from models.enums import DEFAULT_END_USER_SESSION_ID, EndUserType
from models.model import EndUser


class TenantUserPayload(BaseModel):
    tenant_id: str
    user_id: str


def get_user(tenant_id: str, user_id: str | None) -> EndUser:
    """
    Get current user.

    NOTE: user_id is not trusted, it could be maliciously set to any value.
    As a result, it could only be considered as an end user id. Even when a
    concrete end-user ID is supplied, lookups must stay tenant-scoped so one
    tenant cannot bind another tenant's user record into the plugin request
    context.
    """
    if not user_id:
        user_id = DEFAULT_END_USER_SESSION_ID
    is_anonymous = user_id == DEFAULT_END_USER_SESSION_ID
    try:
        with sessionmaker(db.engine, expire_on_commit=False).begin() as session:
            user_model = None

            if is_anonymous:
                user_model = session.scalar(
                    select(EndUser)
                    .where(
                        EndUser.session_id == user_id,
                        EndUser.tenant_id == tenant_id,
                    )
                    .limit(1)
                )
            else:
                # Try id first (preserves the original "explicit end-user
                # id → that specific user" semantics for callers that pass
                # a known EndUser.id). Fall back to session_id so daemon-
                # supplied session UUIDs dedup against the row created on
                # the first Reverse Invocation call — without this, an
                # id-only lookup never matched (create writes user_id to
                # session_id, id is auto-generated) and a fresh EndUser
                # was created per call, breaking multi-turn chat
                # continuation (see #36736).
                if _is_uuid(user_id):
                    user_model = session.scalar(
                        select(EndUser)
                        .where(
                            EndUser.id == user_id,
                            EndUser.tenant_id == tenant_id,
                        )
                        .limit(1)
                    )
                if user_model is None:
                    user_model = session.scalar(
                        select(EndUser)
                        .where(
                            EndUser.session_id == user_id,
                            EndUser.tenant_id == tenant_id,
                        )
                        .limit(1)
                    )

            if not user_model:
                user_model = EndUser(
                    tenant_id=tenant_id,
                    type=EndUserType.SERVICE_API,
                    _is_anonymous=is_anonymous,
                    session_id=user_id,
                )
                session.add(user_model)
                session.flush()
                session.refresh(user_model)

    except Exception as e:
        raise ValueError("user not found") from e

    return user_model


def _is_uuid(value: str) -> bool:
    try:
        UUID(value)
    except ValueError:
        return False
    return True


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
