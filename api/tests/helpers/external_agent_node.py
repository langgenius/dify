from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, override

from adapters.external_agents.workflow_node import (
    ExternalAgentNodeData,
    ExternalAgentOperation,
)
from core.agent.workflow_references import extract_workflow_variable_selectors
from graphon.enums import (
    BuiltinNodeTypes,
    ErrorStrategy,
)
from graphon.nodes.base.node import Node
from services.external_agents.output_mapping import normalize_node_defaults
from services.external_agents.workflow_runtime import (
    ExternalNodeJob,
)


class ExternalAgentNode(Node[ExternalAgentNodeData], ExternalAgentOperation):
    node_type = BuiltinNodeTypes.AGENT
    __init__ = ExternalAgentOperation.__init__
    _initialize = Node.__init__
    _run = ExternalAgentOperation.invoke

    @classmethod
    @override
    def version(cls) -> str:
        return "2"

    @property
    @override
    def retry(self) -> bool:
        return False

    @override
    def _get_error_strategy(self):
        strategy = super()._get_error_strategy()
        return None if self._default_forbidden and strategy == ErrorStrategy.DEFAULT_VALUE else strategy

    @override
    def _get_default_value_dict(self) -> dict[str, Any]:
        job = ExternalNodeJob.parse_graph(self.node_data.model_dump(exclude_unset=True))
        return normalize_node_defaults(self.node_data.default_value_dict, job.output_fields())

    @override
    def populate_start_event(self, event) -> None:
        event.extras["agent_node"] = {"version": "2", "agent_node_kind": "external_a2a"}

    @classmethod
    @override
    def _extract_variable_selector_to_variable_mapping(
        cls, *, graph_config: Mapping[str, Any], node_id: str, node_data: ExternalAgentNodeData
    ) -> Mapping[str, Sequence[str]]:
        """Expose Task references using Graphon's single-step editor key contract.

        Preconditions: node_data contains the validated external Task template.
        Postconditions: keys are ``node_id.#selector#`` and selector paths stay
        unchanged, preserving editor input lookup and variable-loading policies.
        Extraction performs no I/O and does not mutate variable state.
        """
        task = node_data.get("agent_task", "")
        return {f"{node_id}.#{'.'.join(selector)}#": selector for selector in extract_workflow_variable_selectors(task)}
