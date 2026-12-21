"""Application-visible conflicts for human-input form handling."""

from core.workflow.nodes.human_input.enums import HumanInputFormStatus


class FormAlreadyHandledError(Exception):
    def __init__(self, status: HumanInputFormStatus):
        self.status = status
        super().__init__(f"Form is no longer waiting: {status}")


class FormAppDisabledConflictError(Exception):
    """Raised when a persisted owning App is quota-disabled during form submission."""

    def __init__(self, form_id: str):
        self.form_id = form_id
        super().__init__(f"Owning app is disabled for form: {form_id}")
