from flask_restx import Resource
from pydantic import BaseModel

from controllers.common.schema import JsonResponseWithStatus, register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.datasets.rag_pipeline.workflow_admission import dataset_creation, workflow_errors
from controllers.console.wraps import validate_request
from extensions.ext_application_services import application_services
from fields.dataset_fields import DatasetDetailResponse
from fields.rag_pipeline_fields import RagPipelineImportResponse, rag_pipeline_import_fields
from libs.helper import dump_response
from machinery.context import RequestContext
from services.entities.knowledge_entities.rag_pipeline_entities import IconInfo
from services.rag_pipeline.dsl.contracts import ImportFailed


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
    @workflow_errors
    def post(self, context: RequestContext) -> JsonResponseWithStatus:
        payload = validate_request(RagPipelineDatasetImportPayload)
        result = application_services().knowledge.pipeline.datasets.create_from_template(
            context, yaml_content=payload.yaml_content, icon=payload.icon_info
        )
        return dump_response(RagPipelineImportResponse, rag_pipeline_import_fields(result)), 400 if isinstance(
            result, ImportFailed
        ) else 201


@console_ns.route("/rag/pipeline/empty-dataset")
class CreateEmptyRagPipelineDatasetApi(Resource):
    @console_ns.response(201, "RAG pipeline dataset created", console_ns.models[DatasetDetailResponse.__name__])
    @dataset_creation
    @workflow_errors
    def post(self, context: RequestContext) -> JsonResponseWithStatus:
        dataset = application_services().knowledge.pipeline.datasets.create_empty(context)
        return dump_response(DatasetDetailResponse, dataset), 201
