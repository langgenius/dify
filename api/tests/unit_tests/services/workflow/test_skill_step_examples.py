"""The steps the difyctl skill tells agents to copy pass the server's own check."""

import re
from pathlib import Path

import yaml

from core.workflow.node_factory import resolve_workflow_node_class
from models.model import AppMode
from services.workflow.graph_check import IssueCode, check_graph
from services.workflow.node_defaults import complete_new_node_data, node_data_type

_PAGE = Path(__file__).resolve().parents[5] / "skills/difyctl/references/build-workflow/steps/examples.md"
_STEPS = [
    step
    for block in re.findall(r"```yaml\n(.*?)```", _PAGE.read_text(encoding="utf-8"), re.DOTALL)
    for step in yaml.safe_load(block)
]


def test_every_example_is_a_complete_new_step() -> None:
    nodes = [{**step, "data": complete_new_node_data(step["data"])} for step in _STEPS]

    issues = check_graph({"nodes": nodes, "edges": []}, mode=AppMode.WORKFLOW)

    assert nodes
    # The examples read steps the page does not show, such as `start`.
    assert [issue for issue in issues if issue.code != IssueCode.REFERENCE_MISSING] == []


def test_every_example_writes_only_settings_its_step_type_knows() -> None:
    for step in _STEPS:
        data = step["data"]
        node_class = resolve_workflow_node_class(node_type=data["type"], node_version="1", node_data=data)
        assert set(data) <= set(node_data_type(data["type"], node_class).model_fields), step["id"]
