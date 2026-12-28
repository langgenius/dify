"""Named local document inputs; file references are never storage paths or URLs."""

from typing import Literal
from uuid import UUID

from graphon.nodes.start.entities import StartNodeData
from pydantic import BaseModel, ConfigDict

MAX_TEXT_BYTES = 1 << 20


class TextUpload(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    type: Literal["document"]
    transfer_method: Literal["local_file"]
    upload_file_id: UUID


def file_names(start: StartNodeData) -> set[str]:
    """Accept only unambiguous single-document declarations allowing a local .txt upload."""
    names = set()
    if len({v.variable for v in start.variables}) != len(start.variables):
        raise ValueError("Duplicate input name")
    for variable in start.variables:
        if variable.type == "file":
            if (
                variable.default is not None
                or "document" not in (variable.allowed_file_types or ())
                or "local_file" not in (variable.allowed_file_upload_methods or ())
                or (
                    variable.allowed_file_extensions
                    and "txt"
                    not in {
                        s.lower().lstrip(".") for s in variable.allowed_file_extensions
                    }
                )
            ):
                raise ValueError("Unsupported file declaration")
            names.add(variable.variable)
    return names
