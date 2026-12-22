"""Authenticated Agent collaboration transport on the existing Socket.IO server."""

import logging
from collections.abc import Callable
from dataclasses import asdict
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from extensions.ext_application_services import application_services
from extensions.ext_socketio import sio
from services.agent.app_composer_store import AgentPublication
from services.agent.collaboration_service import (
    AgentCollaborationDeniedError,
    AgentCollaborationInvalidUpdateError,
)
from services.agent.errors import AgentNotFoundError

logger = logging.getLogger(__name__)


class AgentRoomPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent_id: UUID


class AgentSyncPayload(AgentRoomPayload):
    update: str = Field(min_length=1, max_length=2_000_000)


class PromptCursor(BaseModel):
    model_config = ConfigDict(extra="forbid")
    anchor: int = Field(ge=0, le=1_000_000, strict=True)
    focus: int = Field(ge=0, le=1_000_000, strict=True)


class AgentPresencePayload(AgentRoomPayload):
    section: str | None = Field(default=None, max_length=100)
    cursor: PromptCursor | None = None


def room_name(agent_id: str) -> str:
    """Namespace Agent rooms separately from workflow App identifiers."""
    return f"agent:{agent_id}"


def notify_agent_publication(agent_id: str, published: AgentPublication) -> None:
    """Notify online editors of a committed version without failing publication if Redis is unavailable."""
    try:
        sio.emit(
            "agent_published",
            {
                "active_config_snapshot_id": published.active_config_snapshot_id,
                "active_config_snapshot": asdict(published.active_config_snapshot),
            },
            room=room_name(agent_id),
        )
    except Exception:
        logger.exception("Failed to notify Agent publication (agent_id=%s)", agent_id)


def _identity(sid: str) -> dict[str, Any]:
    """Revalidate the authenticated account and tenant before every operation."""
    identity = sio.get_session(sid)
    user = application_services().accounts.identity.load_user(identity.get("user_id", ""))
    if not user or not user.has_edit_permission or user.current_tenant_id != identity.get("tenant_id"):
        raise AgentCollaborationDeniedError
    return identity


def _handle(sid: str, operation: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """Translate failures into ACKs without claiming that unsaved updates committed."""
    try:
        with sio.app.app_context():
            return operation()
    except (AgentCollaborationDeniedError, AgentNotFoundError):
        try:
            disconnect_agent(sid)
        except Exception:
            logger.exception("Failed to remove denied Agent presence (sid=%s)", sid)
        finally:
            sio.disconnect(sid)
        return {"ok": False, "error": "unauthorized"}
    except (ValidationError, AgentCollaborationInvalidUpdateError, ValueError):
        return {"ok": False, "error": "invalid_update"}
    except Exception:
        logger.exception("Agent collaboration operation failed")
        return {"ok": False, "error": "unavailable"}


def _present(sid: str, identity: dict[str, Any], data: AgentPresencePayload) -> list[dict[str, Any]]:
    """Store and broadcast the validated location with the avatar URL resolved when this tab joined."""
    users = application_services().agent_apps.collaboration.present(
        str(identity["tenant_id"]),
        str(identity["user_id"]),
        str(data.agent_id),
        sid,
        {
            "session_id": sid,
            "user_id": identity["user_id"],
            "name": identity.get("username", ""),
            "avatar_url": identity.get("agent_avatar_url"),
            "section": data.section,
            "cursor": data.cursor.model_dump() if data.cursor else None,
        },
    )
    sio.emit("agent_presence", {"users": users}, room=room_name(str(data.agent_id)))
    return users


@sio.on("agent_join")
def join_agent(sid: str, payload: object) -> dict[str, Any]:
    """After admission, resolve the editor's current avatar once and return the shared checkpoint.

    Missing or ineligible pictures leave the avatar URL unset so other editors can show initials.
    """

    def operation() -> dict[str, Any]:
        data = AgentRoomPayload.model_validate(payload)
        identity = _identity(sid)
        if identity.get("agent_room") and identity["agent_room"] != str(data.agent_id):
            disconnect_agent(sid)
        services = application_services()
        user_id = str(identity["user_id"])
        result = services.agent_apps.collaboration.synchronize(str(identity["tenant_id"]), user_id, str(data.agent_id))
        identity["agent_avatar_url"] = (
            services.accounts.avatar.resolve_current_for_accounts(account_ids=(user_id,)).get(user_id)
            if identity.get("avatar")
            else None
        )
        identity["agent_room"] = str(data.agent_id)
        sio.save_session(sid, identity)
        sio.enter_room(sid, room_name(str(data.agent_id)))
        users = _present(sid, identity, AgentPresencePayload(agent_id=data.agent_id))
        return {
            "ok": True,
            **result,
            "users": users,
            "session_id": sid,
            "user_id": user_id,
            "tenant_id": identity["tenant_id"],
        }

    return _handle(sid, operation)


@sio.on("agent_sync")
def sync_agent(sid: str, payload: object) -> dict[str, Any]:
    """Acknowledge only dependency-complete updates committed by the server."""

    def operation() -> dict[str, Any]:
        data = AgentSyncPayload.model_validate(payload)
        identity = _identity(sid)
        if identity.get("agent_room") != str(data.agent_id):
            raise AgentCollaborationDeniedError
        result = application_services().agent_apps.collaboration.synchronize(
            str(identity["tenant_id"]), str(identity["user_id"]), str(data.agent_id), data.update
        )
        sio.emit("agent_update", result, room=room_name(str(data.agent_id)), skip_sid=sid)
        return {"ok": True, **result}

    return _handle(sid, operation)


@sio.on("agent_presence")
def presence_agent(sid: str, payload: object) -> dict[str, Any]:
    """Refresh a tab heartbeat and active location after fresh admission checks."""

    def operation() -> dict[str, Any]:
        data = AgentPresencePayload.model_validate(payload)
        identity = _identity(sid)
        if identity.get("agent_room") != str(data.agent_id):
            raise AgentCollaborationDeniedError
        return {"ok": True, "users": _present(sid, identity, data)}

    return _handle(sid, operation)


def disconnect_agent(sid: str) -> None:
    """Remove a tab on explicit leave or transport disconnect without changing drafts."""
    with sio.app.app_context():
        try:
            identity = sio.get_session(sid)
        except KeyError:
            return
        agent_id = identity.pop("agent_room", None)
        if agent_id:
            identity.pop("agent_avatar_url", None)
            sio.save_session(sid, identity)
            sio.leave_room(sid, room_name(agent_id))
            users = application_services().agent_apps.collaboration.leave(agent_id, sid)
            sio.emit("agent_presence", {"users": users}, room=room_name(agent_id))


@sio.on("agent_leave")
def leave_agent(sid: str, payload: object = None) -> dict[str, Any]:
    """Explicit editor teardown removes presence before the socket itself closes."""

    def operation() -> dict[str, Any]:
        disconnect_agent(sid)
        return {"ok": True}

    return _handle(sid, operation)
