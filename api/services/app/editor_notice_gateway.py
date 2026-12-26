"""Sends the open editors' notices to the room of the app, where the pages in shared editing listen."""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from typing import Protocol, override

from services.app.editor_notices import EditorNotices

logger = logging.getLogger(__name__)


class EmitToRoom(Protocol):
    def __call__(self, event: str, data: Mapping[str, object], *, room: str) -> object: ...


class EditorNoticeGateway(EditorNotices):
    def __init__(self, *, emit: EmitToRoom) -> None:
        self._emit = emit

    @override
    def draft_imported(self, app_id: str) -> None:
        # On this message a page reads the draft again: the settings, and which import the graph comes from.
        notice = {"type": "vars_and_features_update", "userId": "", "data": {}, "timestamp": int(time.time())}
        try:
            self._emit("collaboration_update", notice, room=app_id.lower())
        except Exception:
            logger.exception("The open editors were not told about an import: app_id=%s", app_id)
