from collections.abc import Mapping, Sequence
from typing import Any

from dify_runner_core.registry import AuthoringSchema

from core.workflow.nodes.datasource.entities import DatasourceNodeData
from graphon.enums import (
    BuiltinNodeTypes,
)
from graphon.nodes.base.variable_template_parser import VariableTemplateParser


class DatasourceSchema(AuthoringSchema):
    data_model = DatasourceNodeData
    node_type = BuiltinNodeTypes.DATASOURCE

    @classmethod
    def _extract_variable_selector_to_variable_mapping(
        cls,
        *,
        graph_config: Mapping[str, Any],
        node_id: str,
        node_data: DatasourceNodeData,
    ) -> Mapping[str, Sequence[str]]:
        """
        Extract variable selector to variable mapping
        :param graph_config: graph config
        :param node_id: node id
        :param node_data: node data
        :return:
        """
        result = {}
        if node_data.datasource_parameters:
            for parameter_name in node_data.datasource_parameters:
                input = node_data.datasource_parameters[parameter_name]
                match input.type:
                    case "mixed":
                        assert isinstance(input.value, str)
                        selectors = VariableTemplateParser(input.value).extract_variable_selectors()
                        for selector in selectors:
                            result[selector.variable] = selector.value_selector
                    case "variable":
                        result[parameter_name] = input.value
                    case "constant":
                        pass
                    case None:
                        pass

            result = {node_id + "." + key: value for key, value in result.items()}

        return result

    @classmethod
    def version(cls) -> str:
        return "1"
