"""How Console routes answer the authorization server's refusals."""

from collections.abc import Generator
from contextlib import contextmanager

from libs.exception import RelayedHTTPError
from services.authorization_server.contracts import AccessError


@contextmanager
def relayed_access_errors() -> Generator[None]:
    """Answer an ``AccessError`` raised inside with the status, code and details it carries.

    Any other exception passes through unchanged.
    """
    try:
        yield
    except AccessError as error:
        raise RelayedHTTPError(
            status=error.status, error_code=error.code, message=error.message, details=error.details or None
        ) from error
