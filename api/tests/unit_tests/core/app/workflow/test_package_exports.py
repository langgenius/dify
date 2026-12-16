"""The workflow package retains its existing factory through a lazy export."""

import pytest

from core.app import workflow
from core.workflow.node_factory import DifyNodeFactory


def test_workflow_factory_export_resolves_original_class() -> None:
    assert workflow.__getattr__("DifyNodeFactory") is DifyNodeFactory
    assert workflow.DifyNodeFactory is DifyNodeFactory


def test_unknown_workflow_export_raises_attribute_error() -> None:
    with pytest.raises(AttributeError, match="invalid_export"):
        workflow.__getattr__("invalid_export")
