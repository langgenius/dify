from collections.abc import Mapping
from decimal import Decimal
from typing import Any, overload

from pydantic import BaseModel

from dify_graph.file.models import File
from dify_graph.variables import SecretVariable, Segment, SegmentGroup


class WorkflowRuntimeTypeConverter:
    @overload
    def to_json_encodable(self, value: Mapping[str, Any]) -> Mapping[str, Any]: ...
    @overload
    def to_json_encodable(self, value: None) -> None: ...

    def to_json_encodable(self, value: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
        """Convert runtime values to JSON-serializable structures."""

        result = self.value_to_json_encodable_recursive(value)
        if isinstance(result, Mapping) or result is None:
            return result
        return {}

    def value_to_json_encodable_recursive(self, value: Any):
        if value is None:
            return value
        if isinstance(value, (bool, int, str, float)):
            return value
        if isinstance(value, Decimal):
            # Convert Decimal to float for JSON serialization
            return float(value)
        if isinstance(value, Segment):
            return self.value_to_json_encodable_recursive(value.value)
        if isinstance(value, File):
            return value.to_dict()
        if isinstance(value, BaseModel):
            return value.model_dump(mode="json")
        if isinstance(value, dict):
            res = {}
            for k, v in value.items():
                res[k] = self.value_to_json_encodable_recursive(v)
            return res
        if isinstance(value, list):
            res_list = []
            for item in value:
                res_list.append(self.value_to_json_encodable_recursive(item))
            return res_list
        return value


def _is_sensitive(segment: Segment) -> bool:
    """Only groups containing a secret need masking. Other groups retain their list structure."""
    if isinstance(segment, SecretVariable):
        return True
    if isinstance(segment, SegmentGroup):
        return any(_is_sensitive(child) for child in segment.value)
    return False


class WorkflowResponseTypeConverter(WorkflowRuntimeTypeConverter):
    """Encode workflow events for streams and traces without changing values used for execution or storage."""

    def value_to_json_encodable_recursive(self, value: Any) -> Any:
        if isinstance(value, Segment) and _is_sensitive(value):
            return value.log
        if isinstance(value, Mapping) and not isinstance(value, dict):
            value = dict(value)
        if isinstance(value, tuple):
            value = list(value)
        return super().value_to_json_encodable_recursive(value)
