"""How routes answer for the authorization server and its resources: refusals, the Console relay, 401 challenges."""

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from enum import StrEnum
from http import HTTPStatus

from libs.exception import RelayedHTTPError
from services.authorization_server.contracts import AuthorizationUrls, ResourceSpec
from services.authorization_server.errors import (
    AuthorizationServerError,
    ConnectionNotFoundError,
    InvalidAuthorizationRequestError,
    OAuthError,
    RegistrationClosedError,
    RegistrationThrottledError,
    ResourceUnavailableError,
    SignInLimitReachedError,
    WorkspaceChangedError,
)
from services.knowledge_agent.errors import (
    AgentAccessDisabledError,
    ConnectionPermissionDeniedError,
    GrantNotFoundError,
    InvalidBearerError,
    InvalidKnowledgeBasesError,
    InvalidTokenExpiryError,
    InvalidTokenNameError,
    KnowledgeBasesBlockedError,
    WorkspaceMemberDisabledError,
)

_STATUS: Mapping[type[Exception], HTTPStatus] = {
    ResourceUnavailableError: HTTPStatus.NOT_FOUND,
    ConnectionNotFoundError: HTTPStatus.NOT_FOUND,
    InvalidAuthorizationRequestError: HTTPStatus.UNPROCESSABLE_ENTITY,
    OAuthError: HTTPStatus.BAD_REQUEST,
    RegistrationClosedError: HTTPStatus.FORBIDDEN,
    RegistrationThrottledError: HTTPStatus.TOO_MANY_REQUESTS,
    SignInLimitReachedError: HTTPStatus.CONFLICT,
    WorkspaceChangedError: HTTPStatus.CONFLICT,
    GrantNotFoundError: HTTPStatus.NOT_FOUND,
    InvalidBearerError: HTTPStatus.UNAUTHORIZED,
    AgentAccessDisabledError: HTTPStatus.FORBIDDEN,
    WorkspaceMemberDisabledError: HTTPStatus.FORBIDDEN,
    ConnectionPermissionDeniedError: HTTPStatus.FORBIDDEN,
    InvalidKnowledgeBasesError: HTTPStatus.UNPROCESSABLE_ENTITY,
    KnowledgeBasesBlockedError: HTTPStatus.UNPROCESSABLE_ENTITY,
    InvalidTokenNameError: HTTPStatus.UNPROCESSABLE_ENTITY,
    InvalidTokenExpiryError: HTTPStatus.UNPROCESSABLE_ENTITY,
}


def access_error_status(error: AuthorizationServerError) -> HTTPStatus:
    """The status of the most specific class of ``error`` the table names."""
    return next(_STATUS[cls] for cls in type(error).__mro__ if cls in _STATUS)


@contextmanager
def relayed_access_errors() -> Generator[None]:
    """Answer a refusal raised inside with its status, code, message and details; anything else passes through."""
    try:
        yield
    except AuthorizationServerError as error:
        raise RelayedHTTPError(
            status=access_error_status(error),
            error_code=error.code,
            message=error.message,
            details=error.details,
        ) from error


class ChallengeError(StrEnum):
    """The RFC 6750 error a 401 or 403 challenge names."""

    INVALID_TOKEN = "invalid_token"
    INSUFFICIENT_SCOPE = "insufficient_scope"


def challenge(
    spec: ResourceSpec,
    urls: AuthorizationUrls,
    *,
    served_path: str,
    error: ChallengeError | None = None,
    scope: str | None = None,
) -> str:
    """The ``WWW-Authenticate`` value of a resource served at ``served_path``; ``scope`` None asks for its default."""
    value = (
        f'Bearer resource_metadata="{urls.resource_metadata_url(served_path)}", scope="{scope or spec.default_scope}"'
    )
    if error is not None:
        value += f', error="{error}"'
    return value
