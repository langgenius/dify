"""Inputs for an authorized Runtime Host capability invocation."""

from graphon.entities.base_node_data import BaseNodeData
from graphon.runtime import InitParams, RuntimeState


class HostOperation:
    def _initialize(self, *, node_id: str, data: BaseNodeData, init_params: InitParams, runtime_state: RuntimeState):
        self.id = self._node_id = node_id
        self.node_data = self._node_data = data
        self.title = data.title
        self.init_params = init_params
        self.runtime_state = runtime_state
        self.execution_id = ""

    def require_run_context_value(self, key: str):
        return self.init_params.run_context[key]

    @property
    def error_strategy(self):
        return self.node_data.error_strategy
