"""How routes answer for the authorization server: its refusals, the Console relay and a resource's 401 challenge."""

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from enum import StrEnum
from http import HTTPStatus

from libs.exception import RelayedHTTPError
from services.authorization_server.contracts import AuthorizationUrls, ResourceSpec
from services.authorization_server.errors import (
    AuthorizationServerError,
    ConnectionNotFoundError,
    ConsentNotAllowedError,
    InvalidAuthorizationRequestError,
    OAuthError,
    RegistrationClosedError,
    RegistrationThrottledError,
    ResourceUnavailableError,
)

_STATUS: Mapping[type[AuthorizationServerError], HTTPStatus] = {
    ResourceUnavailableError: HTTPStatus.NOT_FOUND,
    ConnectionNotFoundError: HTTPStatus.NOT_FOUND,
    InvalidAuthorizationRequestError: HTTPStatus.UNPROCESSABLE_ENTITY,
    ConsentNotAllowedError: HTTPStatus.FORBIDDEN,
    OAuthError: HTTPStatus.BAD_REQUEST,
    RegistrationClosedError: HTTPStatus.FORBIDDEN,
    RegistrationThrottledError: HTTPStatus.TOO_MANY_REQUESTS,
}


def status_for[E: Exception](error: E, statuses: Mapping[type[E], HTTPStatus]) -> HTTPStatus:
    """The status of the most specific class of ``error`` that ``statuses`` names."""
    return next(statuses[cls] for cls in type(error).__mro__ if cls in statuses)


def authorization_server_status(error: AuthorizationServerError) -> HTTPStatus:
    return status_for(error, _STATUS)


@contextmanager
def relayed_access_errors() -> Generator[None]:
    """Answer an ``AuthorizationServerError`` raised inside with its status, code, message and details.

    Any other exception passes through unchanged.
    """
    try:
        yield
    except AuthorizationServerError as error:
        raise RelayedHTTPError(
            status=authorization_server_status(error),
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
