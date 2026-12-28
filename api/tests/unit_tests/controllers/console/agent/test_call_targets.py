"""Exercise both Console catalog entrypoints with the production repositories."""

from http import HTTPStatus

import pytest
from sqlalchemy import Engine, event
from sqlalchemy.exc import OperationalError

from models.agent import Agent, AgentConfigSnapshot, AgentStatus
from tests.unit_tests.controllers.console.agent import test_api_access as api_access_tests
from tests.unit_tests.controllers.console.agent.test_api_access import Harness, NodeComposerTarget
from tests.unit_tests.controllers.console.agent.test_composer import _composer, _native_candidate
from tests.unit_tests.controllers.console.agent.test_workflow_composer_candidates import _inline_composer

harness = api_access_tests.harness
node_composer_target = api_access_tests.node_composer_target


@pytest.mark.parametrize(
    ("variant", "node_composer_target"),
    [("agent_app", "workflow"), ("workflow", "workflow")],
    indirect=["node_composer_target"],
)
def test_call_target_pages_cards_and_saved_states(
    harness: Harness, node_composer_target: NodeComposerTarget, variant: str
) -> None:
    """Separate exact statuses from pagination and hide Cards when the release retires."""
    candidate_id = _native_candidate(harness)
    with harness.sessions.begin() as session:
        agent = session.get_one(Agent, candidate_id)
        agent.active_config_has_model = True
        version_id = agent.active_config_snapshot_id
        assert version_id is not None
        session.get_one(AgentConfigSnapshot, version_id).summary = "Published catalog description"

    if variant == "workflow":
        composer_path = node_composer_target.path
        parent = _inline_composer(harness, node_composer_target)
    else:
        composer_path = _composer(harness)
        parent = harness.client.get(composer_path, headers=harness.headers).get_json()

    add = harness.client.put(
        composer_path,
        headers=harness.headers,
        json={
            "variant": variant,
            "save_strategy": "add_call_agent",
            "candidate_agent_id": candidate_id,
            "candidate_kind": "dify",
            "idempotency_key": "initial-add",
            "expected_config_revision": parent["config_revision"],
        },
    )
    assert add.status_code == HTTPStatus.OK, add.get_json()
    path = composer_path + "/call-agents"
    identity = {"kind": "dify", "id": candidate_id}
    page = harness.client.get(f"{path}?kind=dify&limit=1", headers=harness.headers)
    assert page.status_code == HTTPStatus.OK, page.get_json()
    assert page.get_json()["items"] == [
        {"target": identity, "name": page.get_json()["items"][0]["name"], "version_id": version_id}
    ]
    filtered = harness.client.get(f"{path}?keyword=not-a-matching-name", headers=harness.headers)
    assert filtered.status_code == HTTPStatus.OK, filtered.get_json()
    assert filtered.get_json()["items"] == []

    references_path = path + "/references"
    references = harness.client.get(references_path, headers=harness.headers)
    assert references.status_code == HTTPStatus.OK, references.get_json()
    [reference] = references.get_json()["items"]
    assert reference["target"] == identity
    assert reference["state"] == "available"
    assert reference["version_id"] == version_id

    card_path = f"{path}/dify/{candidate_id}/card"
    card_response = harness.client.get(card_path, headers=harness.headers)
    assert card_response.status_code == HTTPStatus.OK, card_response.get_json()
    card = card_response.get_json()["card"]
    assert card["description"] == "Published catalog description"
    assert card["version_id"] == version_id
    assert "config_snapshot" not in card
    assert "agent_soul" not in card

    with harness.sessions.begin() as session:
        session.get_one(Agent, candidate_id).status = AgentStatus.ARCHIVED
    archived = harness.client.get(references_path, headers=harness.headers)
    assert archived.status_code == HTTPStatus.OK, archived.get_json()
    [unavailable] = archived.get_json()["items"]
    assert unavailable["target"] == identity
    assert unavailable["state"] == "deleted"
    assert unavailable["name"] == reference["name"]
    inaccessible = harness.client.get(card_path, headers=harness.headers)
    assert inaccessible.status_code == HTTPStatus.NOT_FOUND, inaccessible.get_json()
    assert inaccessible.get_json()["code"] == "not_found"


def test_candidate_storage_failure_returns_generic_retryable_status(harness: Harness, sqlite_engine: Engine) -> None:
    """The HTTP contract keeps a database read failure distinct from an opaque missing target."""
    path = _composer(harness) + "/call-agents?kind=dify"

    def break_catalog_query(_connection: object, _cursor: object, statement: str, *_rest: object) -> None:
        if "JOIN agent_config_snapshots" in statement:
            raise OperationalError(statement, None, RuntimeError("artificial catalog read failure"))

    event.listen(sqlite_engine, "before_cursor_execute", break_catalog_query)
    try:
        response = harness.client.get(path, headers=harness.headers)
    finally:
        event.remove(sqlite_engine, "before_cursor_execute", break_catalog_query)
    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE, response.get_json()
    assert response.get_json()["code"] == "internal_server_error"
    assert "artificial catalog read failure" not in response.get_data(as_text=True)
