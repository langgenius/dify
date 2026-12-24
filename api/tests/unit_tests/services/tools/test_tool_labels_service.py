from core.tools.entities.tool_entities import ToolLabel
from core.tools.entities.values import default_tool_labels
from services.tools.tool_labels_service import ToolLabelsService


def test_list_tool_labels_returns_default_labels() -> None:
    result = ToolLabelsService.list_tool_labels()

    assert result is default_tool_labels
    assert result
    assert all(isinstance(label, ToolLabel) for label in result)
