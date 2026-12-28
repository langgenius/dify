import json
from collections.abc import Generator, Iterable, Mapping
from datetime import UTC, date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import ClassVar
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import numpy as np
import pytest
from pydantic import JsonValue

import core.tools.utils.message_transformer as mt
from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.app.file_access import FileAccessScope, bind_file_access_scope, get_current_file_access_scope
from core.tools.entities.tool_entities import ToolInvokeMessage
from core.tools.signature import verify_tool_file_signature
from core.tools.tool_engine import ToolEngine
from core.tools.utils.message_transformer import ToolFileMessageTransformer, safe_json_dict, safe_json_value
from models.tools import ToolFile

_UUID_1 = "11111111-2222-4333-8444-555555555555"
_UUID_2 = "66666666-7777-4888-9999-aaaaaaaaaaaa"


class _FakeToolFileManager:
    """Keep the ToolFile returned by the patched file manager for assertions."""

    last_file: ClassVar[ToolFile | None] = None

    def __init__[**P](self, *args: P.args, **kwargs: P.kwargs):
        pass

    def create_file_by_raw(
        self,
        *,
        user_id: str,
        tenant_id: str,
        conversation_id: str | None,
        file_binary: bytes,
        mimetype: str,
        filename: str | None = None,
    ) -> ToolFile:
        tool_file = ToolFile(
            user_id=user_id,
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            file_key="tools/fake-tool-file-id",
            mimetype=mimetype,
            name=filename or "fake-tool-file.bin",
            size=len(file_binary),
        )
        tool_file.id = "fake-tool-file-id"
        _FakeToolFileManager.last_file = tool_file
        return tool_file


def _gen(messages: Iterable[ToolInvokeMessage]) -> Generator[ToolInvokeMessage]:
    yield from messages


def _json_message_of(message: ToolInvokeMessage) -> ToolInvokeMessage.JsonMessage:
    """Narrow a message payload to JsonMessage, since MessageType also covers non-JSON payloads."""
    assert isinstance(message.message, ToolInvokeMessage.JsonMessage)
    return message.message


class TestMessageTransformerCases:
    @staticmethod
    @pytest.fixture(autouse=True)
    def _patch_tool_file_manager(monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
        # Patch the manager used inside the transformer module
        monkeypatch.setattr(mt, "ToolFileManager", _FakeToolFileManager)
        # also ensure predictable URL generation (no need to patch; uses id and extension only)
        yield
        _FakeToolFileManager.last_file = None

    @staticmethod
    @pytest.mark.parametrize("mime_type", [None, ""], ids=["none", "empty"])
    def test_transform_tool_invoke_messages_with_empty_mimetype_can_be_extracted(mime_type: str | None) -> None:
        """An empty BLOB MIME survives transformation and extracts as an octet-stream attachment."""
        blob = b"hello"
        msg = ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.BLOB,
            message=ToolInvokeMessage.BlobMessage(blob=blob),
            meta={"mime_type": mime_type, "filename": "greeting"},
        )

        # Act
        out = list(
            mt.ToolFileMessageTransformer.transform_tool_invoke_messages(
                messages=_gen([msg]),
                user_id="u1",
                tenant_id="t1",
                conversation_id="c1",
            )
        )

        # The file manager receives a usable MIME type for either empty value.
        assert _FakeToolFileManager.last_file is not None
        assert _FakeToolFileManager.last_file.mimetype == "application/octet-stream"

        # Should yield a BINARY_LINK (not IMAGE_LINK) and the URL ends with .bin
        assert len(out) == 1
        o = out[0]
        assert o.type == ToolInvokeMessage.MessageType.BINARY_LINK
        assert isinstance(o.message, ToolInvokeMessage.TextMessage)
        assert urlsplit(o.message.text).path.endswith(".bin")
        # The transformer preserves the original MIME metadata.
        assert o.meta is not None
        assert o.meta["mime_type"] == mime_type
        assert o.meta["tool_file_id"] == "fake-tool-file-id"

        binaries = list(ToolEngine._extract_tool_response_binary_and_text(out))

        assert len(binaries) == 1
        assert binaries[0].mimetype == "application/octet-stream"
        assert binaries[0].url == o.message.text

    @staticmethod
    def test_transform_tool_invoke_messages_prefers_filename_extension_over_mimetype() -> None:
        msg = ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.BLOB,
            message=ToolInvokeMessage.BlobMessage(blob=b"docx"),
            meta={"mime_type": "application/octet-stream", "filename": "report.docx"},
        )

        out = list(
            mt.ToolFileMessageTransformer.transform_tool_invoke_messages(
                messages=_gen([msg]),
                user_id="u1",
                tenant_id="t1",
                conversation_id="c1",
            )
        )

        assert _FakeToolFileManager.last_file is not None
        assert _FakeToolFileManager.last_file.name == "report.docx"
        assert len(out) == 1
        assert isinstance(out[0].message, ToolInvokeMessage.TextMessage)
        assert urlsplit(out[0].message.text).path.endswith(".docx")

    @staticmethod
    def test_transform_tool_invoke_messages_parses_existing_tool_file_link_meta() -> None:
        msg = ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.IMAGE_LINK,
            message=ToolInvokeMessage.TextMessage(text="/files/tools/existing-tool-file.png"),
            meta={},
        )

        out = list(
            mt.ToolFileMessageTransformer.transform_tool_invoke_messages(
                messages=_gen([msg]),
                user_id="u1",
                tenant_id="t1",
                conversation_id="c1",
            )
        )

        assert len(out) == 1
        assert out[0].meta is not None
        assert out[0].meta["tool_file_id"] == "existing-tool-file"

    @staticmethod
    def test_transform_tool_invoke_messages_grants_tool_file_to_current_end_user_scope() -> None:
        """Workflow-as-tool LLM nodes need a grant for plugin files (#41169)."""
        msg = ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.IMAGE_LINK,
            message=ToolInvokeMessage.TextMessage(text="/files/tools/existing-tool-file.png"),
            meta={},
        )
        scope = FileAccessScope(
            tenant_id="t1",
            user_id="end-user-1",
            user_from=UserFrom.END_USER,
            invoke_from=InvokeFrom.WEB_APP,
        )

        with bind_file_access_scope(scope):
            list(
                mt.ToolFileMessageTransformer.transform_tool_invoke_messages(
                    messages=_gen([msg]),
                    user_id="u1",
                    tenant_id="t1",
                    conversation_id="c1",
                )
            )
            current_scope = get_current_file_access_scope()

        assert current_scope is not None
        assert "existing-tool-file" in current_scope.granted_tool_file_ids

    @staticmethod
    def test_get_tool_file_url_returns_signed_url() -> None:
        """get_tool_file_url must sign the URL with timestamp/nonce/sign (#39222)."""
        tool_file_id = "signed-tool-file-123"
        url = mt.ToolFileMessageTransformer.get_tool_file_url(tool_file_id, ".png")

        assert url.split("?")[0].endswith(f"/files/tools/{tool_file_id}.png")

        query = parse_qs(urlsplit(url).query)
        timestamp = query["timestamp"][0]
        nonce = query["nonce"][0]
        sign = query["sign"][0]

        assert verify_tool_file_signature(tool_file_id, timestamp, nonce, sign)


def _assert_same_json_value(actual: object, expected: JsonValue) -> None:
    """Compare values and types: ``repr`` also separates True from 1, 1.0 from 1, and a list from a tuple."""
    assert actual == expected
    assert repr(actual) == repr(expected)


class TestSafeJsonValue:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            pytest.param(datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC), "2024-01-01T12:00:00+00:00", id="utc-datetime"),
            pytest.param(date(2024, 1, 1), "2024-01-01", id="date"),
            pytest.param(UUID(_UUID_1), _UUID_1, id="uuid"),
            pytest.param(Decimal("123.456"), 123.456, id="decimal"),
            pytest.param(b"Hello, World!", "Hello, World!", id="utf8-bytes"),
            pytest.param(b"\xff\xfe\xfd", "fffefd", id="non-utf8-bytes"),
            pytest.param(memoryview(b"test data"), "746573742064617461", id="memoryview"),
            pytest.param(np.array([1, 2, 3, 4]), [1, 2, 3, 4], id="integer-array"),
            pytest.param(np.array([[1, 2], [3, 4]]), [[1, 2], [3, 4]], id="two-dimensional-array"),
            pytest.param(np.array([1.5, 2.7, 3.25]), [1.5, 2.7, 3.25], id="float-array"),
            pytest.param("string", "string", id="string"),
            pytest.param(42, 42, id="integer"),
            pytest.param(3.25, 3.25, id="float"),
            pytest.param(True, True, id="true"),
            pytest.param(False, False, id="false"),
            pytest.param(None, None, id="none"),
            pytest.param((1, "string", 3.25), [1, "string", 3.25], id="tuple"),
            pytest.param(
                [
                    "string",
                    42,
                    3.25,
                    True,
                    [1, 2, 3],
                    {"key": "value"},
                    datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC),
                    Decimal("123.456"),
                    UUID(_UUID_1),
                ],
                [
                    "string",
                    42,
                    3.25,
                    True,
                    [1, 2, 3],
                    {"key": "value"},
                    "2024-01-01T12:00:00+00:00",
                    123.456,
                    _UUID_1,
                ],
                id="mixed-list",
            ),
            pytest.param(
                {
                    "string": "value",
                    "number": 42,
                    "float": 3.25,
                    "boolean": True,
                    "list": [1, 2, 3],
                    "nested": {"key": "value"},
                },
                {
                    "string": "value",
                    "number": 42,
                    "float": 3.25,
                    "boolean": True,
                    "list": [1, 2, 3],
                    "nested": {"key": "value"},
                },
                id="plain-dict",
            ),
            pytest.param(
                {
                    "dates": [date(2024, 1, 1), date(2024, 1, 2)],
                    "timestamps": [
                        datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC),
                        datetime(2024, 1, 2, 12, 0, 0, tzinfo=UTC),
                    ],
                    "numbers": [Decimal("123.456"), Decimal("789.012")],
                    "identifiers": [UUID(_UUID_1), UUID(_UUID_2)],
                    "binary_data": [b"hello", b"world"],
                    "arrays": [np.array([1, 2, 3]), np.array([4, 5, 6])],
                },
                {
                    "dates": ["2024-01-01", "2024-01-02"],
                    "timestamps": ["2024-01-01T12:00:00+00:00", "2024-01-02T12:00:00+00:00"],
                    "numbers": [123.456, 789.012],
                    "identifiers": [_UUID_1, _UUID_2],
                    "binary_data": ["hello", "world"],
                    "arrays": [[1, 2, 3], [4, 5, 6]],
                },
                id="dict-of-lists",
            ),
        ],
    )
    def test_conversion(self, value: object, expected: JsonValue) -> None:
        _assert_same_json_value(safe_json_value(value), expected)

    def test_naive_datetime_is_read_as_local_time_and_written_in_utc(self) -> None:
        naive = datetime(2024, 1, 1, 12, 0, 0)

        result = safe_json_value(naive)

        assert isinstance(result, str)
        assert result[10] == "T"
        assert result.endswith("+00:00")
        assert datetime.fromisoformat(result).timestamp() == naive.timestamp()

    def test_set_becomes_list(self) -> None:
        result = safe_json_value({1, "string", 3.25})

        assert isinstance(result, list)
        # Set order is not guaranteed.
        assert sorted(result, key=str) == [1, 3.25, "string"]


class TestSafeJsonDict:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            pytest.param(dict[str, object](), dict[str, object](), id="empty"),
            pytest.param(
                {
                    "string": "value",
                    "number": 42,
                    "datetime": datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC),
                    "decimal": Decimal("123.456"),
                },
                {"string": "value", "number": 42, "datetime": "2024-01-01T12:00:00+00:00", "decimal": 123.456},
                id="flat",
            ),
            pytest.param(
                {
                    "level1": {
                        "level2": {
                            "datetime": datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC),
                            "decimal": Decimal("123.456"),
                        }
                    }
                },
                {"level1": {"level2": {"datetime": "2024-01-01T12:00:00+00:00", "decimal": 123.456}}},
                id="nested",
            ),
        ],
    )
    def test_conversion(self, value: dict[str, object], expected: dict[str, JsonValue]) -> None:
        _assert_same_json_value(safe_json_dict(value), expected)

    @pytest.mark.parametrize("value", ["not a dict", [1, 2, 3], 42, MappingProxyType({"key": 1})])
    def test_invalid_input_type(self, value: str | list[int] | int | Mapping[str, int]) -> None:
        """Reject non-dict inputs with the existing error even if they supply items()."""
        with pytest.raises(TypeError, match=r"safe_json_dict\(\) expects a dictionary \(dict\) as input"):
            safe_json_dict(value)

    def test_unknown_nested_values_and_non_string_keys_pass_through(self) -> None:
        sentinel = object()
        payload = {7: {"values": [sentinel]}}
        assert safe_json_dict(payload) == payload


@pytest.mark.parametrize(
    ("json_object", "expected"),
    [
        pytest.param(
            {
                "timestamp": datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC),
                "amount": Decimal("123.45"),
                "id": UUID(_UUID_1),
                "binary": b"test data",
                "array": np.array([1, 2, 3]),
            },
            {
                "timestamp": "2024-01-01T12:00:00+00:00",
                "amount": 123.45,
                "id": _UUID_1,
                "binary": "test data",
                "array": [1, 2, 3],
            },
            id="flat",
        ),
        pytest.param(
            {
                "level1": {
                    "level2": {
                        "level3": {
                            "dates": [date(2024, 1, 1), date(2024, 1, 2)],
                            "timestamps": [datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC)],
                            "numbers": [Decimal("1.1"), Decimal("2.2")],
                            "arrays": [np.array([1, 2]), np.array([3, 4])],
                        }
                    }
                }
            },
            {
                "level1": {
                    "level2": {
                        "level3": {
                            "dates": ["2024-01-01", "2024-01-02"],
                            "timestamps": ["2024-01-01T12:00:00+00:00"],
                            "numbers": [1.1, 2.2],
                            "arrays": [[1, 2], [3, 4]],
                        }
                    }
                }
            },
            id="deeply-nested",
        ),
        pytest.param(
            {
                "metadata": {
                    "created_at": datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC),
                    "version": Decimal("1.0"),
                    "tags": ["tag1", "tag2"],
                },
                "data": {"values": np.array([1.1, 2.2, 3.3]), "binary": b"binary content"},
            },
            {
                "metadata": {"created_at": "2024-01-01T12:00:00+00:00", "version": 1.0, "tags": ["tag1", "tag2"]},
                "data": {"values": [1.1, 2.2, 3.3], "binary": "binary content"},
            },
            id="metadata-and-data",
        ),
        pytest.param(
            {"null_value": None, "empty_string": "", "zero": 0, "false_value": False},
            {"null_value": None, "empty_string": "", "zero": 0, "false_value": False},
            id="falsy-values",
        ),
        pytest.param(
            {
                "large_int": 2**63 - 1,
                "large_float": 1.7976931348623157e308,
                "small_float": 2.2250738585072014e-308,
            },
            {
                "large_int": 9223372036854775807,
                "large_float": 1.7976931348623157e308,
                "small_float": 2.2250738585072014e-308,
            },
            id="extreme-numbers",
        ),
        pytest.param(
            {
                "user_profile": {
                    "id": UUID(_UUID_1),
                    "name": "John Doe",
                    "email": "john@example.com",
                    "created_at": datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC),
                    "last_login": datetime(2024, 1, 15, 14, 30, 0, tzinfo=UTC),
                    "preferences": {"theme": "dark", "language": "en", "timezone": "UTC"},
                },
                "analytics": {
                    "session_count": 42,
                    "total_time": Decimal("123.45"),
                    "metrics": np.array([1.1, 2.2, 3.3, 4.4, 5.5]),
                    "events": [
                        {
                            "timestamp": datetime(2024, 1, 1, 10, 0, 0, tzinfo=UTC),
                            "action": "login",
                            "duration": Decimal("5.67"),
                        },
                        {
                            "timestamp": datetime(2024, 1, 1, 11, 0, 0, tzinfo=UTC),
                            "action": "logout",
                            "duration": Decimal("3600.0"),
                        },
                    ],
                },
                "files": [
                    {
                        "id": UUID(_UUID_2),
                        "name": "document.pdf",
                        "size": 1024,
                        "uploaded_at": datetime(2024, 1, 1, 9, 0, 0, tzinfo=UTC),
                        "checksum": b"abc123def456",
                    }
                ],
            },
            {
                "user_profile": {
                    "id": _UUID_1,
                    "name": "John Doe",
                    "email": "john@example.com",
                    "created_at": "2024-01-01T12:00:00+00:00",
                    "last_login": "2024-01-15T14:30:00+00:00",
                    "preferences": {"theme": "dark", "language": "en", "timezone": "UTC"},
                },
                "analytics": {
                    "session_count": 42,
                    "total_time": 123.45,
                    "metrics": [1.1, 2.2, 3.3, 4.4, 5.5],
                    "events": [
                        {"timestamp": "2024-01-01T10:00:00+00:00", "action": "login", "duration": 5.67},
                        {"timestamp": "2024-01-01T11:00:00+00:00", "action": "logout", "duration": 3600.0},
                    ],
                },
                "files": [
                    {
                        "id": _UUID_2,
                        "name": "document.pdf",
                        "size": 1024,
                        "uploaded_at": "2024-01-01T09:00:00+00:00",
                        "checksum": "abc123def456",
                    }
                ],
            },
            id="lists-of-dicts",
        ),
    ],
)
def test_transformer_makes_json_messages_serializable(
    json_object: dict[str, object], expected: dict[str, JsonValue]
) -> None:
    message = ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.JSON,
        message=ToolInvokeMessage.JsonMessage(json_object=json_object),
    )

    transformed = list(
        ToolFileMessageTransformer.transform_tool_invoke_messages(
            _gen([message]), user_id="test_user", tenant_id="test_tenant"
        )
    )

    assert len(transformed) == 1
    assert transformed[0].type == ToolInvokeMessage.MessageType.JSON
    actual = _json_message_of(transformed[0]).json_object
    _assert_same_json_value(actual, expected)
    _assert_same_json_value(json.loads(json.dumps(actual, ensure_ascii=False)), expected)
