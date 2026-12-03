from flask_restx import Resource
from pydantic import BaseModel

from controllers.common.schema import JsonResponseWithStatus, register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.datasets.permission_keys import get_dataset_permission_keys
from controllers.console.datasets.rag_pipeline.rag_pipeline_import import RagPipelineImportResponse
from controllers.console.datasets.rag_pipeline.workflow_admission import dataset_creation
from controllers.console.wraps import validate_request
from core.rbac import RBACResourceWhitelistScope
from extensions.ext_application_services import application_services
from fields.dataset_fields import DatasetDetailResponse
from libs.helper import dump_response
from machinery.context import RequestContext
from services.entities.dsl_entities import ImportMode, ImportStatus
from services.entities.knowledge_entities.rag_pipeline_entities import IconInfo

DEFAULT_RAG_PIPELINE_DATASET_ICON = IconInfo(
    icon="📙",
    icon_background="#FFF4ED",
    icon_type="emoji",
)


class RagPipelineDatasetImportPayload(BaseModel):
    yaml_content: str
    icon_info: IconInfo | None = None


register_schema_models(console_ns, RagPipelineDatasetImportPayload)
register_response_schema_models(console_ns, DatasetDetailResponse, RagPipelineImportResponse)


@console_ns.route("/rag/pipeline/dataset")
class CreateRagPipelineDatasetApi(Resource):
    @console_ns.expect(console_ns.models[RagPipelineDatasetImportPayload.__name__])
    @console_ns.response(400, "Invalid template", console_ns.models[RagPipelineImportResponse.__name__])
    @console_ns.response(
        201,
        "RAG pipeline dataset import started",
        console_ns.models[RagPipelineImportResponse.__name__],
    )
    @dataset_creation
    def post(self, context: RequestContext) -> JsonResponseWithStatus:
        payload = validate_request(RagPipelineDatasetImportPayload)
        result = application_services().knowledge.pipeline.dsl.import_pipeline(
            context,
            pipeline_id=None,
            dataset_id=None,
            mode=ImportMode.YAML_CONTENT,
            yaml_content=payload.yaml_content,
            yaml_url=None,
            name=None,
            template_icon=payload.icon_info or DEFAULT_RAG_PIPELINE_DATASET_ICON,
        )
        return dump_response(RagPipelineImportResponse, result), 400 if result.status == ImportStatus.FAILED else 201


@console_ns.route("/rag/pipeline/empty-dataset")
class CreateEmptyRagPipelineDatasetApi(Resource):
    @console_ns.response(201, "RAG pipeline dataset created", console_ns.models[DatasetDetailResponse.__name__])
    @dataset_creation
    def post(self, context: RequestContext) -> JsonResponseWithStatus:
        dataset = application_services().knowledge.datasets.create_rag_pipeline_dataset(
            context,
            values={
                "name": "",
                "description": "",
                "icon_info": DEFAULT_RAG_PIPELINE_DATASET_ICON.model_dump(),
                "permission": RBACResourceWhitelistScope.ONLY_ME,
                "partial_member_list": None,
            },
        )
        return dump_response(
            DatasetDetailResponse,
            {**dataset, "permission_keys": get_dataset_permission_keys(context, dataset["id"])},
        ), 201
