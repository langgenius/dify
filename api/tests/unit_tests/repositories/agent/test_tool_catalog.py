from typing import Never
from uuid import uuid4

import pytest

from core.tools.entities.tool_entities import ToolProviderType
from models.agent_config_entities import AgentSoulConfig
from repositories.agent.tool_catalog import AgentToolCatalogRepository
from services.agent.tool_parameters import ToolProblem
from services.agent.tool_validation import validate_tools


def _unexpected_session() -> Never:
    pytest.fail("An invalid UUID must be rejected before acquiring a database session")


@pytest.mark.parametrize("reference", ["not-a-uuid", "", "   "])
def test_rejects_mixed_app_ids_before_querying(reference: str) -> None:
    repository = AgentToolCatalogRepository(_unexpected_session)
    assert not repository.contains_apps("tenant", {str(uuid4()), reference})


@pytest.mark.parametrize("kind", [ToolProviderType.API, ToolProviderType.WORKFLOW])
@pytest.mark.parametrize("reference", ["not-a-uuid", "   "])
def test_invalid_provider_id_is_missing_without_a_query(kind: ToolProviderType, reference: str) -> None:
    repository = AgentToolCatalogRepository(_unexpected_session)
    assert repository.read("tenant", kind, reference) is None
    soul = AgentSoulConfig.model_validate(
        {
            "tools": {"dify_tools": [{"provider_type": kind, "provider_id": reference, "tool_name": "search"}]},
        }
    )
    (issue,) = validate_tools("tenant", soul, repository.read)
    assert issue.code == ToolProblem.PROVIDER
    assert issue.report()["retryable"] is False
