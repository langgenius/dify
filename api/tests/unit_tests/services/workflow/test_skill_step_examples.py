"""The steps the difyctl skill tells agents to copy pass the server's own check."""

import re
from collections.abc import Mapping
from operator import itemgetter
from pathlib import Path

import pytest
import yaml

from core.workflow.node_factory import resolve_workflow_node_class
from models.model import AppMode
from services.workflow.graph_check import check_graph
from services.workflow.node_defaults import complete_new_node_data, node_data_type

_PAGE = Path(__file__).resolve().parents[5] / "skills/difyctl/references/build-workflow/steps/examples.md"
_STEPS = [
    step
    for block in re.findall(r"```yaml\n(.*?)```", _PAGE.read_text(encoding="utf-8"), re.DOTALL)
    for step in yaml.safe_load(block)
]
# What the examples read from steps the page does not show.
_OTHER_STEPS = yaml.safe_load("""
- id: start
  data:
    type: start
    title: Start
    variables:
      - { variable: contract, label: Contract, type: file, allowed_file_types: [document] }
      - { variable: ticket, label: Ticket, type: paragraph }
- id: each
  data:
    type: code
    title: Each
    variables: []
    code: 'def main(): return {"output": []}'
    outputs: { output: { type: 'array[string]' } }
""")

_BRANCHES = [
    {"source": "send_order", "sourceHandle": "source", "target": "parse"},
    {"source": "send_order", "sourceHandle": "fail-branch", "target": "urgent"},
]


def _assert_kept(written: object, parsed: object) -> None:
    """A setting the step type does not know is dropped silently, at any depth."""
    if isinstance(written, Mapping):
        assert isinstance(parsed, Mapping)
        assert set(written) <= set(parsed)
        for key, value in written.items():
            _assert_kept(value, parsed[key])
    elif isinstance(written, list):
        assert isinstance(parsed, list)
        for value, kept in zip(written, parsed, strict=True):
            _assert_kept(value, kept)
    else:
        assert parsed == written


def test_every_example_is_a_complete_new_step() -> None:
    nodes = [{**step, "data": complete_new_node_data(step["data"])} for step in [*_OTHER_STEPS, *_STEPS]]

    assert _STEPS
    assert check_graph({"nodes": nodes, "edges": _BRANCHES}, mode=AppMode.WORKFLOW) == []


@pytest.mark.parametrize("step", _STEPS, ids=itemgetter("id"))
def test_every_example_writes_only_settings_its_step_type_knows(step: Mapping[str, Mapping[str, object]]) -> None:
    data = step["data"]
    node_type = str(data["type"])
    model = node_data_type(
        node_type, resolve_workflow_node_class(node_type=node_type, node_version="1", node_data=data)
    )

    assert set(data) <= set(model.model_fields)
    _assert_kept(data, model.model_validate(complete_new_node_data(data)).model_dump(mode="json"))
