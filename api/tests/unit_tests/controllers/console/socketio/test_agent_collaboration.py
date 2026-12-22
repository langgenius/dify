"""Exercise Agent Socket.IO admission, committed ACKs and temporary awareness."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from flask import Flask

from controllers.console.socketio import agent
from services.agent.collaboration_service import AgentCollaborationInvalidUpdateError

AGENT_ID = "27f2b4a6-cb55-4a33-86c4-fbc2cd374c83"
OTHER_AGENT_ID = "5cad6d61-bbfa-487c-846b-b94381bfd3d2"
AVATAR_URL = "/console/api/accounts/account-1/avatars/trusted-avatar"


@pytest.fixture
def transport(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Replace authenticated session storage and service I/O, keeping handlers real."""
    identity: dict[str, object] = {
        "user_id": "account-1",
        "tenant_id": "tenant-1",
        "username": "Alice",
        "avatar": "trusted-avatar",
    }
    user = SimpleNamespace(has_edit_permission=True, current_tenant_id="tenant-1")
    collaboration = MagicMock()
    collaboration.synchronize.return_value = {"snapshot": "persisted-checkpoint"}
    collaboration.present.side_effect = lambda _tenant, _account, _agent, _sid, presence: [presence]
    collaboration.leave.return_value = list[dict[str, object]]()
    services = MagicMock()
    services.accounts.identity.load_user.return_value = user
    services.accounts.avatar.resolve_current_for_accounts.return_value = {"account-1": AVATAR_URL}
    services.agent_apps.collaboration = collaboration
    monkeypatch.setattr(agent, "application_services", lambda: services)
    monkeypatch.setattr(agent.sio, "app", Flask(__name__), raising=False)
    monkeypatch.setattr(agent.sio, "get_session", lambda _sid: identity)
    save_session = MagicMock()
    enter_room = MagicMock()
    leave_room = MagicMock()
    emit = MagicMock()
    disconnect = MagicMock()
    monkeypatch.setattr(agent.sio, "save_session", save_session)
    monkeypatch.setattr(agent.sio, "enter_room", enter_room)
    monkeypatch.setattr(agent.sio, "leave_room", leave_room)
    monkeypatch.setattr(agent.sio, "emit", emit)
    monkeypatch.setattr(agent.sio, "disconnect", disconnect)
    return SimpleNamespace(
        identity=identity,
        user=user,
        services=services,
        collaboration=collaboration,
        save_session=save_session,
        enter_room=enter_room,
        leave_room=leave_room,
        emit=emit,
        disconnect=disconnect,
    )


@pytest.mark.parametrize("admission", ["read_only", "tenant_changed", "account_missing"])
def test_join_rechecks_account_admission_before_loading_or_entering_an_agent_room(
    transport: SimpleNamespace, admission: str
) -> None:
    if admission == "read_only":
        transport.user.has_edit_permission = False
    elif admission == "tenant_changed":
        transport.user.current_tenant_id = "different-tenant"
    else:
        transport.services.accounts.identity.load_user.return_value = None

    result = agent.join_agent("tab-1", {"agent_id": AGENT_ID})

    assert result == {"ok": False, "error": "unauthorized"}
    transport.collaboration.synchronize.assert_not_called()
    transport.enter_room.assert_not_called()
    transport.emit.assert_not_called()
    transport.disconnect.assert_called_once_with("tab-1")


def test_join_uses_authenticated_profile_and_a_durable_checkpoint(transport: SimpleNamespace) -> None:
    result = agent.join_agent("tab-1", {"agent_id": AGENT_ID})

    assert agent.sio.handlers["/"]["agent_join"] is agent.join_agent
    assert result == {
        "ok": True,
        "snapshot": "persisted-checkpoint",
        "session_id": "tab-1",
        "user_id": "account-1",
        "tenant_id": "tenant-1",
        "users": [
            {
                "session_id": "tab-1",
                "user_id": "account-1",
                "name": "Alice",
                "avatar_url": AVATAR_URL,
                "section": None,
                "cursor": None,
            }
        ],
    }
    transport.collaboration.synchronize.assert_called_once_with("tenant-1", "account-1", AGENT_ID)
    transport.enter_room.assert_called_once_with("tab-1", f"agent:{AGENT_ID}")
    assert transport.identity["agent_room"] == AGENT_ID


# spec: agent-v2-authoring/a-collaborator-has-an-uploaded-profile-picture
@pytest.mark.parametrize("avatar", [None, "missing-upload"])
def test_join_falls_back_to_initials_for_missing_avatars(transport: SimpleNamespace, avatar: str | None) -> None:
    transport.identity["avatar"] = avatar
    transport.services.accounts.avatar.resolve_current_for_accounts.return_value = dict[str, str]()

    result = agent.join_agent("tab-1", {"agent_id": AGENT_ID})

    assert result["ok"] is True
    assert result["users"][0]["avatar_url"] is None
    assert "avatar" not in result["users"][0]


@pytest.mark.parametrize("joined_room", [None, OTHER_AGENT_ID])
def test_sync_cannot_write_an_agent_that_this_tab_has_not_joined(
    transport: SimpleNamespace, joined_room: str | None
) -> None:
    if joined_room is not None:
        transport.identity["agent_room"] = joined_room

    result = agent.sync_agent("tab-1", {"agent_id": AGENT_ID, "update": "update"})

    assert result == {"ok": False, "error": "unauthorized"}
    transport.collaboration.synchronize.assert_not_called()
    if joined_room is None:
        transport.emit.assert_not_called()
    else:
        transport.emit.assert_called_once_with("agent_presence", {"users": []}, room=f"agent:{OTHER_AGENT_ID}")
    transport.disconnect.assert_called_once_with("tab-1")


def test_sync_ack_and_broadcast_follow_the_committed_write(transport: SimpleNamespace) -> None:
    transport.identity["agent_room"] = AGENT_ID
    order = []

    def commit(*_args: object) -> dict[str, str]:
        """Mark completion of the service's durable transaction before transport output."""
        order.append("committed")
        return {"snapshot": "merged-checkpoint"}

    transport.collaboration.synchronize.side_effect = commit
    transport.emit.side_effect = lambda *_args, **_kwargs: order.append("broadcast")

    result = agent.sync_agent("tab-1", {"agent_id": AGENT_ID, "update": "update"})

    assert result == {"ok": True, "snapshot": "merged-checkpoint"}
    assert order == ["committed", "broadcast"]
    transport.emit.assert_called_once_with(
        "agent_update", {"snapshot": "merged-checkpoint"}, room=f"agent:{AGENT_ID}", skip_sid="tab-1"
    )


def test_failed_sync_never_acknowledges_or_broadcasts_the_rejected_edit(transport: SimpleNamespace) -> None:
    transport.identity["agent_room"] = AGENT_ID
    transport.collaboration.synchronize.side_effect = AgentCollaborationInvalidUpdateError("missing dependency")

    result = agent.sync_agent("tab-1", {"agent_id": AGENT_ID, "update": "update"})

    assert result == {"ok": False, "error": "invalid_update"}
    transport.emit.assert_not_called()


# spec: agent-v2-authoring/a-collaborator-has-an-uploaded-profile-picture
def test_presence_uses_trusted_identity_and_keeps_the_prompt_location_out_of_draft_writes(
    transport: SimpleNamespace,
) -> None:
    assert agent.join_agent("tab-1", {"agent_id": AGENT_ID})["ok"] is True
    transport.collaboration.synchronize.reset_mock()

    result = agent.presence_agent(
        "tab-1", {"agent_id": AGENT_ID, "section": "prompt", "cursor": {"anchor": 2, "focus": 5}}
    )

    assert result["ok"] is True
    assert result["users"][0] == {
        "session_id": "tab-1",
        "user_id": "account-1",
        "name": "Alice",
        "avatar_url": AVATAR_URL,
        "section": "prompt",
        "cursor": {"anchor": 2, "focus": 5},
    }
    transport.services.accounts.avatar.resolve_current_for_accounts.assert_called_once_with(account_ids=("account-1",))
    transport.emit.assert_called_with("agent_presence", {"users": result["users"]}, room=f"agent:{AGENT_ID}")
    transport.collaboration.synchronize.assert_not_called()


@pytest.mark.parametrize(
    "payload",
    [
        {"agent_id": AGENT_ID, "section": "prompt", "cursor": {"anchor": -1, "focus": 1}},
        {"agent_id": AGENT_ID, "user_id": "impersonated-account"},
        {"agent_id": AGENT_ID, "avatar_url": "https://example.com/impersonated.png"},
        {"agent_id": AGENT_ID, "cursor": {"anchor": True, "focus": 1}},
        {"agent_id": "invalid-agent-id"},
    ],
)
def test_invalid_or_impersonated_presence_is_rejected_before_storage(
    transport: SimpleNamespace, payload: dict[str, object]
) -> None:
    transport.identity["agent_room"] = AGENT_ID

    assert agent.presence_agent("tab-1", payload) == {"ok": False, "error": "invalid_update"}
    transport.collaboration.present.assert_not_called()
    transport.emit.assert_not_called()


def test_permission_revocation_stops_edits_and_presence_even_after_a_successful_join(
    transport: SimpleNamespace,
) -> None:
    assert agent.join_agent("tab-1", {"agent_id": AGENT_ID})["ok"] is True
    transport.collaboration.reset_mock()
    transport.user.has_edit_permission = False

    assert agent.sync_agent("tab-1", {"agent_id": AGENT_ID, "update": "update"}) == {
        "ok": False,
        "error": "unauthorized",
    }
    assert agent.presence_agent("tab-1", {"agent_id": AGENT_ID, "section": "tools"}) == {
        "ok": False,
        "error": "unauthorized",
    }
    transport.collaboration.synchronize.assert_not_called()
    transport.collaboration.present.assert_not_called()
    transport.collaboration.leave.assert_called_once_with(AGENT_ID, "tab-1")
    transport.leave_room.assert_called_once_with("tab-1", f"agent:{AGENT_ID}")
    assert "agent_room" not in transport.identity
    transport.disconnect.assert_called_with("tab-1")


def test_leaving_one_tab_is_idempotent_and_never_changes_the_draft(transport: SimpleNamespace) -> None:
    transport.identity["agent_room"] = AGENT_ID

    assert agent.leave_agent("tab-1", {"agent_id": AGENT_ID}) == {"ok": True}
    assert agent.leave_agent("tab-1", {"agent_id": AGENT_ID}) == {"ok": True}

    transport.collaboration.leave.assert_called_once_with(AGENT_ID, "tab-1")
    transport.leave_room.assert_called_once_with("tab-1", f"agent:{AGENT_ID}")
    transport.emit.assert_called_once_with("agent_presence", {"users": []}, room=f"agent:{AGENT_ID}")
    transport.collaboration.synchronize.assert_not_called()
    assert "agent_room" not in transport.identity
