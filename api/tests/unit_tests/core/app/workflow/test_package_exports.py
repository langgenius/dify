"""Execution factories belong to Runner."""

import pytest

from core.app import workflow


@pytest.mark.parametrize("name", ["DifyNodeFactory", "WorkflowEntry", "invalid_export"])
def test_workflow_package_has_no_execution_exports(name: str) -> None:
    with pytest.raises(AttributeError, match=name):
        getattr(workflow, name)
