import pytest
from pydantic import ValidationError

from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import (
    ToolEntity,
    ToolIdentity,
    ToolInvokeMessage,
    ToolParameter,
)


def _make_identity() -> ToolIdentity:
    return ToolIdentity(
        author="author",
        name="tool",
        label=I18nObject(en_US="Label"),
        provider="builtin",
    )


def _make_select_parameter(**updates: object) -> ToolParameter:
    data = ToolParameter.get_simple_instance(
        name="choice",
        llm_description="Choice",
        typ=ToolParameter.ToolParameterType.SELECT,
        required=False,
        options=["a", "b"],
    ).model_dump()
    data.update(updates)
    return ToolParameter.model_validate(data)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"type": ToolParameter.ToolParameterType.STRING, "multiple": True}, "multiple is only valid"),
        ({"multiple": True, "default": "a"}, "default must be a list"),
        ({"default": ["a"]}, "default must be a list"),
    ],
)
def test_tool_parameter_rejects_invalid_multiple_declarations(updates: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _make_select_parameter(**updates)


@pytest.mark.parametrize(
    "parameter_type",
    [ToolParameter.ToolParameterType.SELECT, ToolParameter.ToolParameterType.DYNAMIC_SELECT],
)
def test_tool_parameter_accepts_multiple_select_declarations(parameter_type: ToolParameter.ToolParameterType) -> None:
    parameter = _make_select_parameter(type=parameter_type, multiple=True, default=["a"])

    assert parameter.multiple is True


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (["a", 1], "only strings"),
        (["missing"], "not in options"),
        ([], "not found in tool config"),
    ],
)
def test_multiple_select_normalization_rejects_invalid_values(value: object, message: str) -> None:
    parameter = _make_select_parameter(multiple=True, required=True)

    with pytest.raises(ValueError, match=message):
        parameter.init_frontend_parameter(value)


def test_multiple_select_normalization_splits_legacy_comma_separated_string() -> None:
    # Historical workflows and older frontends stored a multiple-select value
    # as a comma-separated string; it must normalize to a list, not raise.
    parameter = _make_select_parameter(multiple=True, required=False)

    assert parameter.init_frontend_parameter("a,b") == ["a", "b"]
    assert parameter.init_frontend_parameter(" a , b ") == ["a", "b"]
    assert parameter.init_frontend_parameter("") == []


class _EmptyTemplatePool:
    def get(self, _selector: object) -> None:
        return None


def _render_constant_like_tool_node(value: object) -> str:
    """Mirror graphon ToolNode._generate_parameters for CONSTANT/MIXED inputs.

    The node renders ``str(tool_input.value)`` as a template, so a list
    constant reaches tool validation as its Python repr.
    """
    from graphon.variables.template_resolution import convert_template

    return convert_template(_EmptyTemplatePool(), str(value)).text


@pytest.mark.parametrize(
    ("constant", "expected"),
    [
        (["id1", "id2"], ["id1", "id2"]),
        (["a,b", "c"], ["a,b", "c"]),
        (["it's"], ["it's"]),
        (["only"], ["only"]),
        ([], []),
    ],
)
def test_multiple_dynamic_select_accepts_list_constant_rendered_by_tool_node(
    constant: list[str], expected: list[str]
) -> None:
    # Regression for #45672: a constant list chosen in a tool node must reach
    # the tool unchanged instead of being split into bracketed, quoted items.
    parameter = _make_select_parameter(
        type=ToolParameter.ToolParameterType.DYNAMIC_SELECT, multiple=True, required=False
    )

    assert parameter.init_frontend_parameter(_render_constant_like_tool_node(constant)) == expected


def test_multiple_select_accepts_list_constant_rendered_by_tool_node() -> None:
    # Same for a static select, where the corrupted items failed the options check.
    parameter = _make_select_parameter(multiple=True, required=True)

    assert parameter.init_frontend_parameter(_render_constant_like_tool_node(["a", "b"])) == ["a", "b"]


def test_multiple_select_repr_parsing_keeps_option_checks() -> None:
    parameter = _make_select_parameter(multiple=True, required=False)

    with pytest.raises(ValueError, match="not in options"):
        parameter.init_frontend_parameter("['a', 'missing']")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("[1, 2", ["[1", "2"]),
        ("[1, 2]", ["[1", "2]"]),
        ("['a', 2]", ["['a'", "2]"]),
        ("[invalid", ["[invalid"]),
    ],
)
def test_multiple_select_bracketed_non_repr_strings_keep_comma_split(value: str, expected: list[str]) -> None:
    # A bracketed string that is not the repr of a list of strings keeps the
    # previous comma-separated behavior.
    parameter = _make_select_parameter(
        type=ToolParameter.ToolParameterType.DYNAMIC_SELECT, multiple=True, required=False
    )

    assert parameter.init_frontend_parameter(value) == expected


def test_multiple_select_normalization_keeps_required_and_option_checks_for_strings() -> None:
    # The string-to-list normalization must not weaken the existing checks:
    # a required parameter stays required, and SELECT options still apply.
    parameter = _make_select_parameter(multiple=True, required=True)

    for empty in ("", " , , "):
        with pytest.raises(ValueError, match="not found in tool config"):
            parameter.init_frontend_parameter(empty)
    with pytest.raises(ValueError, match="not in options"):
        parameter.init_frontend_parameter("a,invalid")


def test_multiple_select_normalization_preserves_explicit_empty_list() -> None:
    parameter = _make_select_parameter(multiple=True, default=["a"])

    assert parameter.init_frontend_parameter(None) == ["a"]
    assert parameter.init_frontend_parameter([]) == []
    assert parameter.init_frontend_parameter(["a", "b"]) == ["a", "b"]


def test_log_message_metadata_none_defaults_to_empty_dict() -> None:
    log_message = ToolInvokeMessage.LogMessage(
        id="log-1",
        label="Log entry",
        status=ToolInvokeMessage.LogMessage.LogStatus.START,
        data={},
        metadata=None,
    )

    assert log_message.metadata == {}


def test_tool_entity_output_schema_none_defaults_to_empty_dict() -> None:
    entity = ToolEntity(identity=_make_identity(), output_schema=None)

    assert entity.output_schema == {}


def test_tool_entity_parameters_keep_show_on_from_yaml_dict() -> None:
    """Builtin/plugin YAML may declare ``show_on``; it must survive ToolEntity validation for API responses."""
    raw = {
        "identity": {
            "author": "author",
            "name": "t",
            "label": {"en_US": "T", "zh_Hans": "T"},
            "provider": "builtin",
        },
        "parameters": [
            {
                "name": "mode",
                "label": {"en_US": "Mode", "zh_Hans": "Mode"},
                "type": "string",
                "required": True,
                "form": "form",
                "human_description": {"en_US": "", "zh_Hans": ""},
                "show_on": [{"variable": "other", "value": "x"}],
                "options": [
                    {
                        "value": "a",
                        "label": {"en_US": "A", "zh_Hans": "A"},
                        "show_on": [{"variable": "mode", "value": "b"}],
                    },
                ],
            },
        ],
    }
    entity = ToolEntity.model_validate(raw)
    param = entity.parameters[0]
    assert len(param.show_on) == 1
    assert param.show_on[0].variable == "other"
    assert param.show_on[0].value == "x"
    assert param.options is not None
    assert len(param.options[0].show_on) == 1
    assert param.options[0].show_on[0].variable == "mode"
    dumped = param.model_dump(mode="json")
    assert dumped["show_on"] == [{"variable": "other", "value": "x"}]
    assert dumped["options"][0]["show_on"] == [{"variable": "mode", "value": "b"}]


def test_get_parameter_type() -> None:
    assert ToolParameter.ToolParameterType.STRING.as_normal_type() == "string"
    assert ToolParameter.ToolParameterType.SELECT.as_normal_type() == "string"
    assert ToolParameter.ToolParameterType.SECRET_INPUT.as_normal_type() == "string"
    assert ToolParameter.ToolParameterType.BOOLEAN.as_normal_type() == "boolean"
    assert ToolParameter.ToolParameterType.NUMBER.as_normal_type() == "number"
    assert ToolParameter.ToolParameterType.FILE.as_normal_type() == "file"
    assert ToolParameter.ToolParameterType.FILES.as_normal_type() == "files"


def test_cast_parameter_by_type() -> None:
    # string
    assert ToolParameter.ToolParameterType.STRING.cast_value("test") == "test"
    assert ToolParameter.ToolParameterType.STRING.cast_value(1) == "1"
    assert ToolParameter.ToolParameterType.STRING.cast_value(1.0) == "1.0"
    assert ToolParameter.ToolParameterType.STRING.cast_value(None) == ""

    # secret input
    assert ToolParameter.ToolParameterType.SECRET_INPUT.cast_value("test") == "test"
    assert ToolParameter.ToolParameterType.SECRET_INPUT.cast_value(1) == "1"
    assert ToolParameter.ToolParameterType.SECRET_INPUT.cast_value(1.0) == "1.0"
    assert ToolParameter.ToolParameterType.SECRET_INPUT.cast_value(None) == ""

    # select
    assert ToolParameter.ToolParameterType.SELECT.cast_value("test") == "test"
    assert ToolParameter.ToolParameterType.SELECT.cast_value(1) == "1"
    assert ToolParameter.ToolParameterType.SELECT.cast_value(1.0) == "1.0"
    assert ToolParameter.ToolParameterType.SELECT.cast_value(None) == ""

    # boolean
    true_values = [True, "True", "true", "1", "YES", "Yes", "yes", "y", "something"]
    for value in true_values:
        assert ToolParameter.ToolParameterType.BOOLEAN.cast_value(value) is True

    false_values = [False, "False", "false", "0", "NO", "No", "no", "n", None, ""]
    for value in false_values:
        assert ToolParameter.ToolParameterType.BOOLEAN.cast_value(value) is False

    # number
    assert ToolParameter.ToolParameterType.NUMBER.cast_value("1") == 1
    assert ToolParameter.ToolParameterType.NUMBER.cast_value("1.0") == 1.0
    assert ToolParameter.ToolParameterType.NUMBER.cast_value("-1.0") == -1.0
    assert ToolParameter.ToolParameterType.NUMBER.cast_value(1) == 1
    assert ToolParameter.ToolParameterType.NUMBER.cast_value(1.0) == 1.0
    assert ToolParameter.ToolParameterType.NUMBER.cast_value(-1.0) == -1.0
    assert ToolParameter.ToolParameterType.NUMBER.cast_value(None) is None
