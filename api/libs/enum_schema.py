"""Pydantic compatibility for string choices backed by a StrEnum."""

from enum import StrEnum

from pydantic import GetPydanticSchema
from pydantic_core import core_schema


def inline_enum_schema(enum_type: type[StrEnum], *, sort_values: bool = False) -> GetPydanticSchema:
    """Validate existing string choices, then return a member of the supplied enum.

    Keep the inline JSON schema and validation errors of a string-literal field.
    Enum declaration order determines the documented choices unless sort_values
    preserves an existing alphabetical contract.
    """
    values = [member.value for member in enum_type]
    if sort_values:
        values.sort()
    return GetPydanticSchema(
        lambda _source, _handler: core_schema.no_info_after_validator_function(
            enum_type, core_schema.literal_schema(values)
        )
    )
