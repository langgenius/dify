import math
from collections.abc import Callable, Iterator
from copy import deepcopy

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import JsonValue

from core.workflow.llm_environment_variable import LLMEnvironmentVariable, dump_environment_variable
from factories import variable_factory
from factories.variable_factory import TypeMismatchError, build_segment, build_segment_with_type
from graphon.file import File, FileTransferMethod, FileType
from graphon.variables import (
    ArrayNumberVariable,
    ArrayObjectVariable,
    ArrayStringVariable,
    FloatVariable,
    IntegerVariable,
    ObjectVariable,
    SecretVariable,
    StringVariable,
)
from graphon.variables.exc import VariableError
from graphon.variables.segments import (
    ArrayAnySegment,
    ArrayFileSegment,
    ArrayNumberSegment,
    ArrayObjectSegment,
    ArrayStringSegment,
    BooleanSegment,
    FileSegment,
    FloatSegment,
    IntegerSegment,
    NoneSegment,
    ObjectSegment,
    Segment,
    StringSegment,
)
from graphon.variables.types import SegmentType


def _remote_image() -> File:
    return File(
        file_id="image_id",
        tenant_id="test_tenant_id",
        file_type=FileType.IMAGE,
        transfer_method=FileTransferMethod.REMOTE_URL,
        remote_url="https://test.example.com/image.png",
        filename="image",
        extension=".png",
        mime_type="image/png",
        size=1000,
        storage_key="test_storage_key",
    )


def _remote_document() -> File:
    return File(
        file_id="remote_document_id",
        tenant_id="test_tenant_id",
        file_type=FileType.DOCUMENT,
        transfer_method=FileTransferMethod.REMOTE_URL,
        remote_url="https://test.example.com/document.txt",
        filename="document",
        extension=".txt",
        mime_type="text/plain",
        size=500,
    )


def _local_document() -> File:
    return File(
        file_id="document_id",
        tenant_id="test_tenant_id",
        file_type=FileType.DOCUMENT,
        transfer_method=FileTransferMethod.LOCAL_FILE,
        related_id="document_relation_id",
        filename="document",
        extension=".txt",
        mime_type="text/plain",
        size=500,
    )


def _local_video() -> File:
    return File(
        file_id="video_id",
        tenant_id="test_tenant_id",
        file_type=FileType.VIDEO,
        transfer_method=FileTransferMethod.LOCAL_FILE,
        related_id="video_relation_id",
        filename="video",
        extension=".mp4",
        mime_type="video/mp4",
        size=5000,
    )


def _local_audio() -> File:
    return File(
        file_id="audio_id",
        tenant_id="test_tenant_id",
        file_type=FileType.AUDIO,
        transfer_method=FileTransferMethod.LOCAL_FILE,
        related_id="audio_relation_id",
        filename="audio",
        extension=".mp3",
        mime_type="audio/mpeg",
        size=3000,
    )


@pytest.mark.parametrize(
    ("value_type", "value", "expected_class"),
    [
        ("string", "Hello, World!", StringVariable),
        ("string", "", StringVariable),
        ("number", 42, IntegerVariable),
        ("number", 3.456, FloatVariable),
        ("integer", 42, IntegerVariable),
        ("integer", 1.5, FloatVariable),
        ("float", 3.456, FloatVariable),
        ("float", 2, IntegerVariable),
        ("secret", "secret_value", SecretVariable),
        ("object", {"key1": "text", "key2": 2}, ObjectVariable),
        ("array[string]", ["text", "other", "text"], ArrayStringVariable),
        ("array[number]", [1, 2.0, 1], ArrayNumberVariable),
        (
            "array[object]",
            [{"key1": "text", "key2": 1}, {"key1": "other", "key2": 2}, {"key1": "text", "key2": 1}],
            ArrayObjectVariable,
        ),
    ],
)
def test_build_conversation_variable(value_type: str, value: JsonValue, expected_class: type[Segment]) -> None:
    # Taken before the call, so a value that the factory changes in place no longer matches.
    # repr also tells 2 from 2.0, so a number element must keep its own type.
    expected_repr = repr(value)

    result = variable_factory.build_conversation_variable_from_mapping(
        {
            "id": "variable-id",
            "value_type": value_type,
            "name": "test_variable",
            "description": "Description of the variable.",
            "value": value,
        }
    )

    assert type(result) is expected_class
    assert repr(result.value) == expected_repr
    assert result.id == "variable-id"
    assert result.name == "test_variable"
    assert result.description == "Description of the variable."
    assert result.selector == ["conversation", "test_variable"]


def test_llm_environment_variable() -> None:
    result = variable_factory.build_environment_variable_from_mapping(
        {
            "value_type": "llm",
            "name": "for_summarize",
            "value": {
                "provider": "langgenius/openai/openai",
                "name": "gpt-4o-mini",
                "mode": "chat",
                "completion_params": {"temperature": 0.8},
            },
        }
    )

    assert isinstance(result, LLMEnvironmentVariable)
    assert result.value_type == SegmentType.OBJECT
    assert result.selector == ["env", "for_summarize"]
    dumped = dump_environment_variable(result, mode="json")
    assert dumped["value_type"] == "llm"
    assert dumped["value"]["completion_params"] == {"temperature": 0.8}


def test_llm_environment_variable_normalizes_selector_to_name() -> None:
    result = variable_factory.build_environment_variable_from_mapping(
        {
            "value_type": "llm",
            "name": "for_summarize",
            "selector": ["env", "different_name"],
            "value": {"provider": "langgenius/openai/openai", "name": "gpt-4o-mini", "mode": "chat"},
        }
    )

    assert result.selector == ["env", "for_summarize"]


@pytest.mark.parametrize(
    "value",
    [
        {"provider": "provider", "name": "model"},
        {"provider": "provider", "name": "model", "mode": "embedding"},
        {"provider": "", "name": "model", "mode": "chat"},
        {"provider": "provider", "name": "model", "mode": "chat", "completion_params": []},
    ],
)
def test_llm_environment_variable_rejects_invalid_model_selection(value: dict[str, object]) -> None:
    with pytest.raises(VariableError, match="invalid LLM environment variable"):
        variable_factory.build_environment_variable_from_mapping(
            {"value_type": "llm", "name": "shared_model", "value": value}
        )


def test_invalid_value_type() -> None:
    test_data = {"value_type": "unknown", "name": "test_invalid", "value": "value"}
    with pytest.raises(VariableError, match="not supported value type unknown"):
        variable_factory.build_conversation_variable_from_mapping(test_data)


@pytest.mark.parametrize("value_type", ["number", "integer", "float"])
@pytest.mark.parametrize("value", [True, False, "123"])
def test_build_conversation_variable_rejects_invalid_number_values(value_type: str, value: JsonValue) -> None:
    with pytest.raises(VariableError, match=f"invalid number value {value}"):
        variable_factory.build_conversation_variable_from_mapping(
            {"value_type": value_type, "name": "test_number", "value": value}
        )


def test_variable_cannot_large_than_200_kb() -> None:
    with pytest.raises(VariableError, match=r"variable size \d+ exceeds limit 204800"):
        variable_factory.build_conversation_variable_from_mapping(
            {
                "value_type": "string",
                "name": "test_text",
                "value": "a" * 1024 * 201,
            }
        )


def test_conversation_variable_description_cannot_exceed_255_chars() -> None:
    with pytest.raises(VariableError, match="description of variable 'test_text' is too long"):
        variable_factory.build_conversation_variable_from_mapping(
            {
                "value_type": "string",
                "name": "test_text",
                "value": "value",
                "description": "a" * 256,
            }
        )


@pytest.mark.parametrize(
    ("value", "expected_class", "expected_type"),
    [
        (None, NoneSegment, SegmentType.NONE),
        (0, IntegerSegment, SegmentType.INTEGER),
        (0.0, FloatSegment, SegmentType.FLOAT),
        ("", StringSegment, SegmentType.STRING),
        ({"key1": None}, ObjectSegment, SegmentType.OBJECT),
        ([], ArrayAnySegment, SegmentType.ARRAY_ANY),
        ([None], ArrayAnySegment, SegmentType.ARRAY_ANY),
        ([None, None, None], ArrayAnySegment, SegmentType.ARRAY_ANY),
        (["string", 42, 3.456, {"key": "value"}, None], ArrayAnySegment, SegmentType.ARRAY_ANY),
        ([["nested", "array"], [1, 2, 3], "string"], ArrayAnySegment, SegmentType.ARRAY_ANY),
        ([{"nested": {"deep": [1, 2, 3]}}, [{"inner": "value"}], "mixed"], ArrayAnySegment, SegmentType.ARRAY_ANY),
    ],
    ids=[
        "none",
        "integer",
        "float",
        "string",
        "object-with-none",
        "empty-list",
        "single-none",
        "all-none",
        "mixed",
        "mixed-with-arrays",
        "mixed-with-nested-structures",
    ],
)
def test_build_segment_infers_type(value: JsonValue, expected_class: type[Segment], expected_type: SegmentType) -> None:
    # Copied before the call, so a value that the factory changes in place no longer matches.
    expected = deepcopy(value)

    segment = build_segment(value)

    assert isinstance(segment, expected_class)
    assert segment.value == expected
    assert segment.value_type == expected_type


@pytest.mark.parametrize(
    ("build_value", "expected_class", "expected_type"),
    [
        (_remote_image, FileSegment, SegmentType.FILE),
        (lambda: [_remote_image(), "string", 42], ArrayAnySegment, SegmentType.ARRAY_ANY),
        (lambda: [_remote_image()], ArrayFileSegment, SegmentType.ARRAY_FILE),
        (lambda: [_remote_image(), _local_document()], ArrayFileSegment, SegmentType.ARRAY_FILE),
        (lambda: [_remote_image(), _local_video(), _local_audio()], ArrayFileSegment, SegmentType.ARRAY_FILE),
    ],
    ids=["file", "mixed-with-file", "single-file", "remote-and-local-files", "files-of-different-types"],
)
def test_build_segment_infers_type_of_files(
    build_value: Callable[[], File | list[File | str | int]],
    expected_class: type[Segment],
    expected_type: SegmentType,
) -> None:
    segment = build_segment(build_value())

    assert isinstance(segment, expected_class)
    # The expected files are built separately, so a change to the input files is detected.
    assert segment.value == build_value()
    assert segment.value_type == expected_type


def test_build_segment_boolean_type() -> None:
    """Booleans are ints in Python, but must not become integer segments."""
    true_segment = build_segment(True)
    false_segment = build_segment(False)
    assert isinstance(true_segment, BooleanSegment)
    assert isinstance(false_segment, BooleanSegment)
    assert true_segment.value is True
    assert false_segment.value is False
    assert true_segment.value_type == SegmentType.BOOLEAN
    assert false_segment.value_type == SegmentType.BOOLEAN

    bool_array_segment = build_segment([True, False, True])
    assert bool_array_segment.value_type == SegmentType.ARRAY_BOOLEAN
    assert bool_array_segment.value == [True, False, True]


def test_build_segment_none_type_properties() -> None:
    """Test NoneSegment properties and methods."""
    segment = variable_factory.build_segment(None)
    assert segment.text == ""
    assert segment.log == ""
    assert segment.markdown == ""
    assert segment.to_object() is None


def test_build_segment_array_file_properties() -> None:
    """Test ArrayFileSegment properties and methods."""
    image, document = _remote_image(), _remote_document()
    segment = variable_factory.build_segment([image, document])

    assert segment.text == ""
    assert segment.log == ""
    assert segment.markdown == f"{image.markdown}\n{document.markdown}"
    assert segment.to_object() == [image, document]


def test_build_segment_array_any_properties() -> None:
    """Test ArrayAnySegment properties and methods."""
    mixed_values = ["string", 42, None]
    segment = variable_factory.build_segment(mixed_values)

    # Test properties
    assert segment.text == str(mixed_values)
    assert segment.log == str(mixed_values)
    assert segment.markdown == "- string\n- 42\n- None"
    assert segment.to_object() == mixed_values


@st.composite
def _generate_file(draw: st.DrawFn) -> File:
    file_type, mime_type, extension = draw(
        st.sampled_from(
            [
                (FileType.IMAGE, "image/png", ".png"),
                (FileType.VIDEO, "video/mp4", ".mp4"),
                (FileType.DOCUMENT, "text/plain", ".txt"),
                (FileType.AUDIO, "audio/mpeg", ".mp3"),
            ]
        )
    )
    filename = "test-file"
    size = draw(st.integers(min_value=0, max_value=1024 * 1024))

    transfer_method = draw(st.sampled_from(list(FileTransferMethod)))
    if transfer_method == FileTransferMethod.REMOTE_URL:
        url = "https://test.example.com/test-file"
        file = File(
            file_id="test_file_id",
            tenant_id="test_tenant_id",
            file_type=file_type,
            transfer_method=transfer_method,
            remote_url=url,
            related_id=None,
            filename=filename,
            extension=extension,
            mime_type=mime_type,
            size=size,
        )
    else:
        relation_id = draw(st.uuids(version=4))

        file = File(
            file_id="test_file_id",
            tenant_id="test_tenant_id",
            file_type=file_type,
            transfer_method=transfer_method,
            related_id=str(relation_id),
            filename=filename,
            extension=extension,
            mime_type=mime_type,
            size=size,
        )
    return file


def _scalar_value() -> st.SearchStrategy[int | float | str | File | None]:
    return st.one_of(
        st.none(),
        st.integers(min_value=-(10**6), max_value=10**6),
        st.floats(allow_nan=True, allow_infinity=False),
        st.text(max_size=50),
        _generate_file(),
    )


@settings(max_examples=30, suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much], deadline=None)
@given(_scalar_value())
def test_build_segment_and_extract_values_for_scalar_types(value: int | float | str | File | None) -> None:
    seg = variable_factory.build_segment(value)
    # nan == nan yields false, so we need to use `math.isnan` to check `seg.value` here.
    if isinstance(value, float) and math.isnan(value):
        assert math.isnan(seg.value)
    else:
        assert seg.value == value


@settings(max_examples=30, suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much], deadline=None)
@given(values=st.lists(_scalar_value(), max_size=20))
def test_build_segment_and_extract_values_for_array_types(values: list[int | float | str | File | None]) -> None:
    expected = list(values)
    seg = variable_factory.build_segment(values)
    assert seg.value == expected


@pytest.mark.parametrize(
    ("segment_type", "value", "expected_class", "expected_type"),
    [
        (SegmentType.STRING, "hello", StringSegment, SegmentType.STRING),
        (SegmentType.NUMBER, 42, IntegerSegment, SegmentType.INTEGER),
        (SegmentType.NUMBER, 3.456, FloatSegment, SegmentType.FLOAT),
        (SegmentType.INTEGER, 42, IntegerSegment, SegmentType.INTEGER),
        (SegmentType.FLOAT, 3.456, FloatSegment, SegmentType.FLOAT),
        (SegmentType.OBJECT, {}, ObjectSegment, SegmentType.OBJECT),
        (SegmentType.OBJECT, {"key": "value", "nested": {"inner": 123}}, ObjectSegment, SegmentType.OBJECT),
        (SegmentType.NONE, None, NoneSegment, SegmentType.NONE),
        (SegmentType.ARRAY_STRING, [], ArrayStringSegment, SegmentType.ARRAY_STRING),
        (SegmentType.ARRAY_NUMBER, [], ArrayNumberSegment, SegmentType.ARRAY_NUMBER),
        (SegmentType.ARRAY_OBJECT, [], ArrayObjectSegment, SegmentType.ARRAY_OBJECT),
        (SegmentType.ARRAY_FILE, [], ArrayFileSegment, SegmentType.ARRAY_FILE),
        (SegmentType.ARRAY_ANY, [], ArrayAnySegment, SegmentType.ARRAY_ANY),
        (SegmentType.ARRAY_STRING, ["hello", "world", "hello"], ArrayStringSegment, SegmentType.ARRAY_STRING),
        (SegmentType.ARRAY_NUMBER, [1, 2, 3.456, 1], ArrayNumberSegment, SegmentType.ARRAY_NUMBER),
        (SegmentType.ARRAY_OBJECT, [{"a": 1}, {"b": 2}, {"a": 1}], ArrayObjectSegment, SegmentType.ARRAY_OBJECT),
    ],
)
def test_build_segment_with_type(
    segment_type: SegmentType, value: JsonValue, expected_class: type[Segment], expected_type: SegmentType
) -> None:
    expected = deepcopy(value)

    result = build_segment_with_type(segment_type, value)

    assert isinstance(result, expected_class)
    assert result.value == expected
    assert result.value_type == expected_type


def test_build_segment_with_file_type() -> None:
    result = build_segment_with_type(SegmentType.FILE, _remote_image())

    assert isinstance(result, FileSegment)
    assert result.value == _remote_image()
    assert result.value.storage_key == "test_storage_key"
    assert result.value_type == SegmentType.FILE


@pytest.mark.parametrize(
    ("segment_type", "value"),
    [
        (SegmentType.STRING, 123),
        (SegmentType.NUMBER, "not_a_number"),
        (SegmentType.OBJECT, "not_an_object"),
        (SegmentType.ARRAY_STRING, "not_an_array"),
        (SegmentType.STRING, None),
        (SegmentType.STRING, []),
        (SegmentType.ARRAY_STRING, {"key": "value"}),
        (SegmentType.NUMBER, None),
    ],
)
def test_build_segment_with_type_rejects_mismatches(segment_type: SegmentType, value: JsonValue) -> None:
    with pytest.raises(TypeMismatchError):
        build_segment_with_type(segment_type, value)


class _CustomType:
    pass


def _unsupported_function() -> str:
    return "test"


def _unsupported_generator() -> Iterator[int]:
    yield 1
    yield 2


_CUSTOM_VALUE = _CustomType()


@pytest.mark.parametrize(
    ("value", "rejected"),
    [
        *(
            pytest.param(value, value, id=case_id)
            for case_id, value in (
                ("custom-class", _CUSTOM_VALUE),
                ("generic-object", object()),
                ("type", type),
                ("function", _unsupported_function),
                ("module", math),
                ("generator", _unsupported_generator()),
                ("set", {1, 2, 3}),
                ("frozenset", frozenset((1, 2, 3))),
                ("range", range(10)),
                ("slice", slice(1, 10, 2)),
                ("bytes", b"hello world"),
                ("memoryview", memoryview(b"hello")),
                ("complex", 3 + 4j),
            )
        ),
        pytest.param([_CUSTOM_VALUE], _CUSTOM_VALUE, id="array"),
        pytest.param(["valid_string", 42, _CUSTOM_VALUE], _CUSTOM_VALUE, id="mixed-array"),
        pytest.param([{"valid": "data"}, _CUSTOM_VALUE], _CUSTOM_VALUE, id="array-with-object"),
    ],
)
def test_build_segment_rejects_unsupported_values(value: object, rejected: object) -> None:
    with pytest.raises(ValueError, match="not supported value") as exc_info:
        build_segment(value)

    assert str(exc_info.value) == f"not supported value {rejected}"
