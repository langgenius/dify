"""The HTTP status each authorization-server and knowledge-agent refusal is answered with."""

from __future__ import annotations

from http import HTTPStatus

import pytest

from controllers.common.authorization_server import _STATUS, access_error_status
from services.authorization_server.errors import (
    AuthorizationServerError,
    ConnectionNotFoundError,
    InvalidAuthorizationRequestError,
    OAuthError,
    OAuthErrorCode,
    RegistrationClosedError,
    RegistrationThrottledError,
    ResourceUnavailableError,
)
from services.knowledge_agent.errors import (
    AgentAccessDisabledError,
    ConnectionPermissionDeniedError,
    GrantNotFoundError,
    InvalidBearerError,
    InvalidKnowledgeBasesError,
    InvalidTokenExpiryError,
    InvalidTokenNameError,
    KnowledgeAgentError,
    KnowledgeBasesBlockedError,
)


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (ResourceUnavailableError(), HTTPStatus.NOT_FOUND),
        (ConnectionNotFoundError(), HTTPStatus.NOT_FOUND),
        (InvalidAuthorizationRequestError("invalid_client", "Unknown client"), HTTPStatus.UNPROCESSABLE_ENTITY),
        (OAuthError(OAuthErrorCode.INVALID_GRANT, "The authorization code is invalid"), HTTPStatus.BAD_REQUEST),
        (RegistrationClosedError(), HTTPStatus.FORBIDDEN),
        (
            RegistrationThrottledError(OAuthErrorCode.SLOW_DOWN, "Too many client registrations", retry_after=60),
            HTTPStatus.TOO_MANY_REQUESTS,
        ),
    ],
    ids=lambda value: type(value).__name__ if isinstance(value, Exception) else None,
)
def test_each_authorization_server_refusal_has_its_status(error: AuthorizationServerError, status: HTTPStatus) -> None:
    assert access_error_status(error) == status


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (GrantNotFoundError(), HTTPStatus.NOT_FOUND),
        (InvalidBearerError(), HTTPStatus.UNAUTHORIZED),
        (AgentAccessDisabledError(), HTTPStatus.FORBIDDEN),
        (ConnectionPermissionDeniedError("Only workspace admins can do this"), HTTPStatus.FORBIDDEN),
        (InvalidKnowledgeBasesError("Choose between 1 and 100 knowledge bases"), HTTPStatus.UNPROCESSABLE_ENTITY),
        (KnowledgeBasesBlockedError({"knowledge_base_ids": ["kb-board"]}), HTTPStatus.UNPROCESSABLE_ENTITY),
        (InvalidTokenNameError("Name is required"), HTTPStatus.UNPROCESSABLE_ENTITY),
        (InvalidTokenExpiryError("Expiry is out of range"), HTTPStatus.UNPROCESSABLE_ENTITY),
    ],
    ids=lambda value: type(value).__name__ if isinstance(value, Exception) else None,
)
def test_each_knowledge_agent_refusal_has_its_status(error: KnowledgeAgentError, status: HTTPStatus) -> None:
    assert access_error_status(error) == status


def _subclasses(base: type[AuthorizationServerError]) -> list[type[AuthorizationServerError]]:
    direct = base.__subclasses__()
    return direct + [nested for cls in direct for nested in _subclasses(cls)]


@pytest.mark.parametrize("refusal", _subclasses(AuthorizationServerError), ids=lambda cls: cls.__name__)
def test_every_refusal_class_has_a_status(refusal: type[AuthorizationServerError]) -> None:
    """A refusal class the table misses would answer 500 instead of its 4xx."""
    bases = (AuthorizationServerError, KnowledgeAgentError)
    assert refusal in bases or any(cls in _STATUS for cls in refusal.__mro__)
