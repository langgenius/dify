"""The HTTP status each authorization-server and knowledge-agent refusal is answered with."""

from __future__ import annotations

import pytest

from controllers.common.authorization_server import _STATUS
from services.authorization_server.errors import (
    AuthorizationServerError,
)
from services.knowledge_agent.errors import (
    KnowledgeAgentError,
)


def _subclasses(base: type[AuthorizationServerError]) -> list[type[AuthorizationServerError]]:
    direct = base.__subclasses__()
    return direct + [nested for cls in direct for nested in _subclasses(cls)]


@pytest.mark.parametrize("refusal", _subclasses(AuthorizationServerError), ids=lambda cls: cls.__name__)
def test_every_refusal_class_has_a_status(refusal: type[AuthorizationServerError]) -> None:
    """A refusal class the table misses would answer 500 instead of its 4xx."""
    bases = (AuthorizationServerError, KnowledgeAgentError)
    assert refusal in bases or any(cls in _STATUS for cls in refusal.__mro__)
