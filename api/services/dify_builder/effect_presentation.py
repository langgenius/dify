"""Display explicitly simulated nodes in saved test results."""

from collections.abc import Sequence

from core.dify_builder.models import NodeOutput
from runtime_contracts.builder.copy_ids import BuilderCopyId
from runtime_contracts.builder.presentation import BuilderText, copy_text


def mocked_note(simulated_node_ids: Sequence[str], per_node: Sequence[NodeOutput]) -> BuilderText | None:
    if not simulated_node_ids:
        return None
    titles = {node.node_id: node.title for node in per_node if node.title}
    names = ", ".join(titles.get(node_id, node_id) for node_id in simulated_node_ids)
    return copy_text(BuilderCopyId.TEST_MOCKED_NOTE, nodes=names)
