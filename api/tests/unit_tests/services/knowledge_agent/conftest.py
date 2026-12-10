"""Fixtures over each test module's own knowledge-agent ``world``."""

from __future__ import annotations

import pytest

from tests.helpers.unit.knowledge_agent import World, issue_tokens


@pytest.fixture(autouse=True)
def _no_bearer_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("services.knowledge_agent.authentication.enforce_bearer_rate_limit", lambda _hash: None)
    monkeypatch.setattr("libs.oauth_bearer.enforce_bearer_rate_limit", lambda _hash: None)


@pytest.fixture
def tokens(world: World) -> dict[str, str]:
    return issue_tokens(world)
