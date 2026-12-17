"""Failures of draft-variable use cases. Messages are user-facing; the transport layer picks the status."""


class DraftVariableError(Exception):
    """Base of every expected draft-variable failure."""


class DraftVariableNotFoundError(DraftVariableError):
    """The variable does not exist for this member and owner, or its group is hidden for the owner."""

    def __init__(self, variable_id: str) -> None:
        super().__init__(f"variable not found, id={variable_id}")


class DraftWorkflowMissingError(DraftVariableError):
    """The owner has no draft workflow, which the operation needs."""

    def __init__(self) -> None:
        super().__init__("Draft workflow need to be initialized.")


class ReservedNodeIdError(DraftVariableError):
    """A node operation named the node identifier reserved for system or conversation variables."""

    def __init__(self, node_id: str) -> None:
        super().__init__(
            f"invalid node_id, please use correspond api for conversation and system variables, node_id={node_id}"
        )


class DraftVariableNotEditableError(DraftVariableError):
    def __init__(self, variable_id: str) -> None:
        super().__init__(f"variable not support updating, id={variable_id}")


class InvalidDraftVariableValueError(DraftVariableError):
    """The submitted value does not fit the variable's type or references files the workspace cannot use."""


class UnreadableDraftVariableError(DraftVariableError):
    """The stored data of the variable is inconsistent and cannot be returned."""

    def __init__(self, variable_id: str, reason: str) -> None:
        super().__init__(f"The stored value of the variable cannot be read, id={variable_id}: {reason}")


class DraftVariableTypeChangedError(DraftVariableError):
    """A rerun changed the variable's type between the member's read and the write."""

    def __init__(self) -> None:
        super().__init__("The variable type changed while you were editing. Refresh and try again.")


class DraftVariableResetError(DraftVariableError):
    """The variable cannot be restored to its source."""


class SecretDraftVariableResetError(DraftVariableResetError):
    def __init__(self) -> None:
        super().__init__("Secret variables cannot be restored to their last run value.")
