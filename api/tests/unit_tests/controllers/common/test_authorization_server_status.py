"""The HTTP status each authorization-server and knowledge-agent refusal is answered with."""

from __future__ import annotations

from http import HTTPStatus

import pytest

from controllers.common.authorization_server import authorization_server_status
from controllers.console.knowledge_fs.agent_access import knowledge_agent_status
from services.authorization_server.errors import (
    AuthorizationServerError,
    ConnectionNotFoundError,
    ConsentNotAllowedError,
    InvalidAuthorizationRequestError,
    OAuthError,
    OAuthErrorCode,
    RegistrationClosedError,
    RegistrationThrottledError,
    ResourceUnavailableError,
)
from services.knowledge_agent.errors import (
    AgentAccessDisabledError,
    AgentAccessUnavailableError,
    ConnectionPermissionDeniedError,
    GrantNotFoundError,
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
        (ConsentNotAllowedError("agent_access_disabled", "off"), HTTPStatus.FORBIDDEN),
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
    assert authorization_server_status(error) == status


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (AgentAccessUnavailableError(), HTTPStatus.NOT_FOUND),
        (GrantNotFoundError(), HTTPStatus.NOT_FOUND),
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
    assert knowledge_agent_status(error) == status
