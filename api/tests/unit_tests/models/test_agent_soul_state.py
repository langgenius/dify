from models.agent_soul_state import agent_soul_has_model
from services.entities.agent_entities import AgentSoulConfig
from tests.helpers.unit.agent_model_factories import agent_soul_with_model


def test_agent_soul_has_model() -> None:
    assert agent_soul_has_model(agent_soul_with_model()) is True
    assert agent_soul_has_model(AgentSoulConfig()) is False
