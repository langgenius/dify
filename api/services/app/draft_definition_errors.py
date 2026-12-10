"""Failures of editing the variable definitions stored on an app's draft workflow."""


class DraftDefinitionRejectedError(Exception):
    """The requested definitions cannot be stored on the draft."""


class AppDraftMissingError(DraftDefinitionRejectedError):
    def __init__(self) -> None:
        super().__init__("No draft workflow found.")


class InvalidVariableDefinitionError(DraftDefinitionRejectedError):
    """A definition is malformed, or a patch is ambiguous or leaves duplicate names."""
