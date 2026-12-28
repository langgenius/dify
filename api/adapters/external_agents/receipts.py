"""Typed views of a scrubbed gateway receipt, distinct from the strict inbound wire schema.

The gateway can reduce a verified Task to a credential-free authorization
question without the original message ID, metadata or files. These projections
accept that reduced form without relaxing A2A ingress validation.
"""

from pydantic import BaseModel, ConfigDict, Field, ValidationError, ValidatorFunctionWrapHandler, field_validator

from .types import ArtifactV1, MessageRoleV1, PartV1, TaskStateV1


class _StatusMetadata(BaseModel):
    """Only the two supported provider hints can affect an actionable status."""

    model_config = ConfigDict(strict=True, extra="ignore")

    supplement_supported: bool | None = Field(None, alias="supplementSupported")
    authorization_url: str | None = Field(None, alias="authorizationUrl")

    @field_validator("supplement_supported", "authorization_url", mode="wrap")
    @classmethod
    def _optional_hint(cls, value: object, handler: ValidatorFunctionWrapHandler) -> object:
        """An invalid optional extension must not invalidate a verified business response."""
        try:
            return handler(value)
        except ValidationError:
            return None


class ReceiptStatusMessage(BaseModel):
    """Message identifiers are absent from credential-reflection fallbacks."""

    model_config = ConfigDict(strict=True, extra="ignore")

    role: MessageRoleV1 = Field(strict=False)
    parts: list[PartV1]
    message_id: str | None = Field(default=None, alias="messageId")
    task_id: str | None = Field(default=None, alias="taskId")
    context_id: str | None = Field(default=None, alias="contextId")
    metadata: _StatusMetadata = Field(default_factory=_StatusMetadata)


class ReceiptStatus(BaseModel):
    """A scrubbed Task status may omit its Message."""

    model_config = ConfigDict(strict=True, extra="ignore")

    state: TaskStateV1 = Field(strict=False)
    message: ReceiptStatusMessage | None = None


class ReceiptTask(BaseModel):
    """Only the status and business artifacts participate in child delivery."""

    model_config = ConfigDict(strict=True, extra="ignore")

    status: ReceiptStatus
    artifacts: list[ArtifactV1] = Field(default_factory=list)
