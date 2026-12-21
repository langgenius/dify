"""The open editors' rule over in-memory storage, with the notices it sends."""

from __future__ import annotations

from dataclasses import dataclass, field

from services.app.open_editors import DraftStamp, OpenEditors


@dataclass
class EditorWorld:
    """One app's draft, its replacement id, and what the open pages were told."""

    draft: DraftStamp | None = None
    ids: dict[str, str] = field(default_factory=dict)
    notices: list[tuple[str, str]] = field(default_factory=list)

    def service(self) -> OpenEditors:
        return OpenEditors(drafts=self, replacements=self, notices=self)

    def find(self, *, workspace_id: str, app_id: str) -> DraftStamp | None:
        del workspace_id, app_id
        return self.draft

    def get(self, app_id: str) -> str | None:
        return self.ids.get(app_id)

    def put(self, app_id: str, replacement_id: str) -> None:
        self.ids[app_id] = replacement_id

    def remove(self, app_id: str) -> None:
        self.ids.pop(app_id, None)

    def draft_replaced(self, app_id: str, replacement_id: str) -> None:
        assert self.ids[app_id] == replacement_id
        self.notices.append((app_id, "draft_replaced"))

    def settings_changed(self, app_id: str) -> None:
        self.notices.append((app_id, "settings_changed"))
