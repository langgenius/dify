"""Framework-neutral metadata contracts shared across application and persistence layers."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Protocol, TypedDict

from pydantic import Field

from services.errors.metadata import InvalidMetadataValueError

METADATA_NAME_PATTERN = r"^[a-z][a-z0-9_]*$"
METADATA_NAME_MAX_LENGTH = 255
MetadataFieldName = Annotated[
    str,
    Field(
        min_length=1,
        max_length=METADATA_NAME_MAX_LENGTH,
        pattern=METADATA_NAME_PATTERN,
        description=(
            "Field name starting with a lowercase letter, followed by lowercase letters, digits or underscores."
        ),
    ),
]


def validate_metadata_value(*, field_name: str, field_type: str, value: object) -> None:
    """Validate one persisted value without coercing it to another JSON scalar type."""
    if value is None:
        return

    match field_type:
        case "string":
            valid = isinstance(value, str)
        case "number" | "time":
            valid = not isinstance(value, bool) and isinstance(value, (int, float))
            if valid and isinstance(value, float):
                valid = math.isfinite(value)
        case _:
            valid = False

    if not valid:
        raise InvalidMetadataValueError(f"Metadata field '{field_name}' requires a {field_type} value or null.")


class MetadataValue(Protocol):
    @property
    def id(self) -> str: ...

    @property
    def value(self) -> str | int | float | None: ...


class MetadataOperation(Protocol):
    @property
    def document_id(self) -> str: ...

    @property
    def metadata_list(self) -> Sequence[MetadataValue]: ...

    @property
    def partial_update(self) -> bool: ...


class MetadataInput(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def type(self) -> str: ...


class MetadataOperationsInput(Protocol):
    @property
    def operation_data(self) -> Sequence[MetadataOperation]: ...


@dataclass(frozen=True)
class MetadataRecord:
    id: str
    name: str
    type: str
    tenant_id: str
    dataset_id: str
    created_by: str
    created_at: datetime
    updated_by: str | None
    updated_at: datetime | None


class MetadataFieldSummary(TypedDict):
    id: str
    name: str
    type: str
    count: int


class MetadataList(TypedDict):
    doc_metadata: list[MetadataFieldSummary]
    built_in_field_enabled: bool
