from __future__ import annotations

from collections.abc import Callable, Mapping
from functools import partial, wraps
from typing import Any, Final

from flask import request
from werkzeug.exceptions import HTTPException, NotFound, Unauthorized

from configs import dify_config
from constants.oauth_bearer import TokenType
from controllers.common.bearer_rate_limit import enforce_bearer_rate_limit
from controllers.common.wraps import assert_bearer_feature_enabled
from controllers.openapi import api
from controllers.openapi._audit import emit_personal_request, personal_audit_targets
from controllers.openapi._inner_call import CallStep, current_step
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.data import AuthContext
from controllers.openapi.auth.grant_access import authenticate_oauth_token
from controllers.openapi.auth.personal_access import authenticate_personal_token
from controllers.openapi.auth.pipelines import pipeline_for_subject
from controllers.openapi.auth.requirements import assert_license_valid
from controllers.openapi.auth.resource_access import authenticate_resource_token
from controllers.openapi.auth.spec import EndpointSpec, Kind
from controllers.openapi.auth.subjects import subject_from_auth
from core.db.session_factory import session_factory
from core.logging.context import get_trace_id
from enums import DeploymentEdition
from libs.token import extract_bearer_token
from services.authorization_server.contracts import InvalidToken

# One answer for every rejection reason - unknown prefix, no live row, expired, another server's
# token - so a caller cannot probe which one it hit. Same reasoning as the 404-not-403 elsewhere
# on this surface.
INVALID_BEARER: Final = "invalid bearer"

_AUTHENTICATORS: Final[Mapping[TokenType, Callable[[str], AuthContext]]] = {
    TokenType.PERSONAL_ACCESS: authenticate_personal_token,
    TokenType.RESOURCE_ACCESS: authenticate_resource_token,
    TokenType.OAUTH_ACCOUNT: authenticate_oauth_token,
    TokenType.OAUTH_EXTERNAL_SSO: authenticate_oauth_token,
}


def admit_bearer() -> AuthContext:
    """Run the deployment checks and authenticate the request's bearer, as every operation does first.

    The order is the contract: an enterprise deployment's licence answers 403 before the missing-bearer 401. The
    licence is a fact about the deployment, not the route or the caller, so this is the one place it is checked.
    The bearer feature flag is the same kind of fact and answers 503 next.

    Precondition: inside a Flask request. Postcondition: the authenticated bearer, counted against its per-token rate
    limit (429 above it); raises Unauthorized for a missing or invalid bearer.
    """
    if dify_config.DEPLOYMENT_EDITION == DeploymentEdition.ENTERPRISE:
        assert_license_valid()
    assert_bearer_feature_enabled()

    token = extract_bearer_token(request)
    if not token:
        raise Unauthorized("bearer required")
    token_type = TokenType.for_token(token)
    if token_type is None:
        raise Unauthorized(INVALID_BEARER)
    # Counted before verification, so a flood of bad tokens of a known kind is throttled too.
    enforce_bearer_rate_limit(token)
    try:
        return _AUTHENTICATORS[token_type](token)
    except InvalidToken as caught_error:
        raise Unauthorized(INVALID_BEARER) from caught_error


class AuthRouter:
    def guard(self, spec: EndpointSpec) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def decorator(view: Callable[..., Any]) -> Callable[..., Any]:
            @wraps(view)
            def decorated(*args: Any, **kwargs: Any) -> Any:
                return self._execute(spec, partial(view, *args, **kwargs))

            return decorated

        return decorator

    def _execute(self, spec: EndpointSpec, call: Callable[..., Any]) -> Any:
        """The order is the contract. An endpoint the edition does not expose
        answers 404 before anything reveals whether the bearer was valid; then
        admit_bearer runs.
        """
        if not spec.allows(dify_config.DEPLOYMENT_EDITION):
            raise NotFound()
        auth = admit_bearer()
        subject = subject_from_auth(auth)
        pipeline = pipeline_for_subject(subject)

        # The pipeline closes the admission session before handlers that use only
        # identity values or no context; ORM handlers keep sharing it.
        with session_factory.create_session() as session:
            ctx = Context(
                subject,
                session,
                dict(request.view_args or {}),
                trace_id=get_trace_id() or request.headers.get("X-Trace-Id"),
                pat_policy=spec.pat_policy,
                grant_scopes=spec.grant_scopes_for(request.method),
            )
            status = 500
            step = current_step()
            try:
                result = pipeline.run(
                    subject=subject,
                    auth=auth,
                    spec=spec,
                    ctx=ctx,
                    session=session,
                    call=call,
                )
                session.commit()
                status = result.status_code if hasattr(result, "status_code") else 200
                if isinstance(result, tuple) and len(result) > 1 and isinstance(result[1], int):
                    status = result[1]
                return result
            except Exception as error:
                if isinstance(error, HTTPException):
                    status = error.code or 500
                else:
                    try:
                        status, _ = api.resolve_error(type(error))
                    except ValueError:
                        status = 500
                session.rollback()  # guard-ignore: no-new-controller-sqlalchemy -- the router owns the rollback
                raise
            finally:
                if auth.token_type is TokenType.PERSONAL_ACCESS:
                    # Only reviewed target fields with UUID values enter audit records.
                    targets = {"workspace_id": request.args.get("workspace_id"), **(request.view_args or {})}
                    emit_personal_request(
                        token_id=str(auth.token_id),
                        account_id=str(auth.account_id),
                        operation=spec.catalog.op,
                        target_route=request.url_rule.rule if request.url_rule else "",
                        target_ids=personal_audit_targets(targets),
                        http_status=status,
                        streaming=spec.catalog.kind is Kind.SSE and step is CallStep.RAN,
                        trace_id=get_trace_id(),
                        step=step,
                    )


subject_router = AuthRouter()
