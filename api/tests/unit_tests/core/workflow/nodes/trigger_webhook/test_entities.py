import re

import pytest
from dify_runner_core.nodes.trigger_webhook.entities import (
    Method,
    WebhookBodyParameter,
    WebhookData,
)
from pydantic import ValidationError


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("get", Method.GET),
        ("post", Method.POST),
        ("head", Method.HEAD),
        ("patch", Method.PATCH),
        ("put", Method.PUT),
        ("delete", Method.DELETE),
    ],
)
def test_webhook_data_accepts_method_in_any_case(value: str, expected: Method) -> None:
    assert WebhookData.model_validate({"title": "Test", "method": value}).method is expected
    assert WebhookData.model_validate({"title": "Test", "method": value.upper()}).method is expected


@pytest.mark.parametrize(
    "param_type",
    [
        "string",
        "number",
        "boolean",
        "object",
        "array[string]",
        "array[number]",
        "array[boolean]",
        "array[object]",
        "file",
    ],
)
def test_webhook_body_parameter_accepts_type(param_type: str) -> None:
    param = WebhookBodyParameter.model_validate({"name": "test", "type": param_type, "required": True})
    assert param.type == param_type
    assert param.required is True


def test_webhook_body_parameter_rejects_file_array() -> None:
    # A real segment type that webhook bodies do not support.
    with pytest.raises(ValidationError, match=re.escape("Unsupported webhook body parameter type: array[file]")):
        WebhookBodyParameter.model_validate({"name": "test", "type": "array[file]"})


def test_webhook_data_accepts_scalar_query_param_types() -> None:
    param_types = ["string", "number", "boolean"]
    data = WebhookData.model_validate(
        {"title": "Test", "params": [{"name": param_type, "type": param_type} for param_type in param_types]}
    )
    assert [param.type for param in data.params] == param_types


@pytest.mark.parametrize(
    ("field", "param_type", "message"),
    [
        # Headers stay string-only because runtime does not coerce header values.
        ("headers", "number", "Unsupported webhook header parameter type: number"),
        ("headers", "boolean", "Unsupported webhook header parameter type: boolean"),
        ("headers", "object", "Unsupported webhook parameter type: object"),
        ("headers", "array[string]", "Unsupported webhook parameter type: array[string]"),
        ("headers", "file", "Unsupported webhook parameter type: file"),
        # Query params only support scalar conversions.
        ("params", "object", "Unsupported webhook parameter type: object"),
        ("params", "array[string]", "Unsupported webhook parameter type: array[string]"),
        ("params", "array[number]", "Unsupported webhook parameter type: array[number]"),
        ("params", "array[boolean]", "Unsupported webhook parameter type: array[boolean]"),
        ("params", "array[object]", "Unsupported webhook parameter type: array[object]"),
        ("params", "file", "Unsupported webhook parameter type: file"),
    ],
)
def test_webhook_data_rejects_parameter_type(field: str, param_type: str, message: str) -> None:
    with pytest.raises(ValidationError, match=re.escape(message)):
        WebhookData.model_validate({"title": "Test", field: [{"name": "test", "type": param_type}]})


def test_webhook_data_sync_mode() -> None:
    assert WebhookData.SyncMode.SYNC == "async"  # Note: confusingly named but correct
