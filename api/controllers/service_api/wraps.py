import logging
from collections.abc import Callable
from enum import StrEnum, auto
from functools import wraps
from typing import Protocol, cast, overload

from flask import current_app, request
from flask_login import user_logged_in
from flask_restx.utils import merge
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session
from werkzeug.exceptions import Forbidden, Unauthorized

from controllers.common.access_response import MISSING_BEARER_MESSAGE
from controllers.common.errors import InvalidArgumentError, UnauthorizedError
from controllers.common.resource_access_token_errors import resource_access_token_errors
from controllers.common.session import with_session
from controllers.service_api.app import error as http_errors
from controllers.service_api.schema import (
    USER_FETCH_FROM_ATTR,
    USER_FORM_PARAM,
    USER_QUERY_PARAM,
    USER_REQUIRED_ATTR,
)
from extensions.ext_application_services import application_services
from extensions.ext_database import db
from extensions.otel.instrumentation import bind_authenticated_context
from libs.login import current_user
from models import Account, Tenant, TenantAccountJoin, TenantStatus
from models.model import ApiToken, EndUser
from services.api_token_service import (
    ApiTokenCache,
    ApiTokenInvalidError,
    CachedApiToken,
    fetch_token_with_single_flight,
    query_token_from_db,
    record_token_usage,
)
from services.app_definition_query_service import (
    AppDefinitionUnavailableError,
    ServiceApiAppRecord,
    ServiceApiEndUserAuthError,
)
from services.app_service import AppService
from services.auth.api_key_contracts import ServiceApiCredential
from services.auth.resource_access_token_contracts import is_resource_access_token
from services.errors.app import AppAbnormalStatusError, AppApiDisabledError
from services.errors.app_model_config import AppModelConfigBrokenError
from services.errors.workspace import WorkspaceArchivedError, WorkspaceNotFoundError
from services.knowledge_rate_limit_service import KnowledgeRateLimitExceededError, enforce_knowledge_rate_limit

logger = logging.getLogger(__name__)


class _RestxDocumentedView(Protocol):
    """Callable view object carrying Flask-RESTX documentation metadata."""

    __apidoc__: dict[str, object]


class WhereisUserArg(StrEnum):
    """
    Enum for whereis_user_arg.
    """

    QUERY = auto()
    JSON = auto()
    FORM = auto()


class FetchUserArg(BaseModel):
    fetch_from: WhereisUserArg
    required: bool = False


APP_TOKEN_FORBIDDEN_RESPONSE = {
    403: "Forbidden - token scope, app, dataset, or workspace access denied",
}

DATASET_TOKEN_AUTH_RESPONSES = {
    401: "Unauthorized - invalid API token",
    403: "Forbidden - dataset API access or workspace access denied",
}


def document_app_token_contract(view_func: Callable[..., object], fetch_user_arg: FetchUserArg | None) -> None:
    doc: dict[str, object] = {"responses": APP_TOKEN_FORBIDDEN_RESPONSE}
    if fetch_user_arg is not None:
        setattr(view_func, USER_FETCH_FROM_ATTR, fetch_user_arg.fetch_from.name)
        setattr(view_func, USER_REQUIRED_ATTR, fetch_user_arg.required)
        match fetch_user_arg.fetch_from:
            case WhereisUserArg.QUERY:
                doc["params"] = {"user": {**USER_QUERY_PARAM, "required": fetch_user_arg.required}}
            case WhereisUserArg.FORM:
                doc["params"] = {"user": {**USER_FORM_PARAM, "required": fetch_user_arg.required}}
            case WhereisUserArg.JSON:
                pass

    cast(_RestxDocumentedView, view_func).__apidoc__ = cast(
        dict[str, object],
        merge(getattr(view_func, "__apidoc__", {}), doc),
    )


_TOKEN_LOOKUP_OWNER = object()


@with_session(write=False, app_bound=True)
def _query_token_in_request_scope(
    _owner: object, session: Session, auth_token: str, scope: str | None
) -> ApiToken | None:
    return query_token_from_db(auth_token, scope, session=session)


def lookup_service_api_token(auth_token: str, scope: str | None) -> ApiToken | None:
    """Read one API token through the bounded HTTP request session."""
    return _query_token_in_request_scope(_TOKEN_LOOKUP_OWNER, auth_token, scope)


def resolve_service_api_app_token(
    *, lookup: Callable[[str, str | None], ApiToken | None]
) -> tuple[str | None, str | None, ServiceApiCredential]:
    """Resolve one app scope for either token family, including older keys without a tenant."""
    auth_token = peek_service_api_bearer_token()
    if auth_token and is_resource_access_token(auth_token):
        grant = application_services().resource_access_tokens.resolve_app_for_service_api(
            token=auth_token,
            requested_app_id=request.headers.get("X-Dify-App-ID"),
        )
        return (
            grant.tenant_id,
            next(iter(grant.app_ids)),
            ServiceApiCredential(token_id=grant.token_id, is_resource_token=True),
        )
    token = validate_and_get_api_token("app", lookup=lookup)
    return token.tenant_id, token.app_id, ServiceApiCredential(token_id=token.id, is_resource_token=False)


@overload
def validate_app_token[**P, R](view: Callable[P, R]) -> Callable[P, R]: ...


@overload
def validate_app_token[**P, R](
    view: None = None, *, fetch_user_arg: FetchUserArg | None = None
) -> Callable[[Callable[P, R]], Callable[P, R]]: ...


def validate_app_token[**P, R](
    view: Callable[P, R] | None = None, *, fetch_user_arg: FetchUserArg | None = None
) -> Callable[P, R] | Callable[[Callable[P, R]], Callable[P, R]]:
    def decorator(view_func: Callable[P, R]) -> Callable[P, R]:
        @wraps(view_func)
        def decorated_view(*args: P.args, **kwargs: P.kwargs) -> R:
            with resource_access_token_errors():
                tenant_id, app_id, credential = resolve_service_api_app_token(lookup=lookup_service_api_token)
            session = db.session()
            with session.no_autoflush:
                try:
                    if tenant_id is not None and app_id is not None:
                        app_model = AppService.get_app_in_workspace(tenant_id=tenant_id, app_id=app_id, session=session)
                    else:
                        app_model = AppService.get_app_by_id(app_id, session=session)
                except ValueError:
                    # ORM-backed handlers load the entire App. Historical enum values can
                    # fail decoding before the status check and must stay out of HTTP and logs.
                    raise Forbidden("The app's status is abnormal.") from None
            if not app_model:
                raise Forbidden("The app no longer exists.")

            if app_model.status != "normal":
                raise Forbidden("The app's status is abnormal.")

            if not app_model.enable_api:
                raise Forbidden("The app's API service has been disabled.")

            tenant = db.session.get(Tenant, app_model.tenant_id)
            if tenant is None:
                raise ValueError("Tenant does not exist.")
            if tenant.status == TenantStatus.ARCHIVE:
                raise Forbidden("The workspace's status is archived.")

            kwargs["app_model"] = app_model

            if fetch_user_arg:
                # End-user provisioning and the handler open their own sessions; the
                # request-scoped session must not keep a pooled connection across them.
                _release_request_session_connection()
                kwargs["end_user"], _, _ = resolve_service_api_end_user(
                    tenant_id=app_model.tenant_id,
                    app_id=app_model.id,
                    credential=credential,
                    fetch_user_arg=fetch_user_arg,
                )
            else:
                # For service API without end-user context, ensure an Account is logged in
                # so services relying on current_account_with_tenant() work correctly.
                tenant_owner_info = db.session.execute(
                    select(Tenant, Account)
                    .join(TenantAccountJoin, Tenant.id == TenantAccountJoin.tenant_id)
                    .join(Account, TenantAccountJoin.account_id == Account.id)
                    .where(
                        Tenant.id == app_model.tenant_id,
                        TenantAccountJoin.role == "owner",
                        Tenant.status == TenantStatus.NORMAL,
                    )
                ).one_or_none()

                if tenant_owner_info:
                    tenant_model, account = tenant_owner_info
                    account.set_current_tenant_with_session(tenant_model, session=db.session())
                    current_app.login_manager._update_request_context_with_user(account)  # type: ignore
                    user_logged_in.send(current_app._get_current_object(), user=current_user)  # type: ignore
                    bind_authenticated_context(
                        tenant_id=app_model.tenant_id, app_id=app_model.id, user_id=account.id, user_type="account"
                    )
                else:
                    raise Unauthorized("Tenant owner account not found or tenant is not active.")
                _release_request_session_connection()

            return view_func(*args, **kwargs)

        document_app_token_contract(decorated_view, fetch_user_arg)
        return decorated_view

    if view is None:
        return decorator
    else:
        return decorator(view)


def _release_request_session_connection() -> None:
    """Return the request-scoped session's pooled connection while keeping its loaded rows usable.

    Invariant: legacy app-token admission must not hold a pooled connection while another
    session is opened for the same request. Each in-flight request would otherwise need two
    connections at once, and once concurrent requests reach the pool capacity every
    connection is held by a request waiting for a second one, so all of them time out.

    Precondition: the request-scoped session holds only admission reads and no pending writes.
    Postcondition: the session is outside a transaction and its connection is back in the
    pool; ``App``, ``Tenant`` and ``Account`` rows loaded during admission stay attached and
    unexpired, so handlers read them without a new query. The session's ``expire_on_commit``
    setting is restored on success and on failure.
    """
    session = db.session()
    expire_on_commit = session.expire_on_commit
    session.expire_on_commit = False
    try:
        session.commit()
    finally:
        session.expire_on_commit = expire_on_commit


def resolve_service_api_end_user[M](
    *,
    tenant_id: str | None,
    app_id: str | None,
    credential: ServiceApiCredential,
    fetch_user_arg: FetchUserArg,
    parse: Callable[[], M] | None = None,
) -> tuple[EndUser, M | None, ServiceApiAppRecord]:
    """Run policy before reading input and finish validation before provisioning.

    A workflow can be republished during a slow upload. Reauthorize it after
    parsing and bind later configuration reads to the checked publication.
    """
    app = admit_service_api_app(
        tenant_id=tenant_id, app_id=app_id, for_end_user=True, credential=credential if parse is not None else None
    )
    match fetch_user_arg.fetch_from:
        case WhereisUserArg.QUERY:
            user_id = request.args.get("user")
        case WhereisUserArg.JSON:
            body = request.get_json()
            if not isinstance(body, dict):
                raise InvalidArgumentError("Expected a JSON object.")
            user_id = body.get("user")
            if parse is not None and "user" in body and not isinstance(user_id, str):
                raise InvalidArgumentError("Expected a string user identifier.")
        case WhereisUserArg.FORM:
            user_id = request.form.get("user")

    if not user_id and fetch_user_arg.required:
        raise ValueError("Arg user must be provided.")
    payload = parse() if parse is not None else None
    if parse is not None:
        app = admit_service_api_app(
            tenant_id=app.tenant_id, app_id=app.app_id, for_end_user=True, credential=credential
        )
    end_user = provision_service_api_end_user(
        tenant_id=app.tenant_id, app_id=app.app_id, user_id=str(user_id) if user_id else None
    )
    return end_user, payload, app


def admit_service_api_app(
    *,
    tenant_id: str | None,
    app_id: str | None,
    for_end_user: bool = False,
    credential: ServiceApiCredential | None = None,
) -> ServiceApiAppRecord:
    try:
        return application_services().app_definitions.get_service_api_app(
            app_id, tenant_id=tenant_id, for_end_user=for_end_user, credential=credential
        )
    except AppModelConfigBrokenError:
        raise http_errors.AppUnavailableError() from None
    except AppDefinitionUnavailableError as error:
        raise http_errors.AppNotFoundError() from error
    except AppAbnormalStatusError as error:
        raise http_errors.AppAbnormalStatusError() from error
    except AppApiDisabledError as error:
        raise http_errors.AppApiDisabledError() from error
    except WorkspaceNotFoundError as error:
        raise http_errors.WorkspaceNotFoundError() from error
    except WorkspaceArchivedError as error:
        raise http_errors.WorkspaceArchivedError() from error
    except ServiceApiEndUserAuthError as error:
        raise Forbidden(str(error)) from error


def provision_service_api_end_user(*, tenant_id: str, app_id: str, user_id: str | None) -> EndUser:
    """Provision and attach the caller only after policy and input validation succeed."""
    end_user = application_services().app_scoped_end_users.commands.get_or_create_end_user(tenant_id, app_id, user_id)
    current_app.login_manager._update_request_context_with_user(end_user)  # type: ignore
    user_logged_in.send(current_app._get_current_object(), user=end_user)  # type: ignore
    bind_authenticated_context(tenant_id=tenant_id, app_id=app_id, user_id=end_user.id, user_type="enduser")
    return end_user


def check_knowledge_rate_limit(api_token: ApiToken | CachedApiToken) -> None:
    """Enforce the cloud knowledge request limit for the token's workspace."""
    if api_token.tenant_id is None:
        raise UnauthorizedError("Tenant id is required for this token.")
    try:
        enforce_knowledge_rate_limit(api_token.tenant_id)
    except KnowledgeRateLimitExceededError as error:
        raise Forbidden(str(error)) from error


def validate_and_get_api_token(
    scope: str | None = None, *, lookup: Callable[[str, str | None], ApiToken | None]
) -> ApiToken | CachedApiToken:
    """
    Validate and get API token with Redis caching.

    This function uses a two-tier approach:
    1. First checks Redis cache for the token
    2. If not cached, queries database and caches the result

    The last_used_at field is updated asynchronously via Celery task
    to avoid blocking the request.
    """
    auth_token = extract_service_api_bearer_token()

    # Try to get token from cache first
    # Returns a CachedApiToken (plain Python object), not a SQLAlchemy model
    cached_token = ApiTokenCache.get(auth_token, scope)
    if cached_token is not None:
        logger.debug("Token validation served from cache for scope: %s", scope)
        # Record usage in Redis for later batch update (no Celery task per request)
        record_token_usage(auth_token, scope)
        return cached_token

    # Cache miss - use Redis lock for single-flight mode
    # This ensures only one request queries DB for the same token concurrently
    try:
        return fetch_token_with_single_flight(auth_token, scope, lookup=lookup)
    except ApiTokenInvalidError as error:
        raise UnauthorizedError(str(error)) from error


def extract_service_api_bearer_token() -> str:
    auth_token = peek_service_api_bearer_token()
    if auth_token is None:
        raise UnauthorizedError(MISSING_BEARER_MESSAGE)
    return auth_token


def peek_service_api_bearer_token() -> str | None:
    # Match the Gateway's HTTP SP/HTAB parser for both API keys and resource
    # access tokens. Unicode whitespace must not bypass policy identity lookup.
    auth_header = request.headers.get("Authorization") or ""
    auth_parts = [part for part in auth_header.replace("\t", " ").split(" ") if part]
    if len(auth_parts) != 2 or auth_parts[0].lower() != "bearer":
        return None
    return auth_parts[1]
