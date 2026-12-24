"""Graphon's assigner, whose references are the values its run reads."""

from collections.abc import Mapping, Sequence
from typing import Any, override

from graphon.nodes.variable_assigner.v2.entities import VariableAssignerNodeData, VariableOperationItem
from graphon.nodes.variable_assigner.v2.enums import InputType
from graphon.nodes.variable_assigner.v2.node import VariableAssignerNode


class DifyVariableAssignerNode(VariableAssignerNode):
    @classmethod
    @override
    def version(cls) -> str:
        return "2"

    @classmethod
    @override
    def _extract_variable_selector_to_variable_mapping(
        cls, *, graph_config: Mapping[str, Any], node_id: str, node_data: VariableAssignerNodeData
    ) -> Mapping[str, Sequence[str]]:
        """Postcondition: the targets, and the sources the run reads.

        Graphon asks every variable input for a selector, also for `clear`, which the canvas saves without one.
        """
        items = [cls._with_read_source(item) for item in node_data.items]
        return super()._extract_variable_selector_to_variable_mapping(
            graph_config=graph_config, node_id=node_id, node_data=node_data.model_copy(update={"items": items})
        )

    @classmethod
    def _with_read_source(cls, item: VariableOperationItem) -> VariableOperationItem:
        if cls._should_read_input_from_variable(item):
            return item
        return item.model_copy(update={"input_type": InputType.CONSTANT})
