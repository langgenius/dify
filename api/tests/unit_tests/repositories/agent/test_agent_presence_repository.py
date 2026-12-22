"""Verify heartbeat expiry and per-tab locations through the existing Redis adapter."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from extensions.ext_redis import RedisClientWrapper
from repositories.agent import agent_presence_repository as module
from repositories.agent.agent_presence_repository import AgentPresenceRepository
from tests.helpers.unit.services.workflow_collaboration_fixtures import RedisState


@pytest.fixture
def presence(monkeypatch: pytest.MonkeyPatch, redis_transport: tuple[RedisClientWrapper, MagicMock]) -> SimpleNamespace:
    """Use real Redis command building with controlled time and in-memory transport."""
    client, commands = redis_transport
    state = RedisState()

    def execute(command: str, *args: object, **kwargs: object) -> object:
        """Model Redis's atomic compare-and-delete when a stale heartbeat is pruned."""
        if command == "EVAL":
            _script, number_of_keys, key, sid, expected = args
            assert number_of_keys == 1
            fields = state.hashes.get(state._bytes(key), {})
            if fields.get(state._bytes(sid)) == state._bytes(expected):
                fields.pop(state._bytes(sid))
                return 1
            return 0
        return state.execute(command, *args, **kwargs)

    commands.side_effect = execute
    monkeypatch.setattr(module, "redis_client", client)
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(module.time, "time", lambda: clock.now)
    return SimpleNamespace(
        repository=AgentPresenceRepository(), clock=clock, commands=commands, state=state, execute=execute
    )


def test_two_tabs_keep_independent_sections_and_cursors_without_persisting_awareness_in_a_draft(
    presence: SimpleNamespace,
) -> None:
    alice = {"session_id": "alice-tab", "user_id": "alice", "section": "prompt", "cursor": {"anchor": 1, "focus": 3}}
    bob = {"session_id": "bob-tab", "user_id": "bob", "section": "tools", "cursor": None}

    presence.repository.update("agent-1", "alice-tab", alice)
    users = presence.repository.update("agent-1", "bob-tab", bob)

    assert users == [alice, bob]
    assert all("last_seen" not in user for user in users)
    assert set(presence.state.hashes) == {b"agent_collaboration_presence:agent-1"}
    assert presence.state.expirations[b"agent_collaboration_presence:agent-1"] == 60


def test_heartbeats_remove_a_dead_tabs_avatar_and_cursor_but_preserve_the_active_tab(
    presence: SimpleNamespace,
) -> None:
    stale = {"session_id": "old-tab", "user_id": "alice", "section": "prompt", "cursor": {"anchor": 3, "focus": 3}}
    active = {"session_id": "live-tab", "user_id": "bob", "section": "model", "cursor": None}
    presence.repository.update("agent-1", "old-tab", stale)
    presence.repository.update("agent-1", "live-tab", active)
    presence.clock.now = 130.0
    presence.repository.update("agent-1", "live-tab", active)
    presence.clock.now = 146.0

    assert presence.repository.users("agent-1") == [active]
    assert b"old-tab" not in presence.state.hashes[b"agent_collaboration_presence:agent-1"]


def test_disconnect_and_rejoin_remove_only_the_old_tab_location(presence: SimpleNamespace) -> None:
    first = {"session_id": "first-tab", "user_id": "alice", "section": "prompt", "cursor": {"anchor": 1, "focus": 1}}
    second = {"session_id": "second-tab", "user_id": "alice", "section": "tools", "cursor": None}
    presence.repository.update("agent-1", "first-tab", first)
    presence.repository.update("agent-1", "second-tab", second)

    assert presence.repository.remove("agent-1", "first-tab") == [second]
    rejoined = {"session_id": "new-tab", "user_id": "alice", "section": None, "cursor": None}
    assert presence.repository.update("agent-1", "new-tab", rejoined) == [second, rejoined]
    assert presence.repository.users("another-agent") == []


def test_expiry_does_not_delete_a_heartbeat_refreshed_while_another_worker_reads_stale_presence(
    presence: SimpleNamespace,
) -> None:
    user = {"session_id": "tab", "user_id": "alice", "section": "tools", "cursor": None}
    presence.repository.update("agent-1", "tab", user)
    presence.clock.now = 146.0

    def refresh_before_prune(command: str, *args: object, **kwargs: object) -> object:
        """Interleave a second worker's heartbeat just before the stale worker deletes."""
        if command == "EVAL":
            presence.state.hashes[b"agent_collaboration_presence:agent-1"][b"tab"] = json.dumps(
                {**user, "last_seen": 146.0}
            ).encode()
        return presence.execute(command, *args, **kwargs)

    presence.commands.side_effect = refresh_before_prune
    presence.repository.users("agent-1")

    assert presence.repository.users("agent-1") == [user]
