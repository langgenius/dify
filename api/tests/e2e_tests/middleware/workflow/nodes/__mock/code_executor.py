from collections.abc import Mapping
from typing import override

from core.workflow.node_factory import DefaultWorkflowCodeExecutor
from graphon.nodes.code.entities import CodeLanguage

ADDITION_CODE = "def main(args1: int, args2: int):\n    return {'result': args1 + args2}"


class AdditionExecutor(DefaultWorkflowCodeExecutor):
    @override
    def execute(self, *, language: CodeLanguage, code: str, inputs: Mapping[str, object]) -> Mapping[str, int]:
        """Evaluate only the test's Python addition with the two integers resolved by the node."""
        assert language is CodeLanguage.PYTHON3
        assert code == ADDITION_CODE
        left, right = inputs["args1"], inputs["args2"]
        assert type(left) is int
        assert type(right) is int
        return {"result": left + right}
