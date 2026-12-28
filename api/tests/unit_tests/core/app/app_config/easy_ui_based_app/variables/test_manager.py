import re

import pytest
from pytest_mock import MockerFixture

from core.app.app_config.easy_ui_based_app.variables.manager import (
    BasicVariablesConfigManager,
)
from core.app.app_config.entities import ExternalDataVariableEntity
from graphon.variables.input_entities import VariableEntity, VariableEntityType
from models.model import AppModelConfig, AppModelConfigDict, UserInputFormItem


def _default_config() -> AppModelConfigDict:
    """Return an app model config with no variables configured, as the model layer builds it."""
    return AppModelConfig(app_id="app-1", model="{}").to_dict(annotation_reply={"enabled": False})


class TestBasicVariablesConfigManagerConvert:
    def test_convert_config_without_variable_sections(self) -> None:
        config = _default_config()

        variables, external = BasicVariablesConfigManager.convert(config)

        assert variables == []
        assert external == []

    def test_convert_external_data_tools_enabled_and_disabled(self) -> None:
        config = _default_config()
        config["external_data_tools"] = [
            {"enabled": False, "variable": "skipped", "type": "none", "config": {}},
            {
                "enabled": True,
                "variable": "ext_var",
                "type": "tool_type",
                "config": {"k": "v"},
            },
        ]

        variables, external = BasicVariablesConfigManager.convert(config)

        assert variables == []
        assert external == [ExternalDataVariableEntity(variable="ext_var", type="tool_type", config={"k": "v"})]

    def test_convert_user_input_form_variable_types(self) -> None:
        config = _default_config()
        config["user_input_form"] = [
            {
                VariableEntityType.TEXT_INPUT: {
                    "variable": "name",
                    "label": "Name",
                    "description": "desc",
                    "required": True,
                    "max_length": 50,
                }
            },
            {
                VariableEntityType.SELECT: {
                    "variable": "choice",
                    "label": "Choice",
                    "options": ["b", "a"],
                }
            },
            {
                VariableEntityType.EXTERNAL_DATA_TOOL: {
                    "variable": "ext",
                    "label": "Ext",
                    "type": "tool",
                    "config": {"x": 1},
                }
            },
            {VariableEntityType.PARAGRAPH: {"variable": "story", "label": "Story"}},
            {VariableEntityType.NUMBER: {"variable": "age", "label": "Age", "required": False}},
            {VariableEntityType.CHECKBOX: {"variable": "agree", "label": "Agree", "required": True}},
        ]

        variables, external = BasicVariablesConfigManager.convert(config)

        assert variables == [
            VariableEntity(
                type=VariableEntityType.TEXT_INPUT,
                variable="name",
                label="Name",
                description="desc",
                required=True,
                max_length=50,
            ),
            VariableEntity(type=VariableEntityType.SELECT, variable="choice", label="Choice", options=["b", "a"]),
            VariableEntity(type=VariableEntityType.PARAGRAPH, variable="story", label="Story"),
            VariableEntity(type=VariableEntityType.NUMBER, variable="age", label="Age"),
            VariableEntity(type=VariableEntityType.CHECKBOX, variable="agree", label="Agree", required=True),
        ]
        assert external == [ExternalDataVariableEntity(variable="ext", type="tool", config={"x": 1})]

    @pytest.mark.parametrize(
        "form_item",
        [{}, {VariableEntityType.EXTERNAL_DATA_TOOL: {"variable": "ext", "label": "Ext", "type": "tool"}}],
        ids=["empty", "external-data-tool-without-config"],
    )
    def test_convert_skips_incomplete_form_items(self, form_item: UserInputFormItem) -> None:
        config = _default_config()
        config["user_input_form"] = [form_item]

        variables, external = BasicVariablesConfigManager.convert(config)

        assert variables == []
        assert external == []


class TestValidateVariablesAndSetDefaults:
    def test_validate_sets_empty_user_input_form_if_missing(self) -> None:
        config: dict[str, object] = {}

        updated, keys = BasicVariablesConfigManager.validate_variables_and_set_defaults(config)

        assert updated == {"user_input_form": []}
        assert keys == ["user_input_form"]

    def test_validate_user_input_form_not_list_raises(self) -> None:
        config: dict[str, object] = {"user_input_form": "invalid"}

        with pytest.raises(ValueError, match="^user_input_form must be a list of objects$"):
            BasicVariablesConfigManager.validate_variables_and_set_defaults(config)

    def test_validate_invalid_key_raises(self) -> None:
        config: dict[str, object] = {"user_input_form": [{"invalid": dict[str, object]()}]}
        prefix = "Keys in user_input_form list can only be "

        with pytest.raises(ValueError, match=f"^{prefix}") as exc_info:
            BasicVariablesConfigManager.validate_variables_and_set_defaults(config)

        # The allowed keys come from a set, so their order is not fixed.
        allowed_keys = str(exc_info.value).removeprefix(prefix).split(", ")
        assert sorted(allowed_keys) == [
            "checkbox",
            "external_data_tool",
            "number",
            "paragraph",
            "select",
            "text-input",
        ]

    @pytest.mark.parametrize(
        ("form_item", "error"),
        [
            ({}, "Each item in user_input_form must be a non-empty object"),
            ({"text-input": {"variable": "name"}}, "label is required in user_input_form"),
            (
                {"text-input": {"variable": "name", "label": 123}},
                "label in user_input_form must be of string type",
            ),
            ({"text-input": {"label": "Name"}}, "variable is required in user_input_form"),
            (
                {"text-input": {"label": "Name", "variable": 123}},
                "variable in user_input_form must be of string type",
            ),
            (
                {"text-input": {"label": "Name", "variable": None}},
                "variable in user_input_form must be of string type",
            ),
            (
                {"text-input": {"label": "Name", "variable": "valid_name", "required": "yes"}},
                "required in user_input_form must be of boolean type",
            ),
            (
                {"select": {"label": "Choice", "variable": "choice", "options": "not_list"}},
                "options in user_input_form must be a list of strings",
            ),
            (
                {"select": {"label": "Choice", "variable": "choice", "options": ["a", "b"], "default": "c"}},
                "default value in user_input_form must be in the options list",
            ),
        ],
        ids=[
            "empty-item",
            "label-missing",
            "label-type",
            "variable-missing",
            "variable-type",
            "variable-none",
            "required-type",
            "options-type",
            "default-not-an-option",
        ],
    )
    def test_validate_invalid_form_item_raises(self, form_item: dict[str, dict[str, object]], error: str) -> None:
        with pytest.raises(ValueError, match=f"^{re.escape(error)}$"):
            BasicVariablesConfigManager.validate_variables_and_set_defaults({"user_input_form": [form_item]})

    @pytest.mark.parametrize(
        "variable_name",
        [
            "1invalid",
            "invalid space",
            "",
            "a" * 101,
            # re.match with a "$" anchor still matches just before a trailing
            # newline, so "name\n" used to pass validation even though "\n" is
            # not in the allowed character set. fullmatch rejects it.
            "name\n",
        ],
        ids=["leading-digit", "space", "empty", "too-long", "trailing-newline"],
    )
    def test_validate_variable_invalid_pattern_raises(self, variable_name: str) -> None:
        config: dict[str, object] = {
            "user_input_form": [{"text-input": {"label": "Name", "variable": variable_name}}],
        }

        with pytest.raises(
            ValueError,
            match="^variable in user_input_form must be a string, and cannot start with a number$",
        ):
            BasicVariablesConfigManager.validate_variables_and_set_defaults(config)

    @pytest.mark.parametrize("variable_name", ["name", "valid_name", "_1", "姓名", "🚀", "a" * 100])
    def test_validate_accepts_valid_name_and_defaults_required(self, variable_name: str) -> None:
        config: dict[str, object] = {
            "user_input_form": [{"text-input": {"label": "Name", "variable": variable_name}}],
        }

        updated, keys = BasicVariablesConfigManager.validate_variables_and_set_defaults(config)

        assert updated == {
            "user_input_form": [{"text-input": {"label": "Name", "variable": variable_name, "required": False}}]
        }
        assert keys == ["user_input_form"]

    def test_validate_select_items(self) -> None:
        config: dict[str, object] = {
            "user_input_form": [
                {"select": {"label": "Size", "variable": "size", "options": ["b", "a"], "default": "a"}},
                {"select": {"label": "Color", "variable": "color", "required": True}},
            ]
        }

        updated, _ = BasicVariablesConfigManager.validate_variables_and_set_defaults(config)

        assert updated == {
            "user_input_form": [
                {
                    "select": {
                        "label": "Size",
                        "variable": "size",
                        "options": ["b", "a"],
                        "default": "a",
                        "required": False,
                    }
                },
                {"select": {"label": "Color", "variable": "color", "required": True, "options": []}},
            ]
        }


class TestValidateExternalDataToolsAndSetDefaults:
    def test_validate_sets_empty_external_data_tools_if_missing(self) -> None:
        config: dict[str, object] = {}

        updated, keys = BasicVariablesConfigManager.validate_external_data_tools_and_set_defaults("tenant", config)

        assert updated == {"external_data_tools": []}
        assert keys == ["external_data_tools"]

    def test_validate_external_data_tools_not_list_raises(self) -> None:
        config: dict[str, object] = {"external_data_tools": "invalid"}

        with pytest.raises(ValueError, match="^external_data_tools must be of list type$"):
            BasicVariablesConfigManager.validate_external_data_tools_and_set_defaults("tenant", config)

    def test_validate_disabled_tool_skipped(self, mocker: MockerFixture) -> None:
        config: dict[str, object] = {"external_data_tools": [{"enabled": False}]}

        spy = mocker.patch(
            "core.app.app_config.easy_ui_based_app.variables.manager.ExternalDataToolFactory.validate_config"
        )

        updated, _ = BasicVariablesConfigManager.validate_external_data_tools_and_set_defaults("tenant", config)

        spy.assert_not_called()
        assert updated["external_data_tools"][0]["enabled"] is False

    def test_validate_enabled_tool_missing_type_raises(self) -> None:
        config: dict[str, object] = {"external_data_tools": [{"enabled": True, "config": dict[str, object]()}]}

        with pytest.raises(ValueError, match="^external_data_tools\\[\\]\\.type is required$"):
            BasicVariablesConfigManager.validate_external_data_tools_and_set_defaults("tenant", config)

    def test_validate_enabled_tool_calls_factory(self, mocker: MockerFixture) -> None:
        config: dict[str, object] = {"external_data_tools": [{"enabled": True, "type": "tool", "config": {"a": 1}}]}

        spy = mocker.patch(
            "core.app.app_config.easy_ui_based_app.variables.manager.ExternalDataToolFactory.validate_config"
        )

        BasicVariablesConfigManager.validate_external_data_tools_and_set_defaults("tenant_id", config)

        spy.assert_called_once_with(name="tool", tenant_id="tenant_id", config={"a": 1})

    def test_validate_enabled_tool_returns_app_config(self, mocker: MockerFixture) -> None:
        config: dict[str, object] = {
            "pre_prompt": "hello",
            "external_data_tools": [{"enabled": True, "type": "tool", "config": {"a": 1}}],
        }

        mocker.patch("core.app.app_config.easy_ui_based_app.variables.manager.ExternalDataToolFactory.validate_config")

        updated, keys = BasicVariablesConfigManager.validate_external_data_tools_and_set_defaults("tenant_id", config)

        assert updated is config
        assert updated["pre_prompt"] == "hello"
        assert updated["external_data_tools"] == [{"enabled": True, "type": "tool", "config": {"a": 1}}]
        assert keys == ["external_data_tools"]


class TestValidateAndSetDefaults:
    def test_validates_variables_and_external_data_tools(self) -> None:
        config: dict[str, object] = {
            "user_input_form": [{"text-input": {"label": "Name", "variable": "name"}}],
            "external_data_tools": [{"type": "api"}],
            "pre_prompt": "Hi {{name}}",
        }

        updated, keys = BasicVariablesConfigManager.validate_and_set_defaults("tenant", config)

        assert updated == {
            "user_input_form": [{"text-input": {"label": "Name", "variable": "name", "required": False}}],
            "external_data_tools": [{"type": "api", "enabled": False}],
            "pre_prompt": "Hi {{name}}",
        }
        assert keys == ["user_input_form", "external_data_tools"]

    def test_sets_defaults_for_empty_config(self) -> None:
        config: dict[str, object] = {}

        updated, keys = BasicVariablesConfigManager.validate_and_set_defaults("tenant", config)

        assert updated == {"user_input_form": [], "external_data_tools": []}
        assert keys == ["user_input_form", "external_data_tools"]
