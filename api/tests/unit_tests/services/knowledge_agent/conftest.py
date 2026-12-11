"""Fixtures over each test module's own knowledge-agent ``world``."""

from __future__ import annotations

import pytest

from tests.helpers.unit.knowledge_agent import World, issue_tokens


@pytest.fixture
def tokens(world: World) -> dict[str, str]:
    return issue_tokens(world)
