from __future__ import annotations

from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import ToolParameter


def test_tool_parameter_init_frontend_parameter_preserves_multiple_tree_selection() -> None:
    parameter = ToolParameter(
        name="param",
        label=I18nObject(en_US="param", zh_Hans="param"),
        type=ToolParameter.ToolParameterType("dynamic-tree-select"),
        form=ToolParameter.ToolParameterForm.FORM,
        multiple=True,
    )

    result = parameter.init_frontend_parameter(["123"])

    assert result == ["123"]
