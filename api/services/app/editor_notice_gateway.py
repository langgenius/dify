"""Sends the open editors' notices to the room of the app, where the pages in shared editing listen."""

from __future__ import annotations

import time
from collections.abc import Mapping
from typing import Final, Protocol, override

from services.app.open_editors import EditorNotices

_EVENT: Final = "collaboration_update"


class EmitToRoom(Protocol):
    def __call__(self, event: str, data: Mapping[str, object], *, room: str) -> object: ...


class EditorNoticeGateway(EditorNotices):
    def __init__(self, *, emit: EmitToRoom) -> None:
        self._emit = emit

    @override
    def draft_replaced(self, app_id: str, replacement_id: str) -> None:
        self._send(app_id, "draft_replaced", {"replacementId": replacement_id})

    @override
    def settings_changed(self, app_id: str) -> None:
        self._send(app_id, "vars_and_features_update", {})

    def _send(self, app_id: str, notice: str, data: Mapping[str, str]) -> None:
        self._emit(_EVENT, {"type": notice, "userId": "", "data": data, "timestamp": int(time.time())}, room=app_id)
