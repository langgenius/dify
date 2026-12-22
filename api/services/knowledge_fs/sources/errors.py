"""Why an edit of a source was refused."""


class SourceSelectionKindChangedError(Exception):
    """The edit selects another kind of content than the source imports; nothing was changed."""

    def __init__(self) -> None:
        super().__init__("Source selection kind cannot be changed")
