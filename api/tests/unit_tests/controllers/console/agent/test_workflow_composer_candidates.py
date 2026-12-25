"""Workflow candidate retries exercise the admitted Composer API and real persistence."""

from collections.abc import Iterator
from http import HTTPStatus
from typing import TypedDict
from uuid import uuid4

import pytest
from celery import Celery
from celery import current_app as current_celery_app
from pydantic import JsonValue, TypeAdapter
from sqlalchemy import func, select

from core.workflow.nodes.agent_v2.validators import WorkflowAgentNodeValidationError
from libs.datetime_utils import naive_utc_now
from models.agent import (
    Agent,
    AgentConfigSnapshot,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.composer_candidate import ComposerCandidateOperation, ComposerDraftRevision
from models.external_agent import ExternalAgentConnectionRevision, ExternalAgentHead
from models.workflow import Workflow
from repositories.agent.composer_candidate_repository import (
    advance_composer_revision,
    agent_composer_scope,
    read_composer_revision,
    workflow_composer_scope,
)
from services.agent.workflow_publish_service import WorkflowAgentPublishService
from tests.unit_tests.controllers.console.agent.test_api_access import Harness, NodeComposerTarget
from tests.unit_tests.controllers.console.agent.test_composer import _native_candidate

pytest_plugins = ("tests.unit_tests.controllers.console.agent.test_api_access",)


@pytest.fixture
def composer_memory_broker() -> Iterator[None]:
    """Use upstream's real in-memory task broker for post-commit cleanup notifications."""
    restore = current_celery_app.set_current
    broker = Celery("composer-incarnation-test", broker="memory://")
    broker.conf.update(task_always_eager=False, task_ignore_result=True, task_publish_retry=False)
    try:
        yield
    finally:
        restore()
        broker.close()


def _external_candidate(harness: Harness) -> str:
    """Persist a saved External asset in the admitted editor's workspace."""
    with harness.sessions.begin() as session:
        agent = Agent(
            tenant_id=harness.tenant_id,
            name=f"Connected External Agent {uuid4()}",
            agent_kind=AgentKind.EXTERNAL_A2A,
            scope=AgentScope.ROSTER,
            source=AgentSource.ROSTER,
            created_by=harness.account_id,
        )
        session.add(agent)
        session.flush()
        revision_id = str(uuid4())
        session.add_all(
            [
                ExternalAgentHead(
                    tenant_id=harness.tenant_id, agent_id=agent.id, active_connection_revision_id=revision_id
                ),
                ExternalAgentConnectionRevision(
                    id=revision_id,
                    tenant_id=harness.tenant_id,
                    agent_id=agent.id,
                    endpoint="https://external.example.test",
                    interface_url="https://external.example.test/a2a/v1",
                    auth_type="none",
                    credential_ciphertext=None,
                    agent_card={"name": "Connected External Agent"},
                    capabilities={},
                    fingerprint="candidate-test",
                    auth_check="not_required",
                    created_by=harness.account_id,
                    verified_at=naive_utc_now(),
                ),
            ]
        )
        return agent.id


class _InlineAgent(TypedDict):
    id: str


class _InlineBinding(TypedDict):
    id: str
    current_snapshot_id: str


class _InlineState(TypedDict):
    config_revision: str
    agent_soul: dict[str, JsonValue]
    node_job: dict[str, JsonValue]
    agent: _InlineAgent
    binding: _InlineBinding


_INLINE_STATE = TypeAdapter(_InlineState)


def _inline_composer(harness: Harness, target: NodeComposerTarget) -> _InlineState:
    """Create an inline config through the same ordinary PUT that later edits use."""
    response = harness.client.put(
        target.path,
        headers=harness.headers,
        json={
            "variant": "workflow",
            "save_strategy": "node_job_only",
            "agent_soul": {"prompt": {"system_prompt": "Preserve this prompt"}, "config_note": "Preserve this note"},
            "node_job": {"workflow_prompt": "Preserve the node task"},
        },
    )
    assert response.status_code == HTTPStatus.OK, response.get_json()
    return _INLINE_STATE.validate_python(response.get_json(), strict=True)


def _add_payload(candidate_id: str, revision: str, key: str = "connect-and-add") -> dict[str, object]:
    return {
        "variant": "workflow",
        "save_strategy": "add_call_agent",
        "candidate_agent_id": candidate_id,
        "idempotency_key": key,
        "expected_config_revision": revision,
    }


def _snapshot_count(harness: Harness, agent_id: str) -> int:
    with harness.sessions() as session:
        return (
            session.scalar(
                select(func.count()).select_from(AgentConfigSnapshot).where(AgentConfigSnapshot.agent_id == agent_id)
            )
            or 0
        )


def test_inline_new_mentions_and_temporary_flag_require_revision_and_preserve_node_task(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    """The Workflow owner persists delegation once without copying it into the node's task."""
    initial = _inline_composer(harness, node_composer_target)
    candidate_id = _native_candidate(harness)
    prompt = f"[§agent:{candidate_id}:Native§] [§agent:{candidate_id}:Native§]"
    payload = {
        "variant": "workflow",
        "save_strategy": "node_job_only",
        "agent_soul": {"prompt": {"system_prompt": prompt}, "allow_temporary_agents": True},
    }
    denied = harness.client.put(node_composer_target.path, headers=harness.headers, json=payload)
    assert denied.status_code == HTTPStatus.CONFLICT
    saved = harness.client.put(
        node_composer_target.path,
        headers=harness.headers,
        json={**payload, "expected_config_revision": initial["config_revision"]},
    )
    assert saved.status_code == HTTPStatus.OK, saved.get_json()
    state = saved.get_json()
    assert state["agent_soul"]["call_agents"] == [{"agent_id": candidate_id, "kind": "dify"}]
    assert state["agent_soul"]["allow_temporary_agents"] is True
    assert state["node_job"] == initial["node_job"]
    removed = harness.client.put(
        node_composer_target.path,
        headers=harness.headers,
        json={
            **payload,
            "expected_config_revision": state["config_revision"],
            "agent_soul": {"prompt": {"system_prompt": prompt}, "call_agents": []},
        },
    )
    assert removed.status_code == HTTPStatus.OK, removed.get_json()
    assert removed.get_json()["agent_soul"]["call_agents"] == []
    assert removed.get_json()["agent_soul"]["allow_temporary_agents"] is True
    assert removed.get_json()["invalid_call_agent_ids"] == [candidate_id]


def test_inline_native_add_receipt_rejects_kind_reuse(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    """The binding-scoped Add operation includes target type in its durable request identity."""
    initial = _inline_composer(harness, node_composer_target)
    candidate_id = _native_candidate(harness)
    payload = {**_add_payload(candidate_id, initial["config_revision"]), "candidate_kind": "dify"}
    response = harness.client.put(node_composer_target.path, headers=harness.headers, json=payload)
    assert response.status_code == HTTPStatus.OK, response.get_json()
    added = response.get_json()
    assert added["candidate_operation"]["candidate_kind"] == "dify"
    assert added["agent_soul"]["call_agents"] == [{"agent_id": candidate_id, "kind": "dify"}]
    replay = harness.client.put(
        node_composer_target.path, headers=harness.headers, json={**payload, "candidate_kind": "external"}
    )
    assert replay.status_code == HTTPStatus.CONFLICT
    assert (
        harness.client.get(node_composer_target.path, headers=harness.headers).get_json()["config_revision"]
        == added["config_revision"]
    )


def test_inline_validation_uses_new_and_preserved_merged_candidates(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    """Warnings reflect inferred and preserved candidates rather than the unmerged request defaults."""
    target = node_composer_target
    initial = _inline_composer(harness, target)
    candidate_id = _external_candidate(harness)
    prompt = f"[§agent:{candidate_id}:Connected§]"
    revision = initial["config_revision"]
    for text in (prompt, "New prose. " + prompt):
        response = harness.client.put(
            target.path,
            headers=harness.headers,
            json={
                "variant": "workflow",
                "save_strategy": "node_job_only",
                "expected_config_revision": revision,
                "agent_soul": {"prompt": {"system_prompt": text}},
            },
        )
        assert response.status_code == HTTPStatus.OK, response.get_json()
        saved = response.get_json()
        assert saved["agent_soul"]["call_agents"] == [{"agent_id": candidate_id, "kind": "external"}]
        assert saved["validation"]["warnings"] == []
        assert saved["invalid_call_agent_ids"] == []
        revision = saved["config_revision"]


@pytest.mark.usefixtures("composer_backends", "composer_memory_broker")
def test_start_scratch_reused_binding_id_fences_old_add_but_recovers_its_receipt(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    """A replacement inline incarnation retains removals despite an original Add retry."""
    target = node_composer_target
    initial = _inline_composer(harness, target)
    candidate_id = _external_candidate(harness)
    original = _add_payload(candidate_id, initial["config_revision"])
    response = harness.client.put(target.path, headers=harness.headers, json=original)
    assert response.status_code == HTTPStatus.OK, response.get_json()
    added = response.get_json()
    roster = harness.client.put(
        target.path,
        headers=harness.headers,
        json={
            "variant": "workflow",
            "save_strategy": "save_to_roster",
            "soul_lock": {"locked": False},
            "new_agent_name": f"Replaced source {uuid4()}",
            "agent_soul": added["agent_soul"],
            "expected_config_revision": added["config_revision"],
        },
    )
    assert roster.status_code == HTTPStatus.OK, roster.get_json()
    scratch = harness.client.put(
        target.path,
        headers=harness.headers,
        json={
            "variant": "workflow",
            "save_strategy": "node_job_only",
            "binding": {"binding_type": "inline_agent"},
            "soul_lock": {"locked": False},
            "agent_soul": {"prompt": {"system_prompt": "New inline incarnation"}},
            "expected_config_revision": roster.get_json()["config_revision"],
        },
    )
    assert scratch.status_code == HTTPStatus.OK, scratch.get_json()
    current = scratch.get_json()
    assert current["binding"]["id"] == initial["binding"]["id"]
    assert current["agent"]["id"] != initial["agent"]["id"]
    assert current["config_revision"] != added["config_revision"]
    assert current["agent_soul"]["call_agents"] == []
    replay = harness.client.put(target.path, headers=harness.headers, json=original)
    assert replay.status_code == HTTPStatus.OK, replay.get_json()
    assert replay.get_json()["candidate_operation"] == added["candidate_operation"]
    assert replay.get_json()["agent_soul"]["call_agents"] == []
    assert replay.get_json()["config_revision"] == current["config_revision"]
    stale = harness.client.put(
        target.path,
        headers=harness.headers,
        json=_add_payload(candidate_id, added["config_revision"], key="unknown-old-incarnation"),
    )
    assert stale.status_code == HTTPStatus.CONFLICT


def test_inline_add_replay_cas_and_later_remove_share_the_real_api(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    """A stale full save cannot erase Add, and replay cannot undo a later explicit removal."""
    target = node_composer_target
    initial = _inline_composer(harness, target)
    candidate_id = _external_candidate(harness)
    add = _add_payload(candidate_id, initial["config_revision"])
    added_response = harness.client.put(target.path, headers=harness.headers, json=add)
    assert added_response.status_code == HTTPStatus.OK, added_response.get_json()
    added = added_response.get_json()
    assert added["agent_soul"]["call_agents"] == [{"agent_id": candidate_id, "kind": "external"}]
    assert added["agent_soul"]["prompt"] == initial["agent_soul"]["prompt"]
    assert added["agent_soul"]["config_note"] == initial["agent_soul"]["config_note"]
    assert added["node_job"] == initial["node_job"]
    count_after_add = _snapshot_count(harness, initial["agent"]["id"])

    replay = harness.client.put(target.path, headers=harness.headers, json=add)
    assert replay.status_code == HTTPStatus.OK, replay.get_json()
    assert replay.get_json()["candidate_operation"] == added["candidate_operation"]
    assert replay.get_json()["config_revision"] == added["config_revision"]
    assert _snapshot_count(harness, initial["agent"]["id"]) == count_after_add

    stale = harness.client.put(
        target.path,
        headers=harness.headers,
        json={
            "variant": "workflow",
            "save_strategy": "node_job_only",
            "expected_config_revision": initial["config_revision"],
            "agent_soul": initial["agent_soul"],
        },
    )
    assert stale.status_code == HTTPStatus.CONFLICT, stale.get_json()
    assert _snapshot_count(harness, initial["agent"]["id"]) == count_after_add

    omitted = harness.client.put(
        target.path,
        headers=harness.headers,
        json={
            "variant": "workflow",
            "save_strategy": "node_job_only",
            "expected_config_revision": added["config_revision"],
            "agent_soul": {"prompt": {"system_prompt": "A newer prompt"}},
        },
    )
    assert omitted.status_code == HTTPStatus.OK, omitted.get_json()
    current = omitted.get_json()
    assert current["agent_soul"]["call_agents"] == added["agent_soul"]["call_agents"]
    removed = harness.client.put(
        target.path,
        headers=harness.headers,
        json={
            "variant": "workflow",
            "save_strategy": "node_job_only",
            "expected_config_revision": current["config_revision"],
            "agent_soul": {**current["agent_soul"], "call_agents": []},
        },
    )
    assert removed.status_code == HTTPStatus.OK, removed.get_json()
    removed_state = removed.get_json()
    with harness.sessions.begin() as session:
        session.get_one(ExternalAgentHead, candidate_id).enabled = False

    replay_after_remove = harness.client.put(target.path, headers=harness.headers, json=add)
    assert replay_after_remove.status_code == HTTPStatus.OK, replay_after_remove.get_json()
    result = replay_after_remove.get_json()
    assert result["candidate_operation"] == added["candidate_operation"]
    assert result["agent_soul"]["call_agents"] == []
    assert result["agent_soul"]["prompt"]["system_prompt"] == "A newer prompt"
    assert result["config_revision"] == removed_state["config_revision"]
    loaded = harness.client.get(target.path, headers=harness.headers)
    assert loaded.status_code == HTTPStatus.OK, loaded.get_json()
    assert loaded.get_json()["config_revision"] == removed_state["config_revision"]


def test_inline_add_rejects_changed_replay_and_revisionless_overwrite(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    target = node_composer_target
    initial = _inline_composer(harness, target)
    candidate_id, another_id = _external_candidate(harness), _external_candidate(harness)
    payload = _add_payload(candidate_id, initial["config_revision"])
    added = harness.client.put(target.path, headers=harness.headers, json=payload)
    assert added.status_code == HTTPStatus.OK, added.get_json()
    changed = harness.client.put(
        target.path, headers=harness.headers, json={**payload, "candidate_agent_id": another_id}
    )
    assert changed.status_code == HTTPStatus.CONFLICT, changed.get_json()
    revisionless = harness.client.put(
        target.path,
        headers=harness.headers,
        json={"variant": "workflow", "save_strategy": "node_job_only", "agent_soul": initial["agent_soul"]},
    )
    assert revisionless.status_code == HTTPStatus.CONFLICT, revisionless.get_json()
    loaded = harness.client.get(target.path, headers=harness.headers)
    assert loaded.get_json()["agent_soul"]["call_agents"] == [{"agent_id": candidate_id, "kind": "external"}]


def test_inline_already_added_operation_records_noop_without_new_snapshot(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    target = node_composer_target
    initial = _inline_composer(harness, target)
    candidate_id = _external_candidate(harness)
    first = harness.client.put(
        target.path, headers=harness.headers, json=_add_payload(candidate_id, initial["config_revision"])
    )
    assert first.status_code == HTTPStatus.OK, first.get_json()
    current = first.get_json()
    count = _snapshot_count(harness, current["agent"]["id"])
    second_payload = _add_payload(candidate_id, current["config_revision"], key="already-added-operation")
    second = harness.client.put(target.path, headers=harness.headers, json=second_payload)
    assert second.status_code == HTTPStatus.OK, second.get_json()
    assert second.get_json()["candidate_operation"]["applied"] is False
    assert second.get_json()["config_revision"] != current["config_revision"]
    assert _snapshot_count(harness, current["agent"]["id"]) == count
    repeated = harness.client.put(target.path, headers=harness.headers, json=second_payload)
    assert repeated.status_code == HTTPStatus.OK, repeated.get_json()
    assert repeated.get_json()["config_revision"] == second.get_json()["config_revision"]


def test_inline_candidate_write_rolls_back_if_receipt_cannot_be_committed(
    harness: Harness, node_composer_target: NodeComposerTarget, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = node_composer_target
    initial = _inline_composer(harness, target)
    candidate_id = _external_candidate(harness)
    count = _snapshot_count(harness, initial["agent"]["id"])

    def fail_receipt(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("receipt unavailable")

    monkeypatch.setattr("repositories.workflow_agent_composer_queries.record_candidate_receipt", fail_receipt)
    failed = harness.client.put(
        target.path, headers=harness.headers, json=_add_payload(candidate_id, initial["config_revision"])
    )
    assert failed.status_code == HTTPStatus.INTERNAL_SERVER_ERROR
    loaded = harness.client.get(target.path, headers=harness.headers)
    assert loaded.status_code == HTTPStatus.OK, loaded.get_json()
    assert loaded.get_json()["agent_soul"]["call_agents"] == []
    assert loaded.get_json()["config_revision"] == initial["config_revision"]
    assert _snapshot_count(harness, initial["agent"]["id"]) == count


def _delegation_storage_counts(harness: Harness) -> tuple[int, int, int]:
    """Observe rejected-command atomicity without relying on a service's in-memory state."""
    with harness.sessions() as session:
        return (
            session.scalar(select(func.count()).select_from(ComposerCandidateOperation)) or 0,
            session.scalar(select(func.count()).select_from(ComposerDraftRevision)) or 0,
            session.scalar(select(func.count()).select_from(AgentConfigSnapshot)) or 0,
        )


def test_missing_inline_binding_rejects_add_before_creating_configuration(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    """An existing graph node alone cannot authorize a candidate operation on a missing inline owner."""
    candidate_id = _external_candidate(harness)
    before = _delegation_storage_counts(harness)
    rejected = harness.client.put(
        node_composer_target.path, headers=harness.headers, json=_add_payload(candidate_id, "0")
    )
    assert rejected.status_code == HTTPStatus.BAD_REQUEST
    assert _delegation_storage_counts(harness) == before
    with harness.sessions() as session:
        assert session.scalar(select(WorkflowAgentNodeBinding.id)) is None


@pytest.mark.parametrize("field", ["scope", "status", "app_id", "workflow_id", "workflow_node_id"])
def test_inline_add_requires_the_exact_active_workflow_owner(
    harness: Harness, node_composer_target: NodeComposerTarget, field: str
) -> None:
    """Tenant and Native kind alone cannot grant access to another inline owner's configuration."""
    initial = _inline_composer(harness, node_composer_target)
    candidate_id = _external_candidate(harness)
    mutations: dict[str, object] = {
        "scope": AgentScope.ROSTER,
        "status": AgentStatus.ARCHIVED,
        "app_id": str(uuid4()),
        "workflow_id": str(uuid4()),
        "workflow_node_id": "another-node",
    }
    with harness.sessions.begin() as session:
        setattr(session.get_one(Agent, initial["agent"]["id"]), field, mutations[field])
    before = _delegation_storage_counts(harness)
    rejected = harness.client.put(
        node_composer_target.path,
        headers=harness.headers,
        json=_add_payload(candidate_id, initial["config_revision"]),
    )
    assert rejected.status_code == HTTPStatus.BAD_REQUEST
    assert _delegation_storage_counts(harness) == before
    with harness.sessions() as session:
        binding = session.get_one(WorkflowAgentNodeBinding, initial["binding"]["id"])
        assert binding.current_snapshot_id == initial["binding"]["current_snapshot_id"]
        assert (
            read_composer_revision(session, tenant_id=harness.tenant_id, scope=workflow_composer_scope(binding.id))
            == initial["config_revision"]
        )


@pytest.mark.parametrize("operation", ["add", "save"])
def test_missing_bound_snapshot_rejects_mutation_without_receipt_or_revision(
    harness: Harness, node_composer_target: NodeComposerTarget, operation: str
) -> None:
    """A broken persisted snapshot reference cannot be repaired implicitly by Add or a full write."""
    initial = _inline_composer(harness, node_composer_target)
    candidate_id = _external_candidate(harness)
    missing = str(uuid4())
    with harness.sessions.begin() as session:
        session.get_one(WorkflowAgentNodeBinding, initial["binding"]["id"]).current_snapshot_id = missing
    before = _delegation_storage_counts(harness)
    payload = (
        _add_payload(candidate_id, initial["config_revision"])
        if operation == "add"
        else {
            "variant": "workflow",
            "save_strategy": "node_job_only",
            "expected_config_revision": initial["config_revision"],
            "agent_soul": {"prompt": {"system_prompt": "Must not overwrite"}},
        }
    )
    rejected = harness.client.put(node_composer_target.path, headers=harness.headers, json=payload)
    assert rejected.status_code == HTTPStatus.NOT_FOUND
    assert _delegation_storage_counts(harness) == before
    with harness.sessions() as session:
        assert session.get_one(WorkflowAgentNodeBinding, initial["binding"]["id"]).current_snapshot_id == missing


def test_unbound_scope_rejects_old_revision_without_creating_a_replacement(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    """An old incarnation's token cannot authorize creation of an absent current inline configuration."""
    before = _delegation_storage_counts(harness)
    rejected = harness.client.put(
        node_composer_target.path,
        headers=harness.headers,
        json={
            "variant": "workflow",
            "save_strategy": "node_job_only",
            "expected_config_revision": str(uuid4()),
            "agent_soul": {"prompt": {"system_prompt": "Old incarnation"}},
        },
    )
    assert rejected.status_code == HTTPStatus.CONFLICT
    assert _delegation_storage_counts(harness) == before
    with harness.sessions() as session:
        assert session.scalar(select(WorkflowAgentNodeBinding.id)) is None


def test_roster_node_cannot_add_candidates_to_its_source(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    target = node_composer_target
    initial = _inline_composer(harness, target)
    candidate_id = _external_candidate(harness)
    with harness.sessions.begin() as session:
        binding = session.get_one(WorkflowAgentNodeBinding, initial["binding"]["id"])
        binding.binding_type = WorkflowAgentBindingType.ROSTER_AGENT
        session.get_one(Agent, initial["agent"]["id"]).scope = AgentScope.ROSTER
    rejected = harness.client.put(
        target.path, headers=harness.headers, json=_add_payload(candidate_id, initial["config_revision"])
    )
    assert rejected.status_code == HTTPStatus.BAD_REQUEST, rejected.get_json()
    assert rejected.get_json()["code"] == "invalid_composer_config_error"


@pytest.mark.parametrize("change", ["snapshot", "agent", "node_job", "binding_type"])
def test_managed_inline_graph_autosave_cannot_overwrite_composer_state(
    harness: Harness, node_composer_target: NodeComposerTarget, change: str
) -> None:
    """Stale autosave preserves Composer-managed call_agents without bricking task edits or binding switches."""
    target = node_composer_target
    initial = _inline_composer(harness, target)
    candidate_id = _external_candidate(harness)
    roster_id = _native_candidate(harness)
    added = harness.client.put(
        target.path, headers=harness.headers, json=_add_payload(candidate_id, initial["config_revision"])
    )
    assert added.status_code == HTTPStatus.OK, added.get_json()
    current = added.get_json()
    with harness.sessions.begin() as session:
        workflow = session.get_one(Workflow, target.workflow_id, with_for_update=True)
        binding = session.get_one(WorkflowAgentNodeBinding, initial["binding"]["id"], with_for_update=True)
        graph_binding = {
            "binding_type": "inline_agent",
            "agent_id": binding.agent_id,
            "current_snapshot_id": binding.current_snapshot_id,
        }
        node_data = {"agent_task": binding.node_job_config.workflow_prompt}
        if change == "snapshot":
            graph_binding["current_snapshot_id"] = initial["binding"]["current_snapshot_id"]
            WorkflowAgentPublishService._sync_agent_binding_for_node(
                session=session,
                draft_workflow=workflow,
                node_id="node-1",
                node_data=node_data,
                node_binding=graph_binding,
                existing_binding=binding,
                account_id=harness.account_id,
            )
            assert binding.current_snapshot_id == current["binding"]["current_snapshot_id"]
            assert binding.node_job_config.workflow_prompt == "Preserve the node task"
        elif change == "agent":
            graph_binding["agent_id"] = str(uuid4())
            with pytest.raises(WorkflowAgentNodeValidationError, match="revision-aware Composer"):
                WorkflowAgentPublishService._sync_agent_binding_for_node(
                    session=session,
                    draft_workflow=workflow,
                    node_id="node-1",
                    node_data=node_data,
                    node_binding=graph_binding,
                    existing_binding=binding,
                    account_id=harness.account_id,
                )
            assert binding.current_snapshot_id == current["binding"]["current_snapshot_id"]
        elif change == "binding_type":
            graph_binding = {"binding_type": "roster_agent", "agent_id": roster_id}
            WorkflowAgentPublishService._sync_agent_binding_for_node(
                session=session,
                draft_workflow=workflow,
                node_id="node-1",
                node_data=node_data,
                node_binding=graph_binding,
                existing_binding=binding,
                account_id=harness.account_id,
            )
            assert binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
            assert binding.agent_id == roster_id
            return
        else:
            node_data["agent_task"] = "Updated task on workflow canvas"
            WorkflowAgentPublishService._sync_agent_binding_for_node(
                session=session,
                draft_workflow=workflow,
                node_id="node-1",
                node_data=node_data,
                node_binding=graph_binding,
                existing_binding=binding,
                account_id=harness.account_id,
            )
            assert binding.current_snapshot_id == current["binding"]["current_snapshot_id"]
            assert binding.node_job_config.workflow_prompt == "Updated task on workflow canvas"
    loaded = harness.client.get(target.path, headers=harness.headers)
    assert loaded.get_json()["agent_soul"]["call_agents"] == current["agent_soul"]["call_agents"]
    if change != "node_job":
        assert loaded.get_json()["config_revision"] == current["config_revision"]


def test_managed_inline_unchanged_graph_autosave_preserves_revision(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    target = node_composer_target
    initial = _inline_composer(harness, target)
    candidate_id = _external_candidate(harness)
    added = harness.client.put(
        target.path, headers=harness.headers, json=_add_payload(candidate_id, initial["config_revision"])
    )
    assert added.status_code == HTTPStatus.OK, added.get_json()
    current = added.get_json()
    with harness.sessions.begin() as session:
        workflow = session.get_one(Workflow, target.workflow_id, with_for_update=True)
        binding = session.get_one(WorkflowAgentNodeBinding, initial["binding"]["id"], with_for_update=True)
        WorkflowAgentPublishService._sync_agent_binding_for_node(
            session=session,
            draft_workflow=workflow,
            node_id="node-1",
            node_data={"agent_task": binding.node_job_config.workflow_prompt},
            node_binding={
                "binding_type": "inline_agent",
                "agent_id": binding.agent_id,
                "current_snapshot_id": binding.current_snapshot_id,
            },
            existing_binding=binding,
            account_id=harness.account_id,
        )
        assert (
            read_composer_revision(session, tenant_id=harness.tenant_id, scope=workflow_composer_scope(binding.id))
            == current["config_revision"]
        )


def test_unmanaged_inline_graph_edit_invalidates_the_first_add_token(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    """A first Add cannot silently use an older GET after an ordinary graph edit."""
    target = node_composer_target
    initial = _inline_composer(harness, target)
    candidate_id = _external_candidate(harness)
    with harness.sessions.begin() as session:
        workflow = session.get_one(Workflow, target.workflow_id, with_for_update=True)
        binding = session.get_one(WorkflowAgentNodeBinding, initial["binding"]["id"], with_for_update=True)
        WorkflowAgentPublishService._sync_agent_binding_for_node(
            session=session,
            draft_workflow=workflow,
            node_id="node-1",
            node_data={"agent_task": "A newer graph task"},
            node_binding={
                "binding_type": "inline_agent",
                "agent_id": binding.agent_id,
                "current_snapshot_id": binding.current_snapshot_id,
            },
            existing_binding=binding,
            account_id=harness.account_id,
        )
    stale = harness.client.put(
        target.path, headers=harness.headers, json=_add_payload(candidate_id, initial["config_revision"])
    )
    assert stale.status_code == HTTPStatus.CONFLICT, stale.get_json()
    loaded = harness.client.get(target.path, headers=harness.headers)
    assert loaded.status_code == HTTPStatus.OK, loaded.get_json()
    state = loaded.get_json()
    assert state["config_revision"] != initial["config_revision"]
    assert state["node_job"]["workflow_prompt"] == "A newer graph task"
    assert state["agent_soul"]["call_agents"] == []
    added = harness.client.put(
        target.path, headers=harness.headers, json=_add_payload(candidate_id, state["config_revision"])
    )
    assert added.status_code == HTTPStatus.OK, added.get_json()
    assert added.get_json()["node_job"]["workflow_prompt"] == "A newer graph task"


def test_managed_roster_source_requires_revision_but_allows_independent_node_job_edits(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    target = node_composer_target
    initial = _inline_composer(harness, target)
    with harness.sessions.begin() as session:
        agent = session.get_one(Agent, initial["agent"]["id"], with_for_update=True)
        agent.scope = AgentScope.ROSTER
        binding = session.get_one(WorkflowAgentNodeBinding, initial["binding"]["id"])
        binding.binding_type = WorkflowAgentBindingType.ROSTER_AGENT
        advance_composer_revision(
            session, tenant_id=harness.tenant_id, scope=agent_composer_scope(agent.id), managed=True
        )
    rejected = harness.client.put(
        target.path,
        headers=harness.headers,
        json={
            "variant": "workflow",
            "save_strategy": "save_to_current_version",
            "soul_lock": {"locked": False},
            "agent_soul": initial["agent_soul"],
        },
    )
    assert rejected.status_code == HTTPStatus.CONFLICT, rejected.get_json()
    task = harness.client.put(
        target.path,
        headers=harness.headers,
        json={
            "variant": "workflow",
            "save_strategy": "node_job_only",
            "expected_config_revision": "stale-source-revision-is-independent",
            "node_job": {"workflow_prompt": "New task"},
        },
    )
    assert task.status_code == HTTPStatus.OK, task.get_json()
    assert task.get_json()["node_job"]["workflow_prompt"] == "New task"


@pytest.mark.parametrize("strategy", ["save_to_current_version", "save_as_new_version"])
def test_managed_roster_source_preserves_authorized_shared_save_shortcuts(
    harness: Harness, node_composer_target: NodeComposerTarget, strategy: str
) -> None:
    """Existing shared publish commands keep working with their source's current revision."""
    target = node_composer_target
    initial = _inline_composer(harness, target)
    with harness.sessions.begin() as session:
        agent = session.get_one(Agent, initial["agent"]["id"], with_for_update=True)
        agent.scope = AgentScope.ROSTER
        binding = session.get_one(WorkflowAgentNodeBinding, initial["binding"]["id"])
        binding.binding_type = WorkflowAgentBindingType.ROSTER_AGENT
        revision = advance_composer_revision(
            session, tenant_id=harness.tenant_id, scope=agent_composer_scope(agent.id), managed=True
        )
    current = harness.client.get(target.path, headers=harness.headers).get_json()
    assert current["config_revision"] == revision
    soul = {**current["agent_soul"], "config_note": "Shared configuration edit"}
    response = harness.client.put(
        target.path,
        headers=harness.headers,
        json={
            "variant": "workflow",
            "save_strategy": strategy,
            "soul_lock": {"locked": False},
            "expected_config_revision": revision,
            "agent_soul": soul,
            "node_job": {**current["node_job"], "workflow_prompt": "Edited node task"},
        },
    )
    assert response.status_code == HTTPStatus.OK, response.get_json()
    saved = response.get_json()
    assert saved["agent_soul"]["config_note"] == "Shared configuration edit"
    assert saved["node_job"]["workflow_prompt"] == "Edited node task"
    assert saved["config_revision"] != revision
    with harness.sessions() as session:
        assert (
            read_composer_revision(
                session, tenant_id=harness.tenant_id, scope=agent_composer_scope(initial["agent"]["id"])
            )
            == saved["config_revision"]
        )
