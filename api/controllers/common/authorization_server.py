"""How routes answer the authorization server's refusals: the HTTP status of each, and the Console relay."""

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from http import HTTPStatus

from libs.exception import RelayedHTTPError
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
