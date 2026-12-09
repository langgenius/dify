"""Errors of the Snippet domain."""


class SnippetNotFoundError(Exception):
    """The snippet does not exist in the caller's workspace."""

    def __init__(self) -> None:
        super().__init__("Snippet not found")
