"""Composer candidate mutations recover receipts without overwriting newer edits."""

from http import HTTPStatus
from uuid import uuid4

import pytest
from sqlalchemy import select

from libs.datetime_utils import naive_utc_now
from models.agent import Agent, AgentConfigDraft, AgentConfigSnapshot, AgentKind, AgentScope, AgentSource
from models.agent_config_entities import AgentSoulConfig
from models.external_agent import ExternalAgentConnectionRevision, ExternalAgentHead
from repositories.agent.agent_app_repository import AgentAppRepository
from services.evaluation_service import EvaluationService
from tests.unit_tests.controllers.console.agent import test_agent_build_session as build_session_tests
from tests.unit_tests.controllers.console.agent import test_api_access as api_access_tests
from tests.unit_tests.controllers.console.agent.test_agent_build_session import BuildState
from tests.unit_tests.controllers.console.agent.test_api_access import Harness

harness = api_access_tests.harness
build_state = build_session_tests.build_state


def _external_agent(harness: Harness, *, tenant_id: str | None = None, enabled: bool = True) -> str:
    """Persist an actual connected External asset owned by the authenticated editor."""
    agent_id, revision_id = str(uuid4()), str(uuid4())
    tenant_id = tenant_id or harness.tenant_id
    with harness.sessions.begin() as session:
        session.add_all(
            [
                Agent(
                    id=agent_id,
                    tenant_id=tenant_id,
                    name=f"External {agent_id}",
                    scope=AgentScope.ROSTER,
                    source=AgentSource.ROSTER,
                    agent_kind=AgentKind.EXTERNAL_A2A,
                    created_by=harness.account_id,
                ),
                ExternalAgentHead(
                    agent_id=agent_id,
                    tenant_id=tenant_id,
                    active_connection_revision_id=revision_id,
                    enabled=enabled,
                ),
                ExternalAgentConnectionRevision(
                    id=revision_id,
                    tenant_id=tenant_id,
                    agent_id=agent_id,
                    endpoint="https://example.com/a2a",
                    interface_url="https://example.com/a2a",
                    auth_type="none",
                    credential_ciphertext=None,
                    agent_card={"name": "Connected agent"},
                    capabilities={},
                    fingerprint="a" * 64,
                    auth_check="not_checked",
                    created_by=harness.account_id,
                    verified_at=naive_utc_now(),
                ),
            ]
        )
    return agent_id


def _composer(harness: Harness, *, prompt: str = "Keep the original prompt.") -> str:
    """Seed only a published snapshot so GET still exercises draft-free reads."""
    agent_id, _ = harness.create_agent(name=f"Parent {uuid4()}")
    with harness.sessions.begin() as session:
        snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id,
            agent_id=agent_id,
            version=1,
            config_snapshot=AgentSoulConfig.model_validate({"prompt": {"system_prompt": prompt}}),
        )
        session.add(snapshot)
        session.flush()
        session.get_one(Agent, agent_id).active_config_snapshot_id = snapshot.id
    return f"/console/api/agent/{agent_id}/composer"


def _native_candidate(harness: Harness, *, published: bool = True) -> str:
    """Give an App-backed roster Agent a real snapshot and optional publish-visible audit edge."""
    agent_id, _ = harness.create_agent(name=f"Native {uuid4()}", published=published)
    with harness.sessions.begin() as session:
        agent = session.get_one(Agent, agent_id)
        snapshot = AgentConfigSnapshot(
            id=agent.active_config_snapshot_id or str(uuid4()),
            tenant_id=harness.tenant_id,
            agent_id=agent_id,
            version=1,
            config_snapshot=AgentSoulConfig(),
        )
        session.add(snapshot)
        agent.active_config_snapshot_id = snapshot.id
        agent.active_config_is_published = False
    return agent_id


def _add_payload(candidate_id: str, *, key: str, revision: str) -> dict[str, str]:
    """Return the narrow operation without accepting a replacement Soul."""
    return {
        "variant": "agent_app",
        "save_strategy": "add_call_agent",
        "candidate_agent_id": candidate_id,
        "idempotency_key": key,
        "expected_config_revision": revision,
    }


def _save_payload(soul: dict[str, object], *, revision: str | None) -> dict[str, object]:
    """Build a full draft save, optionally representing an older client."""
    result: dict[str, object] = {
        "variant": "agent_app",
        "save_strategy": "save_to_current_version",
        "agent_soul": soul,
    }
    if revision is not None:
        result["expected_config_revision"] = revision
    return result


@pytest.mark.parametrize(
    "invalid_overrides",
    [
        pytest.param({"candidate_agent_id": None}, id="missing-target"),
        pytest.param({"expected_config_revision": None}, id="missing-revision"),
        pytest.param({"idempotency_key": None}, id="missing-operation-key"),
        pytest.param({"idempotency_key": " "}, id="blank-operation-key"),
        pytest.param({"idempotency_key": "x" * 129}, id="oversized-operation-key"),
        pytest.param({"agent_soul": {"prompt": {"system_prompt": "Injected full save"}}}, id="mixed-soul-write"),
        pytest.param({"node_job": {}}, id="mixed-node-job-write"),
        pytest.param({"binding": {"binding_type": "roster_agent"}}, id="mixed-binding-write"),
        pytest.param({"save_strategy": "save_to_current_version"}, id="target-on-full-save"),
        pytest.param(
            {"save_strategy": "save_to_current_version", "candidate_agent_id": None, "candidate_kind": "dify"},
            id="target-kind-on-full-save",
        ),
    ],
)
def test_candidate_request_cannot_mix_narrow_add_and_full_save(
    harness: Harness, invalid_overrides: dict[str, object]
) -> None:
    """Reject an invalid operation before it can write the owner draft or record a receipt."""
    candidate_id = _external_agent(harness)
    path = _composer(harness)
    original = harness.client.get(path, headers=harness.headers).get_json()
    add = _add_payload(candidate_id, key="invalid-operation", revision=original["config_revision"])
    rejected = harness.client.put(path, headers=harness.headers, json={**add, **invalid_overrides})
    assert rejected.status_code == HTTPStatus.UNPROCESSABLE_ENTITY, rejected.get_json()
    after = harness.client.get(path, headers=harness.headers).get_json()
    assert after["agent_soul"] == original["agent_soul"]
    assert after["config_revision"] == original["config_revision"]
    assert after["candidate_operation"] is None


def test_candidate_add_cannot_change_the_kind_of_a_workspace_target(harness: Harness) -> None:
    """The submitted kind must match the actual target, even inside the admitted workspace."""
    candidate_id = _external_agent(harness)
    path = _composer(harness)
    original = harness.client.get(path, headers=harness.headers).get_json()
    add = _add_payload(candidate_id, key="wrong-kind", revision=original["config_revision"])
    rejected = harness.client.put(path, headers=harness.headers, json={**add, "candidate_kind": "dify"})
    assert rejected.status_code == HTTPStatus.BAD_REQUEST, rejected.get_json()
    after = harness.client.get(path, headers=harness.headers).get_json()
    assert after["agent_soul"]["call_agents"] == []
    assert after["config_revision"] == original["config_revision"]


def test_add_call_agent_recovery_returns_current_draft_without_reapplying(harness: Harness) -> None:
    """An uncertain response can recover its receipt while preserving later prompt edits."""
    candidate_id = _external_agent(harness)
    prompt = f"Keep [§agent:{candidate_id}:Connected agent§] exactly."
    path = _composer(harness, prompt=prompt)
    initial = harness.client.get(path, headers=harness.headers).get_json()
    operation = _add_payload(candidate_id, key="response-lost", revision=initial["config_revision"])
    first = harness.client.put(path, headers=harness.headers, json=operation)
    assert first.status_code == HTTPStatus.OK, first.get_json()
    added = first.get_json()
    assert added["agent_soul"]["prompt"]["system_prompt"] == prompt
    assert added["agent_soul"]["call_agents"] == [{"agent_id": candidate_id, "kind": "external"}]
    assert added["candidate_operation"]["applied"] is True

    edited = harness.client.put(
        path,
        headers=harness.headers,
        json=_save_payload({"prompt": {"system_prompt": "A later edit"}}, revision=added["config_revision"]),
    )
    assert edited.status_code == HTTPStatus.OK, edited.get_json()
    latest = edited.get_json()
    assert latest["agent_soul"]["call_agents"] == added["agent_soul"]["call_agents"]
    replay = harness.client.put(path, headers=harness.headers, json=operation)
    assert replay.status_code == HTTPStatus.OK, replay.get_json()
    recovered = replay.get_json()
    assert recovered["config_revision"] == latest["config_revision"]
    assert recovered["agent_soul"] == latest["agent_soul"]
    assert recovered["candidate_operation"] == added["candidate_operation"]


@pytest.mark.parametrize("legacy", [False, True], ids=["stale-revision", "missing-revision"])
def test_full_composer_save_cannot_overwrite_a_managed_candidate_add(harness: Harness, legacy: bool) -> None:
    """Both stale and unversioned full saves preserve a committed candidate operation."""
    candidate_id = _external_agent(harness)
    path = _composer(harness)
    initial = harness.client.get(path, headers=harness.headers).get_json()
    added = harness.client.put(
        path,
        headers=harness.headers,
        json=_add_payload(candidate_id, key="manage-draft", revision=initial["config_revision"]),
    ).get_json()
    stale = harness.client.put(
        path,
        headers=harness.headers,
        json=_save_payload(
            {"prompt": {"system_prompt": "Stale replacement"}, "call_agents": []},
            revision=None if legacy else initial["config_revision"],
        ),
    )
    assert stale.status_code == HTTPStatus.CONFLICT, stale.get_json()
    current = harness.client.get(path, headers=harness.headers).get_json()
    assert current["config_revision"] == added["config_revision"]
    assert current["agent_soul"] == added["agent_soul"]


@pytest.mark.parametrize("duplicate_first", [False, True], ids=["applied-add", "membership-no-op"])
def test_recovered_add_never_restores_an_explicitly_removed_candidate(harness: Harness, duplicate_first: bool) -> None:
    """A removal wins over replay of either an applied Add or a committed duplicate Add."""
    candidate_id = _external_agent(harness)
    path = _composer(harness)
    initial = harness.client.get(path, headers=harness.headers).get_json()
    operation = _add_payload(candidate_id, key="original-add", revision=initial["config_revision"])
    added = harness.client.put(path, headers=harness.headers, json=operation).get_json()
    if duplicate_first:
        operation = _add_payload(candidate_id, key="duplicate-add", revision=added["config_revision"])
        duplicate = harness.client.put(path, headers=harness.headers, json=operation)
        assert duplicate.status_code == HTTPStatus.OK, duplicate.get_json()
        added = duplicate.get_json()
        assert added["candidate_operation"]["applied"] is False
    removed = harness.client.put(
        path,
        headers=harness.headers,
        json=_save_payload(
            {"call_agents": [], "prompt": {"system_prompt": "After removal"}}, revision=added["config_revision"]
        ),
    )
    assert removed.status_code == HTTPStatus.OK, removed.get_json()
    after_removal = removed.get_json()
    assert after_removal["agent_soul"]["call_agents"] == []
    stale_save = harness.client.put(
        path,
        headers=harness.headers,
        json=_save_payload(added["agent_soul"], revision=added["config_revision"]),
    )
    assert stale_save.status_code == HTTPStatus.CONFLICT, stale_save.get_json()
    recovered = harness.client.put(path, headers=harness.headers, json=operation)
    assert recovered.status_code == HTTPStatus.OK, recovered.get_json()
    state = recovered.get_json()
    assert state["agent_soul"] == after_removal["agent_soul"]
    assert state["config_revision"] == after_removal["config_revision"]
    assert state["candidate_operation"] == added["candidate_operation"]


def test_full_composer_payload_validates_additions_and_enters_revision_management(harness: Harness) -> None:
    """Explicit workspace selection can add a valid target, then requires revision-aware saves."""
    candidate_id = _external_agent(harness)
    path = _composer(harness)
    initial = harness.client.get(path, headers=harness.headers).get_json()
    response = harness.client.put(
        path,
        headers=harness.headers,
        json=_save_payload(
            {"call_agents": [{"agent_id": candidate_id, "kind": "external"}]},
            revision=initial["config_revision"],
        ),
    )
    assert response.status_code == HTTPStatus.OK, response.get_json()
    current = harness.client.get(path, headers=harness.headers).get_json()
    assert current["agent_soul"]["call_agents"] == [{"agent_id": candidate_id, "kind": "external"}]
    assert current["config_revision"] != initial["config_revision"]
    stale = harness.client.put(path, headers=harness.headers, json=_save_payload({}, revision=None))
    assert stale.status_code == HTTPStatus.CONFLICT


def test_native_add_receipt_binds_kind_and_rejects_self_or_unpublished_targets(harness: Harness) -> None:
    """A dirty published target is usable, while replay type changes and unpublished/self targets are rejected."""
    candidate_id = _native_candidate(harness)
    path = _composer(harness)
    initial = harness.client.get(path, headers=harness.headers).get_json()
    payload = {
        **_add_payload(candidate_id, key="native-add", revision=initial["config_revision"]),
        "candidate_kind": "dify",
    }
    added_response = harness.client.put(path, headers=harness.headers, json=payload)
    assert added_response.status_code == HTTPStatus.OK, added_response.get_json()
    added = added_response.get_json()
    assert added["agent_soul"]["call_agents"] == [{"agent_id": candidate_id, "kind": "dify"}]
    assert added["candidate_operation"]["candidate_kind"] == "dify"
    conflict = harness.client.put(path, headers=harness.headers, json={**payload, "candidate_kind": "external"})
    assert conflict.status_code == HTTPStatus.CONFLICT
    for target in (initial["agent"]["id"], _native_candidate(harness, published=False)):
        rejected = harness.client.put(
            path,
            headers=harness.headers,
            json={
                **_add_payload(target, key=str(uuid4()), revision=added["config_revision"]),
                "candidate_kind": "dify",
            },
        )
        assert rejected.status_code == HTTPStatus.BAD_REQUEST
    assert harness.client.get(path, headers=harness.headers).get_json()["config_revision"] == added["config_revision"]


def test_new_mentions_deduplicate_and_old_unresolved_mentions_do_not_readd(harness: Harness) -> None:
    """Only a new textual @ occurrence selects a target after an explicit removal."""
    candidate_id = _native_candidate(harness)
    path = _composer(harness)
    token = f"[§agent:{candidate_id}:Native§]"
    prompt = f"Use {token} then {token}"
    first = harness.client.put(
        path,
        headers=harness.headers,
        json=_save_payload({"prompt": {"system_prompt": prompt}, "allow_temporary_agents": True}, revision="0"),
    )
    assert first.status_code == HTTPStatus.OK, first.get_json()
    added = first.get_json()
    assert added["agent_soul"]["call_agents"] == [{"agent_id": candidate_id, "kind": "dify"}]
    removed = harness.client.put(
        path,
        headers=harness.headers,
        json=_save_payload({"prompt": {"system_prompt": prompt}, "call_agents": []}, revision=added["config_revision"]),
    ).get_json()
    assert removed["agent_soul"]["call_agents"] == []
    assert removed["agent_soul"]["allow_temporary_agents"] is True
    assert removed["invalid_call_agent_ids"] == [candidate_id]
    unchanged = harness.client.put(
        path,
        headers=harness.headers,
        json=_save_payload({"prompt": {"system_prompt": "New prose. " + prompt}}, revision=removed["config_revision"]),
    ).get_json()
    assert unchanged["agent_soul"]["call_agents"] == []
    assert unchanged["invalid_call_agent_ids"] == [candidate_id]
    selected_again = harness.client.put(
        path,
        headers=harness.headers,
        json=_save_payload({"prompt": {"system_prompt": prompt + " " + token}}, revision=unchanged["config_revision"]),
    )
    assert selected_again.status_code == HTTPStatus.OK, selected_again.get_json()
    assert selected_again.get_json()["agent_soul"]["call_agents"] == [{"agent_id": candidate_id, "kind": "dify"}]


@pytest.mark.parametrize("change", ["candidate", "temporary", "mention"])
def test_first_delegation_write_requires_revision_and_rejection_changes_nothing(harness: Harness, change: str) -> None:
    """Delegation cannot start via a legacy revisionless full save."""
    candidate_id = _external_agent(harness)
    path = _composer(harness)
    options: dict[str, dict[str, object]] = {
        "candidate": {"call_agents": [{"agent_id": candidate_id, "kind": "external"}]},
        "temporary": {"allow_temporary_agents": True},
        "mention": {"prompt": {"system_prompt": f"[§agent:{candidate_id}:External§]"}},
    }
    soul = options[change]
    before = harness.client.get(path, headers=harness.headers).get_json()
    response = harness.client.put(path, headers=harness.headers, json=_save_payload(soul, revision=None))
    assert response.status_code == HTTPStatus.CONFLICT
    after = harness.client.get(path, headers=harness.headers).get_json()
    assert after["agent_soul"] == before["agent_soul"]
    assert after["config_revision"] == before["config_revision"]


def test_generic_external_selection_reuses_workspace_policy_and_malformed_mention_is_safe(harness: Harness) -> None:
    """Workspace selection can use another connector's enabled asset; narrow Connect add retains actor restriction."""
    candidate_id = _external_agent(harness)
    with harness.sessions.begin() as session:
        session.get_one(Agent, candidate_id).created_by = str(uuid4())
    path = _composer(harness)
    selected = harness.client.put(
        path,
        headers=harness.headers,
        json=_save_payload({"call_agents": [{"agent_id": candidate_id, "kind": "external"}]}, revision="0"),
    )
    assert selected.status_code == HTTPStatus.OK, selected.get_json()
    revision = selected.get_json()["config_revision"]
    narrow = harness.client.put(
        path, headers=harness.headers, json=_add_payload(candidate_id, key="connect", revision=revision)
    )
    assert narrow.status_code == HTTPStatus.BAD_REQUEST
    malformed = harness.client.put(
        path,
        headers=harness.headers,
        json=_save_payload({"prompt": {"system_prompt": "[§agent:not-a-uuid:Unknown§]"}}, revision=revision),
    )
    assert malformed.status_code == HTTPStatus.BAD_REQUEST
    assert harness.client.get(path, headers=harness.headers).get_json()["config_revision"] == revision


@pytest.mark.parametrize("kind", ["missing", "foreign", "disabled"])
def test_unavailable_candidate_does_not_write_a_draft_or_consume_the_operation(harness: Harness, kind: str) -> None:
    """Rejected candidate resolution leaves the draft-free Composer at its original revision."""
    candidate_id = (
        str(uuid4())
        if kind == "missing"
        else _external_agent(harness, tenant_id=str(uuid4()) if kind == "foreign" else None, enabled=kind != "disabled")
    )
    path = _composer(harness)
    initial = harness.client.get(path, headers=harness.headers).get_json()
    response = harness.client.put(
        path,
        headers=harness.headers,
        json=_add_payload(candidate_id, key="rejected-add", revision=initial["config_revision"]),
    )
    assert response.status_code == HTTPStatus.BAD_REQUEST, response.get_json()
    current = harness.client.get(path, headers=harness.headers).get_json()
    assert current["draft"] is None
    assert current["config_revision"] == initial["config_revision"]
    assert current["agent_soul"] == initial["agent_soul"]


def test_add_receipts_are_scoped_to_the_parent_and_reject_changed_requests(harness: Harness) -> None:
    """The same key is independent per Parent, but cannot target another asset in one scope."""
    first_candidate, second_candidate = _external_agent(harness), _external_agent(harness)
    first_path, second_path = _composer(harness), _composer(harness)
    initial = harness.client.get(first_path, headers=harness.headers).get_json()
    operation = _add_payload(first_candidate, key="parent-scoped-key", revision=initial["config_revision"])
    original = harness.client.put(first_path, headers=harness.headers, json=operation)
    assert original.status_code == HTTPStatus.OK, original.get_json()
    changed = harness.client.put(
        first_path, headers=harness.headers, json={**operation, "candidate_agent_id": second_candidate}
    )
    assert changed.status_code == HTTPStatus.CONFLICT, changed.get_json()
    independent = harness.client.put(second_path, headers=harness.headers, json=operation)
    assert independent.status_code == HTTPStatus.OK, independent.get_json()
    with harness.sessions() as session:
        drafts = session.scalars(select(AgentConfigDraft).where(AgentConfigDraft.tenant_id == harness.tenant_id)).all()
        assert len(drafts) == 2
        assert all(
            draft.config_snapshot_dict["call_agents"] == [{"agent_id": first_candidate, "kind": "external"}]
            for draft in drafts
        )


@pytest.mark.parametrize("removed", [False, True], ids=["preserve-added", "preserve-removal"])
def test_builder_apply_keeps_latest_shared_candidates_and_advances_revision(
    harness: Harness, build_state: BuildState, removed: bool
) -> None:
    """An older Builder draft cannot erase an addition or restore an explicit removal."""
    candidate_id = _external_agent(harness)
    path = f"/console/api/agent/{build_state.agent_id}/composer"
    initial = harness.client.get(path, headers=harness.headers).get_json()
    added = harness.client.put(
        path,
        headers=harness.headers,
        json=_add_payload(candidate_id, key="before-builder-apply", revision=initial["config_revision"]),
    )
    assert added.status_code == HTTPStatus.OK, added.get_json()
    added_state = added.get_json()
    if removed:
        with harness.sessions.begin() as session:
            private = session.get_one(AgentConfigDraft, build_state.draft_id)
            private.config_snapshot = AgentSoulConfig.model_validate(added_state["agent_soul"])
        removed_response = harness.client.put(
            path,
            headers=harness.headers,
            json=_save_payload({"call_agents": []}, revision=added_state["config_revision"]),
        )
        assert removed_response.status_code == HTTPStatus.OK, removed_response.get_json()
    before_apply = harness.client.get(path, headers=harness.headers).get_json()
    repository = AgentAppRepository(
        session_factory=harness.sessions,
        stage_evaluation_cleanup=EvaluationService.stage_target_evaluation_cleanup,
    )
    source = repository.prepare_build_apply(
        tenant_id=harness.tenant_id, agent_id=build_state.agent_id, account_id=harness.account_id
    )
    repository.commit_build_apply(
        tenant_id=harness.tenant_id,
        agent_id=build_state.agent_id,
        account_id=harness.account_id,
        source=source,
        snapshot=None,
    )
    after_apply = harness.client.get(path, headers=harness.headers).get_json()
    assert after_apply["agent_soul"]["call_agents"] == before_apply["agent_soul"]["call_agents"]
    assert after_apply["config_revision"] != before_apply["config_revision"]
    stale = harness.client.put(
        path,
        headers=harness.headers,
        json=_save_payload(before_apply["agent_soul"], revision=before_apply["config_revision"]),
    )
    assert stale.status_code == HTTPStatus.CONFLICT, stale.get_json()
