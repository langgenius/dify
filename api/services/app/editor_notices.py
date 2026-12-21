from typing import Protocol


class EditorNotices(Protocol):
    def draft_imported(self, app_id: str) -> None:
        """Tell the pages that have the app open to look at its saved draft again.

        Precondition: the import is committed. Best effort, never raises: a page that misses this finds out when its
        next save is refused.
        """
        ...
