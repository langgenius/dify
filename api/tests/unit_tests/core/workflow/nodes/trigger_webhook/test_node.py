import logging
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy.orm import Session

from core.app.entities.app_invoke_entities import InvokeFrom
from core.workflow.file_reference import build_file_reference
from core.workflow.nodes.trigger_webhook.entities import (
    ContentType,
    Method,
    WebhookBodyParameter,
    WebhookData,
    WebhookParameter,
)
from core.workflow.nodes.trigger_webhook.node import (
    TriggerWebhookNode,
    WebhookFileDict,
    WebhookFilePayload,
    _webhook_file_record_id,
    parse_webhook_file,
)
from core.workflow.system_variables import default_system_variables
from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from graphon.enums import WorkflowNodeExecutionStatus
from graphon.file import File, FileTransferMethod, FileType
from graphon.node_events import NodeRunResult
from graphon.runtime import RuntimeState, VariablePool
from graphon.variables import FileVariable, StringVariable
from models import UploadFile
from services.trigger.webhook_service import RawWebhookDataDict
from tests.workflow_test_utils import build_test_graph_init_params, build_test_variable_pool

NODE_ID = "webhook-node-1"
TENANT_ID = "webhook-tenant"


def _build_variable_pool(inputs: dict[str, Any], node_id: str = NODE_ID) -> VariablePool:
    return build_test_variable_pool(variables=default_system_variables(), node_id=node_id, inputs=inputs)


def _create_webhook_node(
    webhook_data: WebhookData,
    variable_pool: VariablePool,
    node_id: str = NODE_ID,
) -> TriggerWebhookNode:
    return TriggerWebhookNode(
        node_id=node_id,
        data=webhook_data,
        init_params=build_test_graph_init_params(tenant_id=TENANT_ID, invoke_from=InvokeFrom.SERVICE_API),
        runtime_state=RuntimeState(workflow_id="test-workflow", variable_pool=variable_pool, start_at=0),
    )


def _configured_outputs(result: NodeRunResult) -> dict[str, object]:
    """Return the outputs of the configured parameters, without system variables and the raw payload."""
    return {
        name: value for name, value in result.outputs.items() if name != "_webhook_raw" and not name.startswith("sys.")
    }


def create_test_file_dict(
    filename: str = "test.jpg",
    file_type: str = "image",
    transfer_method: str = "local_file",
    related_id: str = "related-123",
) -> WebhookFileDict:
    """Create a test file dictionary as it would come from webhook service."""
    return {
        "id": "file-123",
        "tenant_id": "test-tenant",
        "type": file_type,
        "filename": filename,
        "extension": ".jpg",
        "mime_type": "image/jpeg",
        "transfer_method": transfer_method,
        "related_id": related_id,
        "storage_key": "storage-key-123",
        "size": 1024,
        "url": "https://example.com/test.jpg",
        "created_at": 1234567890,
        "used_at": None,
        "hash": "file-hash-123",
    }


def _store_upload(session: Session, name: str, mime_type: str) -> UploadFile:
    upload = UploadFile(
        tenant_id=TENANT_ID,
        storage_type=StorageType.LOCAL,
        key=f"uploads/{name}",
        name=name,
        size=1024,
        extension=name.rpartition(".")[2],
        mime_type=mime_type,
        created_by_role=CreatorUserRole.END_USER,
        created_by="end-user",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        used=False,
        source_url=f"https://example.com/{name}",
    )
    session.add(upload)
    session.commit()
    return upload


def _file_of(upload: UploadFile, file_id: str, file_type: FileType) -> File:
    """Return the file that downstream nodes should receive for a stored upload."""
    return File(
        file_id=file_id,
        file_type=file_type,
        transfer_method=FileTransferMethod.LOCAL_FILE,
        remote_url=upload.source_url,
        reference=build_file_reference(record_id=upload.id),
        filename=upload.name,
        extension=f".{upload.extension}",
        mime_type=upload.mime_type,
        size=upload.size,
        storage_key=upload.key,
    )


@pytest.mark.parametrize(
    ("method", "content_type"),
    [(Method.GET, ContentType.JSON), (Method.POST, ContentType.FORM_DATA)],
)
def test_webhook_node_mixed_parameters(sqlite_session: Session, method: Method, content_type: ContentType) -> None:
    """File dictionaries must reach downstream nodes as FileVariable, next to the plain parameters."""
    upload = _store_upload(sqlite_session, "mixed_test.jpg", "image/jpeg")
    # The declared type wins over the detected one.
    file_dict = create_test_file_dict("mixed_test.jpg", file_type="document", related_id=upload.id)
    # The node replaces this with the id of the referenced record.
    file_dict["upload_file_id"] = "stale-id"
    webhook_data: RawWebhookDataDict = {
        "method": method.value,
        "headers": {"Authorization": "Bearer token123"},
        "query_params": {"version": "v1"},
        "body": {"text_param": "Test message", "number_param": 7, "bool_param": False},
        "files": {"file_param": file_dict},
    }
    data = WebhookData(
        title="Test Webhook",
        method=method,
        content_type=content_type,
        headers=[WebhookParameter(name="Authorization", required=True)],
        params=[WebhookParameter(name="version", required=False)],
        body=[
            WebhookBodyParameter(name="text_param", type="string", required=True),
            WebhookBodyParameter(name="number_param", type="number", required=False),
            WebhookBodyParameter(name="file_param", type="file", required=True),
            WebhookBodyParameter(name="bool_param", type="boolean", required=False),
        ],
    )
    node = _create_webhook_node(data, _build_variable_pool({"webhook_data": webhook_data}))

    result = node._run()

    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert result.outputs["Authorization"] == "Bearer token123"
    assert result.outputs["version"] == "v1"
    assert result.outputs["text_param"] == "Test message"
    assert result.outputs["number_param"] == 7
    assert result.outputs["bool_param"] is False
    file_variable = result.outputs["file_param"]
    assert isinstance(file_variable, FileVariable)
    assert file_variable.name == "file_param"
    assert file_variable.value == _file_of(upload, "file-123", FileType.DOCUMENT)
    assert file_variable.selector == [NODE_ID, "file_param"]
    assert result.outputs["_webhook_raw"] == webhook_data


@pytest.mark.parametrize(
    ("method", "content_type"),
    [(Method.GET, ContentType.JSON), (Method.POST, ContentType.FORM_DATA)],
)
def test_webhook_node_converts_each_file_parameter(
    sqlite_session: Session, method: Method, content_type: ContentType
) -> None:
    image = _store_upload(sqlite_session, "image.jpg", "image/jpeg")
    document = _store_upload(sqlite_session, "document.pdf", "application/pdf")
    # The image and the video share one record id; each parameter must still get its own file.
    files = {
        "image": _file_of(image, "file-1", FileType.IMAGE),
        "document": _file_of(document, "file-2", FileType.DOCUMENT),
        "video": _file_of(image, "file-3", FileType.VIDEO),
    }
    data = WebhookData(
        title="Test Webhook",
        method=method,
        content_type=content_type,
        body=[
            WebhookBodyParameter(name="image", type="file", required=True),
            WebhookBodyParameter(name="document", type="file", required=False),
            WebhookBodyParameter(name="video", type="file", required=True),
            WebhookBodyParameter(name="missing_file", type="file", required=False),
        ],
    )
    webhook_data: RawWebhookDataDict = {
        "method": method.value,
        "headers": {},
        "query_params": {},
        "body": {},
        "files": {name: file.to_dict() for name, file in files.items()},
    }
    variable_pool = _build_variable_pool({"webhook_data": webhook_data}, node_id="1")

    result = _create_webhook_node(data, variable_pool, node_id="1")._run()

    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    for name, file in files.items():
        file_variable = result.outputs[name]
        assert isinstance(file_variable, FileVariable)
        assert file_variable.name == name
        assert file_variable.value == file
        assert file_variable.selector == ["1", name]
    assert not isinstance(result.outputs["missing_file"], FileVariable)


@pytest.mark.parametrize(
    "files",
    [
        pytest.param({}, id="no-files"),
        pytest.param({"file": None}, id="other-name-none"),
        pytest.param({"file": "not_a_dict"}, id="other-name-string"),
        pytest.param({"upload": None}, id="none"),
        pytest.param({"upload": "not_a_dict"}, id="string"),
    ],
)
def test_webhook_node_succeeds_without_usable_file(files: dict[str, str | None]) -> None:
    webhook_data: RawWebhookDataDict = {
        "method": "POST",
        "headers": {},
        "query_params": {},
        "body": {},
        "files": files,
    }
    data = WebhookData(
        title="Test Webhook",
        method=Method.POST,
        content_type=ContentType.FORM_DATA,
        body=[WebhookBodyParameter(name="upload", type="file", required=True)],
    )

    result = _create_webhook_node(data, _build_variable_pool({"webhook_data": webhook_data}))._run()

    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert not isinstance(result.outputs["upload"], FileVariable)
    assert result.outputs["_webhook_raw"] == webhook_data


def test_webhook_node_default_config() -> None:
    config = TriggerWebhookNode.get_default_config()

    assert config == {
        "type": "webhook",
        "config": {
            "method": "get",
            "content_type": "application/json",
            "headers": [],
            "params": [],
            "body": [],
            "async_mode": True,
            "status_code": 200,
            "response_body": "",
            "timeout": 30,
        },
    }
    assert config["config"]["async_mode"] is True

    # Callers may change the result without affecting later calls.
    config["config"]["timeout"] = 60
    config["config"]["headers"].append(WebhookParameter(name="Authorization"))
    fresh_config = TriggerWebhookNode.get_default_config()["config"]
    assert fresh_config["timeout"] == 30
    assert fresh_config["headers"] == []


def test_webhook_node_header_matching() -> None:
    data = WebhookData(
        title="Test Webhook",
        headers=[
            WebhookParameter(name="Accept", required=False),
            WebhookParameter(name="Content-Type", required=True),
            WebhookParameter(name="X-API-KEY", required=True),
            WebhookParameter(name="authorization", required=True),
            WebhookParameter(name="x_trace_id", required=False),
        ],
    )
    variable_pool = _build_variable_pool(
        {
            "webhook_data": {
                "headers": {
                    "Accept": "*/*",
                    "content-type": "application/json",  # lowercase
                    "x-api-key": "key123",  # lowercase
                    "Authorization": "Bearer token",  # different case
                    "X-Trace-Id": "trace-1",  # different case and separator
                    "X-Custom": "custom-value",  # not configured
                },
                "query_params": {},
                "body": {},
                "files": {},
            }
        }
    )

    result = _create_webhook_node(data, variable_pool)._run()

    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert _configured_outputs(result) == {
        "Accept": "*/*",
        "Content_Type": "application/json",
        "X_API_KEY": "key123",
        "authorization": "Bearer token",
        "x_trace_id": "trace-1",
    }
    assert "_webhook_raw" in result.outputs


def test_webhook_node_run_with_query_params() -> None:
    data = WebhookData(
        title="Test Webhook",
        params=[
            WebhookParameter(name="page", required=True),
            WebhookParameter(name="limit", required=False),
            WebhookParameter(name="missing", required=False),
        ],
    )
    variable_pool = _build_variable_pool(
        {
            "webhook_data": {
                "headers": {},
                "query_params": {"page": "1", "limit": "10"},
                "body": {},
                "files": {},
            }
        }
    )

    node = _create_webhook_node(data, variable_pool)

    result = node._run()

    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert _configured_outputs(result) == {"page": "1", "limit": "10", "missing": None}

    # The same node must read the current payload on every run.
    second_payload: RawWebhookDataDict = {
        "method": "GET",
        "headers": {},
        "query_params": {"page": "2"},
        "body": {},
        "files": {},
    }
    node.runtime_state.variable_pool.add([NODE_ID, "webhook_data"], second_payload)

    second_result = node._run()

    assert _configured_outputs(second_result) == {"page": "2", "limit": None, "missing": None}
    assert second_result.outputs["_webhook_raw"] == second_payload


def test_webhook_node_run_with_body_params() -> None:
    data = WebhookData(
        title="Test Webhook",
        body=[
            WebhookBodyParameter(name="message", type="string", required=True),
            WebhookBodyParameter(name="count", type="number", required=False),
            WebhookBodyParameter(name="active", type="boolean", required=False),
            WebhookBodyParameter(name="metadata", type="object", required=False),
        ],
    )
    body: dict[str, Any] = {"message": "Hello World", "count": 42, "active": True, "metadata": {"key": "value"}}
    webhook_data: RawWebhookDataDict = {
        "method": "POST",
        "headers": {},
        "query_params": {},
        "body": body,
        "files": {},
    }

    result = _create_webhook_node(data, _build_variable_pool({"webhook_data": webhook_data}))._run()

    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert result.outputs["message"] == "Hello World"
    assert result.outputs["count"] == 42
    assert result.outputs["active"] is True
    assert result.outputs["metadata"] == {"key": "value"}


def test_webhook_node_run_empty_webhook_data() -> None:
    data = WebhookData(
        title="Test Webhook",
        headers=[WebhookParameter(name="Authorization", required=False)],
        params=[WebhookParameter(name="page", required=False)],
        body=[WebhookBodyParameter(name="message", type="string", required=False)],
    )

    result = _create_webhook_node(data, _build_variable_pool({}))._run()  # No webhook_data

    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert _configured_outputs(result) == {"Authorization": None, "page": None, "message": None}
    assert result.outputs["_webhook_raw"] == {}


def test_webhook_node_reads_own_and_system_variables() -> None:
    inputs: dict[str, Any] = {
        "webhook_data": {"headers": {}, "query_params": {}, "body": {}, "files": {}},
        "other_var": "should_be_included",
    }
    variable_pool = _build_variable_pool(inputs)
    variable_pool.add(["node1", "extra"], StringVariable(name="extra", value="extra_value"))
    variable_pool.add(["sys", "query"], StringVariable(name="query", value="hello"))

    result = _create_webhook_node(WebhookData(title="Test Webhook"), variable_pool)._run()

    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert result.inputs == inputs
    assert result.outputs["sys.query"] == "hello"


@pytest.mark.parametrize(
    "method",
    [Method.GET, Method.POST, Method.PUT, Method.DELETE, Method.PATCH, Method.HEAD],
)
def test_webhook_node_different_methods(method: Method) -> None:
    data = WebhookData(title="Test Webhook", method=method)
    variable_pool = _build_variable_pool({"webhook_data": {"headers": {}, "query_params": {}, "body": {}, "files": {}}})

    node = _create_webhook_node(data, variable_pool)
    result = node._run()

    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert node._node_data.method == method


def test_parse_webhook_file_rejects_non_mapping_and_empty_values() -> None:
    assert parse_webhook_file(None) is None
    assert parse_webhook_file("file-123") is None
    assert parse_webhook_file(["file-123"]) is None
    assert parse_webhook_file({}) is None
    assert parse_webhook_file({"nested": {"id": "file-123"}}) is None
    assert parse_webhook_file({1: "file-123"}) is None


def test_parse_webhook_file_keeps_only_scalar_string_keyed_fields() -> None:
    raw: WebhookFilePayload = {
        "id": "file-123",
        "size": 1024,
        "used_at": None,
        "nested": {"id": "inner"},
        7: "non-string-key",
    }
    parsed = parse_webhook_file(raw)
    assert parsed == {"id": "file-123", "size": 1024, "used_at": None}
    assert raw["nested"] == {"id": "inner"}


def test_parse_webhook_file_keeps_only_values_matching_declared_field_types() -> None:
    parsed = parse_webhook_file({"reference": 42, "related_id": "rel-1", "transfer_method": 7})
    assert parsed == {"related_id": "rel-1"}
    assert _webhook_file_record_id(parsed) == "rel-1"


def test_webhook_file_record_id_prefers_reference_then_related_id() -> None:
    assert _webhook_file_record_id({"reference": "ref-1", "related_id": "rel-1"}) == "ref-1"
    assert _webhook_file_record_id({"reference": "", "related_id": "rel-1"}) == "rel-1"
    assert _webhook_file_record_id({"related_id": ""}) is None
    assert _webhook_file_record_id({}) is None


def test_generate_file_var_without_transfer_method_returns_none() -> None:
    data = WebhookData(
        title="Test Webhook",
        method=Method.POST,
        content_type=ContentType.FORM_DATA,
        body=[WebhookBodyParameter(name="upload", type="file", required=True)],
    )
    node = _create_webhook_node(data, _build_variable_pool({"webhook_data": {}}))

    assert node.generate_file_var("upload", {"id": "file-123"}) is None
    assert node.generate_file_var("upload", {"transfer_method": ""}) is None


def test_generate_file_var_returns_none_when_file_build_fails() -> None:
    data = WebhookData(
        title="Test Webhook",
        method=Method.POST,
        content_type=ContentType.FORM_DATA,
        body=[WebhookBodyParameter(name="upload", type="file", required=True)],
    )
    node = _create_webhook_node(data, _build_variable_pool({"webhook_data": {}}))

    # The real factory rejects the entry before touching storage because "related-123" is not a UUID.
    file = create_test_file_dict(transfer_method="remote_url")
    del file["url"]
    assert node.generate_file_var("upload", file) is None


def test_webhook_node_binary_upload_without_parsable_file_keeps_raw() -> None:
    data = WebhookData(
        title="Test Webhook Binary",
        method=Method.POST,
        content_type=ContentType.BINARY,
        body=[WebhookBodyParameter(name="upload", type="file", required=True)],
    )
    variable_pool = _build_variable_pool(
        {"webhook_data": {"headers": {}, "query_params": {}, "body": {"raw": {"nested": {"id": "x"}}}}}
    )
    node = _create_webhook_node(data, variable_pool)

    result = node._run()

    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert result.outputs["upload"] == {"nested": {"id": "x"}}


def test_generate_file_var_returns_none_for_unknown_transfer_method(caplog: pytest.LogCaptureFixture) -> None:
    data = WebhookData(
        title="Test Webhook",
        method=Method.POST,
        content_type=ContentType.FORM_DATA,
        body=[WebhookBodyParameter(name="upload", type="file", required=True)],
    )
    node = _create_webhook_node(data, _build_variable_pool({"webhook_data": {}}))
    file = create_test_file_dict(transfer_method="unsupported_method")

    with caplog.at_level(logging.ERROR):
        result = node.generate_file_var("upload", file)

    assert result is None
    assert "upload_file_id" not in file
    assert "tool_file_id" not in file
    assert "datasource_file_id" not in file
    assert any(
        "Failed to build FileVariable for webhook file parameter upload" in record.getMessage()
        for record in caplog.records
    )


def test_webhook_node_binary_upload_with_unknown_transfer_method_keeps_raw() -> None:
    data = WebhookData(
        title="Test Webhook Binary",
        method=Method.POST,
        content_type=ContentType.BINARY,
        body=[WebhookBodyParameter(name="upload", type="file", required=True)],
    )
    raw_payload = {"id": "file-123", "transfer_method": "unsupported_method"}
    variable_pool = _build_variable_pool(
        {"webhook_data": {"headers": {}, "query_params": {}, "body": {"raw": raw_payload}}}
    )
    node = _create_webhook_node(data, variable_pool)

    result = node._run()

    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert result.outputs["upload"] == raw_payload


def test_webhook_node_file_param_with_unknown_transfer_method_succeeds_without_file_var() -> None:
    data = WebhookData(
        title="Test Webhook",
        method=Method.POST,
        content_type=ContentType.FORM_DATA,
        body=[WebhookBodyParameter(name="upload", type="file", required=True)],
    )
    webhook_data: RawWebhookDataDict = {
        "method": "POST",
        "headers": {},
        "query_params": {},
        "body": {},
        "files": {"upload": {"id": "file-123", "transfer_method": "unsupported_method"}},
    }
    node = _create_webhook_node(data, _build_variable_pool({"webhook_data": webhook_data}))

    result = node._run()

    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert not isinstance(result.outputs["upload"], FileVariable)
    assert result.outputs["_webhook_raw"] == webhook_data
