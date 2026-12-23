import re

import pytest
from pydantic import ValidationError

from core.workflow.nodes.trigger_webhook.entities import (
    ContentType,
    Method,
    WebhookBodyParameter,
    WebhookData,
    WebhookParameter,
)

type ParameterModel = type[WebhookParameter] | type[WebhookBodyParameter]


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
    ("value", "expected"),
    [
        ("application/json", ContentType.JSON),
        ("multipart/form-data", ContentType.FORM_DATA),
        ("application/x-www-form-urlencoded", ContentType.FORM_URLENCODED),
        ("text/plain", ContentType.TEXT),
        ("application/octet-stream", ContentType.BINARY),
    ],
)
def test_webhook_data_accepts_content_type_string(value: str, expected: ContentType) -> None:
    assert WebhookData.model_validate({"title": "Test", "content_type": value}).content_type is expected


@pytest.mark.parametrize("model", [WebhookParameter, WebhookBodyParameter])
def test_parameter_defaults(model: ParameterModel) -> None:
    assert model(name="message").model_dump() == {"name": "message", "type": "string", "required": False}


@pytest.mark.parametrize("model", [WebhookParameter, WebhookBodyParameter])
@pytest.mark.parametrize("name", ["api_key", "X-Custom-Header-123", ""])
def test_parameter_keeps_name_and_required(model: ParameterModel, name: str) -> None:
    param = model(name=name, required=True)
    assert param.name == name
    assert param.required is True


@pytest.mark.parametrize("model", [WebhookParameter, WebhookBodyParameter])
def test_parameter_requires_name(model: ParameterModel) -> None:
    with pytest.raises(ValidationError) as exc_info:
        model.model_validate({})
    assert [(error["loc"], error["type"]) for error in exc_info.value.errors()] == [(("name",), "missing")]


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


@pytest.mark.parametrize(
    ("param_type", "message"),
    [
        ("invalid_type", "Input should be"),
        # A real segment type that webhook bodies do not support.
        ("array[file]", "Unsupported webhook body parameter type: array[file]"),
    ],
)
def test_webhook_body_parameter_rejects_type(param_type: str, message: str) -> None:
    with pytest.raises(ValidationError, match=re.escape(message)):
        WebhookBodyParameter.model_validate({"name": "test", "type": param_type})


def test_webhook_data_defaults() -> None:
    data = WebhookData(title="Test Webhook")

    assert data.title == "Test Webhook"
    assert data.method == Method.GET
    assert data.content_type == ContentType.JSON
    assert data.headers == []
    assert data.params == []
    assert data.body == []
    assert data.status_code == 200
    assert data.response_body == ""
    assert data.webhook_id is None
    assert data.timeout == 30


def test_webhook_data_creation_full() -> None:
    headers = [
        WebhookParameter(name="Authorization", required=True),
        WebhookParameter(name="Content-Type", required=False),
    ]
    params = [
        WebhookParameter(name="version", required=True),
        WebhookParameter(name="format", required=False),
    ]
    body = [
        WebhookBodyParameter.model_validate({"name": "message", "type": "string", "required": True}),
        WebhookBodyParameter.model_validate({"name": "count", "type": "number", "required": False}),
        WebhookBodyParameter.model_validate({"name": "upload", "type": "file", "required": True}),
    ]

    data = WebhookData(
        title="Full Webhook Test",
        desc="A comprehensive webhook test",
        method=Method.POST,
        content_type=ContentType.FORM_DATA,
        headers=headers,
        params=params,
        body=body,
        status_code=201,
        response_body='{"success": true}',
        webhook_id="webhook_123",
        timeout=60,
    )

    assert data.title == "Full Webhook Test"
    assert data.desc == "A comprehensive webhook test"
    assert data.method == Method.POST
    assert data.content_type == ContentType.FORM_DATA
    assert data.headers == headers
    assert data.params == params
    assert data.body == body
    assert data.status_code == 201
    assert data.response_body == '{"success": true}'
    assert data.webhook_id == "webhook_123"
    assert data.timeout == 60


@pytest.mark.parametrize(
    ("method", "content_type", "dumped_method", "dumped_content_type"),
    [
        (Method.POST, ContentType.JSON, "post", "application/json"),
        (Method.GET, ContentType.FORM_DATA, "get", "multipart/form-data"),
    ],
)
def test_webhook_data_model_dump(
    method: Method, content_type: ContentType, dumped_method: str, dumped_content_type: str
) -> None:
    data = WebhookData(
        title="Test Webhook",
        method=method,
        content_type=content_type,
        headers=[WebhookParameter(name="Authorization", required=True)],
        params=[WebhookParameter(name="version", required=False)],
        body=[WebhookBodyParameter.model_validate({"name": "message", "type": "string", "required": True})],
    )

    dumped = data.model_dump()

    assert dumped["title"] == "Test Webhook"
    assert dumped["method"] == dumped_method
    assert dumped["content_type"] == dumped_content_type
    assert dumped["headers"] == [{"name": "Authorization", "type": "string", "required": True}]
    assert dumped["params"] == [{"name": "version", "type": "string", "required": False}]
    assert dumped["body"] == [{"name": "message", "type": "string", "required": True}]
    assert data.model_dump(by_alias=True) == dumped


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("method", "invalid_method"),
        ("content_type", "invalid/type"),
        ("status_code", "invalid"),
        ("timeout", "invalid"),
    ],
)
def test_webhook_data_rejects_invalid_field(field: str, value: str) -> None:
    with pytest.raises(ValidationError) as exc_info:
        WebhookData.model_validate({"title": "Test", field: value})
    assert [error["loc"] for error in exc_info.value.errors()] == [(field,)]


def test_webhook_data_converts_numeric_strings() -> None:
    data = WebhookData.model_validate({"title": "Test", "status_code": "201", "timeout": "60"})
    assert data.status_code == 201
    assert data.timeout == 60


def test_webhook_data_copies_input_sequence() -> None:
    headers = [WebhookParameter(name="test")]
    data = WebhookData(title="Test", headers=headers)

    headers.append(WebhookParameter(name="test2"))

    assert data.headers == [WebhookParameter(name="test")]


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
