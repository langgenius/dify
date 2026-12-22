"""The ``Idempotency-Key`` header that Agent Knowledge Base mutations take, shared by every route that reads it."""

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
)


class KnowledgeFSIdempotencyHeader(BaseModel):
    idempotency_key: str = Field(
        min_length=8,
        max_length=255,
        validation_alias=AliasChoices("Idempotency-Key", "idempotency-key", "idempotency_key"),
    )

    model_config = ConfigDict(extra="forbid")

    @field_validator("idempotency_key")
    @classmethod
    def validate_header_value(cls, value: str) -> str:
        if value != value.strip() or any(ord(character) < 32 or ord(character) > 126 for character in value):
            raise ValueError("Idempotency-Key must use ASCII without surrounding whitespace or control characters")
        return value
