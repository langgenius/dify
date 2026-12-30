from __future__ import annotations

from collections.abc import Mapping, Sequence

from dify_runner_core.registry import AuthoringSchema

from core.workflow.nodes.human_input_v2.entities import (
    HUMAN_INPUT_V2_VERSION,
    DebugModeConfig,
    DynamicEmail,
    HumanInputNodeData,
    MessageTemplateConfig,
)
from graphon.enums import BuiltinNodeTypes
from graphon.nodes.base.variable_template_parser import VariableTemplateParser


class HumanInputSchema(AuthoringSchema):
    data_model = HumanInputNodeData
    node_type = BuiltinNodeTypes.HUMAN_INPUT

    @classmethod
    def version(cls) -> str:
        return HUMAN_INPUT_V2_VERSION

    @classmethod
    def get_default_config(cls, filters: Mapping[str, object] | None = None) -> Mapping[str, object]:
        """Return a v2 draft with the standard message template and no recipient choice."""
        node_data = HumanInputNodeData(
            recipients_spec=[],
            message_template=MessageTemplateConfig.default_template(),
            debug_mode=DebugModeConfig(channels=()),
        )
        return {"type": cls.node_type, "config": node_data.model_dump(mode="json")}

    @classmethod
    def _extract_variable_selector_to_variable_mapping(
        cls,
        *,
        graph_config: Mapping[str, object],
        node_id: str,
        node_data: HumanInputNodeData,
    ) -> Mapping[str, Sequence[str]]:
        """Expose all authoring dependencies to single-node debug execution.

        Include Form Content, input defaults/select options, Dynamic Email,
        and Message template subject/body selectors. Output slots and Request
        URL are not upstream variables. Preserve complete selectors, including
        nested paths. Recipient resolution and rendering still belong to the
        runtime; extracting dependencies must not invoke either operation.
        """
        selectors: list[Sequence[str]] = []
        for template in (node_data.form_content, node_data.message_template.subject, node_data.message_template.body):
            selectors.extend(
                item.value_selector for item in VariableTemplateParser(template).extract_variable_selectors()
            )
        for form_input in node_data.inputs:
            selectors.extend(form_input.extract_variable_selectors())
        for recipient in node_data.recipients_spec:
            if isinstance(recipient, DynamicEmail):
                selectors.append(recipient.selector)
        return {f"{node_id}.#{'.'.join(selector)}#": tuple(selector) for selector in selectors}
