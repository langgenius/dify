"""Why an edit of a source was refused, or its new import could not be started."""


class SourceReimportInvalidError(Exception):
    """The new import was not a valid KnowledgeFS request, or KnowledgeFS answered it with an invalid reply."""


class SourceSelectionKindChangedError(Exception):
    """The edit selects another kind of content than the source imports; nothing was changed."""

    def __init__(self) -> None:
        super().__init__("Source selection kind cannot be changed")
