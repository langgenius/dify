from __future__ import annotations

import json
from pathlib import Path

from core.human_input_v2.im_integration.adapters import wecom as wecom_module

_FIXTURE_PATH = Path(__file__).parents[4] / "fixtures" / "im_provider" / "wecom" / "sanitized_protocol.json"


def _load_fixture() -> dict[str, object]:
    value = json.loads(_FIXTURE_PATH.read_text())
    assert isinstance(value, dict)
    return value


def test_sanitized_provider_responses_match_the_production_boundary_models() -> None:
    fixture = _load_fixture()
    credential_test = fixture["credential_test"]
    directory = fixture["directory"]
    message = fixture["message"]
    assert isinstance(credential_test, dict)
    assert isinstance(directory, dict)
    assert isinstance(message, dict)

    token = credential_test["token"]
    agent = credential_test["agent"]
    departments = directory["departments"]
    users = directory["users"]
    assert isinstance(token, dict)
    assert isinstance(agent, dict)
    assert isinstance(departments, dict)
    assert isinstance(users, dict)
    token_response = token["response"]
    agent_response = agent["response"]
    department_response = departments["response"]
    user_response = users["response"]
    message_response = message["response"]
    assert isinstance(token_response, dict)
    assert isinstance(agent_response, dict)
    assert isinstance(department_response, dict)
    assert isinstance(user_response, dict)
    assert isinstance(message_response, dict)
    department_body = department_response["body"]
    user_body = user_response["body"]
    assert isinstance(department_body, dict)
    assert isinstance(user_body, dict)

    wecom_module._AccessTokenResponse.model_validate(token_response["body"])
    wecom_module._AgentResponse.model_validate(agent_response["body"])
    wecom_module._DepartmentList.model_validate(department_body["department"])
    wecom_module._DirectoryUserList.model_validate(user_body["userlist"])
    wecom_module._MessageSendResponse.model_validate(message_response["body"])
