"""Keeps a canvas that is open in a browser from saving its old graph over an import.

A page saves with the hash it last saw. A refused save alone does not tell it that the draft was replaced: a page
also falls behind its own saves, for example the one it sends while it closes. So every draft has a replacement id
that changes only when an import brings a new graph. A page that finds another id than its own has to load the saved
graph before it may save again.
"""

from __future__ import annotations

import logging
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import uuid4

from machinery.context import RequestContext
from services.errors.app import DraftChangedError

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class DraftStamp:
    graph_hash: str
    updated_at: datetime


class DraftStamps(Protocol):
    def find(self, *, workspace_id: str, app_id: str) -> DraftStamp | None:
        """The saved draft's stamp, or None for an app without a draft graph."""
        ...


class ReplacementIds(Protocol):
    def get(self, app_id: str) -> str | None: ...
    def put(self, app_id: str, replacement_id: str) -> None: ...
    def remove(self, app_id: str) -> None: ...


class EditorNotices(Protocol):
    """Messages to the pages that have the app open; one that cannot be sent is dropped."""

    def draft_replaced(self, app_id: str, replacement_id: str) -> None: ...
    def settings_changed(self, app_id: str) -> None: ...


class OpenEditors:
    def __init__(self, *, drafts: DraftStamps, replacements: ReplacementIds, notices: EditorNotices) -> None:
        self._drafts = drafts
        self._replacements = replacements
        self._notices = notices

    def replacement_id(self, app_id: str) -> str | None:
        return self._replacements.get(app_id)

    @contextmanager
    def importing(self, context: RequestContext, app_id: str) -> Generator[None]:
        """Wrap an import that saves over the app's draft and commits.

        Postcondition: after a new graph the replacement id is a new one. It also changes before the commit, so a
        page that loads the old graph meanwhile does not hold the final id. An import that saved no new graph leaves
        the id as it was. When it is not known what an import saved, the id is a new one, which costs a page one load.
        """
        before = self._drafts.find(workspace_id=context.active_workspace_id, app_id=app_id)
        previous_id = self._replacements.get(app_id)
        self._replacements.put(app_id, str(uuid4()))
        try:
            yield
        except DraftChangedError:
            self._put_back(app_id, previous_id)
            raise
        try:
            self._finish(context, app_id, before, previous_id)
        except Exception:
            logger.exception("The open editors were not told about an import: app_id=%s", app_id)

    def replaced(self, app_id: str) -> None:
        """The app's draft graph was replaced and committed."""
        replacement_id = str(uuid4())
        self._replacements.put(app_id, replacement_id)
        self._notices.draft_replaced(app_id, replacement_id)

    def _finish(self, context: RequestContext, app_id: str, before: DraftStamp | None, previous_id: str | None) -> None:
        after = self._drafts.find(workspace_id=context.active_workspace_id, app_id=app_id)
        if after is not None and (before is None or before.graph_hash != after.graph_hash):
            self.replaced(app_id)
            return
        self._put_back(app_id, previous_id)
        if before != after:
            self._notices.settings_changed(app_id)

    def _put_back(self, app_id: str, previous_id: str | None) -> None:
        if previous_id is None:
            self._replacements.remove(app_id)
            return
        self._replacements.put(app_id, previous_id)
