"""Node types the server can run: server knowledge, not workspace data."""

from __future__ import annotations

from collections.abc import Mapping
from http import HTTPStatus
from typing import Any, override

from flask_restx import Resource
from pydantic import BaseModel
from pydantic.json_schema import GenerateJsonSchema

from constants.personal_access_token import PersonalAccessTokenPolicy
from controllers.openapi import openapi_ns
from controllers.openapi._contract import Example, Kind, endpoint
from controllers.openapi._errors import NodeTypeNotFound
from controllers.openapi._models import NodeTypeDetailResponse, NodeTypeListResponse, NodeTypeRow
from controllers.openapi.auth.context import Context
from core.workflow.node_factory import LATEST_VERSION, get_node_type_classes_mapping
from services.workflow.node_defaults import complete_sub_models, node_data_type
from services.workflow_service import WorkflowService


class _WithoutGeneratedTitles(GenerateJsonSchema):
    """Leaves out the title pydantic makes from each field's name: it only repeats the name."""

    @override
    def field_title_should_be_set(self, schema: object) -> bool:
        return False


def _complete_default_config(model: type[BaseModel], default_config: Mapping[str, Any]) -> dict[str, Any]:
    config = default_config.get("config")
    if not isinstance(config, Mapping):
        return dict(default_config)
    return {**default_config, "config": complete_sub_models(model, config)}


@openapi_ns.route("/node-types")
class NodeTypeListApi(Resource):
    @endpoint(
        op="get.node_type",
        pat_policy=PersonalAccessTokenPolicy.IDENTITY_DISCOVERY,
        kind=Kind.OBJECT,
        summary="Every node type this server can run; import decides which a mode allows",
        examples=(Example(title="List node types", input={}),),
        requirements=(),
        returns=(HTTPStatus.OK, NodeTypeListResponse, "Node types"),
    )
    def get(self, ctx: Context):
        rows = [
            NodeTypeRow(type=str(node_type), version=versions[LATEST_VERSION].version())
            for node_type, versions in get_node_type_classes_mapping().items()
        ]
        return NodeTypeListResponse(data=sorted(rows, key=lambda row: row.type))


@openapi_ns.route("/node-types/<string:node_type>")
class NodeTypeDetailApi(Resource):
    @endpoint(
        op="describe.node_type",
        pat_policy=PersonalAccessTokenPolicy.IDENTITY_DISCOVERY,
        kind=Kind.OBJECT,
        summary="The JSON schema of a node type's data and its default config",
        examples=(Example(title="Describe the LLM node", input={"node_type": "llm"}),),
        requirements=(),
        returns=(HTTPStatus.OK, NodeTypeDetailResponse, "Node type"),
    )
    def get(self, ctx: Context, node_type: str):
        node_class = get_node_type_classes_mapping().get(node_type, {}).get(LATEST_VERSION)
        if node_class is None:
            raise NodeTypeNotFound()
        model = node_data_type(node_type, node_class)
        return NodeTypeDetailResponse(
            type=node_type,
            version=node_class.version(),
            schema=model.model_json_schema(schema_generator=_WithoutGeneratedTitles),
            default_config=_complete_default_config(model, WorkflowService().get_default_block_config(node_type)),
        )
