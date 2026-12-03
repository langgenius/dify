from functools import partial

from flask_restx import Resource
from pydantic import BaseModel, Field

from controllers.common.fields import SimpleDataResponse
from controllers.common.schema import (
    JsonResponseWithStatus,
    query_params_from_model,
    register_response_schema_models,
    register_schema_models,
)
from controllers.console import console_ns
from controllers.console.datasets.rag_pipeline.workflow_admission import (
    admit_dsl_import,
    dsl_import,
    pipeline_dependencies,
    pipeline_export,
    workflow_errors,
)
from controllers.console.wraps import validate_request
from core.plugin.entities.plugin import PluginDependency
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.helper import dump_response
from libs.uuid_utils import UUIDStr
from machinery.context import RequestContext
from services.entities.dsl_entities import ImportStatus
from services.entities.knowledge_entities.rag_pipeline_entities import RagPipelineImportInfo
from services.rag_pipeline.entity.workflow import PipelineScope


class RagPipelineImportPayload(BaseModel):
    mode: str
    yaml_content: str | None = None
    yaml_url: str | None = None
    name: str | None = None
    description: str | None = None
    icon_type: str | None = None
    icon: str | None = None
    icon_background: str | None = None
    pipeline_id: UUIDStr | None = None


class IncludeSecretQuery(BaseModel):
    include_secret: str = Field(default="false", description="Whether to include secret values in the exported DSL")


class RagPipelineImportResponse(ResponseModel):
    id: str
    status: ImportStatus
    pipeline_id: str | None = None
    dataset_id: str | None = None
    current_dsl_version: str
    imported_dsl_version: str
    error: str = ""


class RagPipelineImportCheckDependenciesResponse(ResponseModel):
    leaked_dependencies: list[PluginDependency] = Field(default_factory=list)


register_schema_models(console_ns, RagPipelineImportPayload, IncludeSecretQuery)
register_response_schema_models(
    console_ns,
    RagPipelineImportCheckDependenciesResponse,
    RagPipelineImportResponse,
    SimpleDataResponse,
)


@console_ns.route("/rag/pipelines/imports")
class RagPipelineImportApi(Resource):
    @console_ns.expect(console_ns.models[RagPipelineImportPayload.__name__])
    @console_ns.response(200, "Import completed", console_ns.models[RagPipelineImportResponse.__name__])
    @console_ns.response(202, "Import pending confirmation", console_ns.models[RagPipelineImportResponse.__name__])
    @console_ns.response(400, "Import failed", console_ns.models[RagPipelineImportResponse.__name__])
    @workflow_errors
    @dsl_import
    def post(self, context: RequestContext) -> JsonResponseWithStatus:
        payload = validate_request(RagPipelineImportPayload)
        dataset_id = admit_dsl_import(context, payload.pipeline_id)
        result = application_services().knowledge.pipeline.dsl.import_pipeline(
            context,
            pipeline_id=payload.pipeline_id,
            dataset_id=dataset_id,
            mode=payload.mode,
            yaml_content=payload.yaml_content,
            yaml_url=payload.yaml_url,
            name=payload.name,
        )
        return _import_response(result)


def _import_response(result: RagPipelineImportInfo) -> JsonResponseWithStatus:
    status = 400 if result.status == ImportStatus.FAILED else 202 if result.status == ImportStatus.PENDING else 200
    return dump_response(RagPipelineImportResponse, result), status


@console_ns.route("/rag/pipelines/imports/<string:import_id>/confirm")
class RagPipelineImportConfirmApi(Resource):
    @console_ns.response(200, "Import confirmed", console_ns.models[RagPipelineImportResponse.__name__])
    @console_ns.response(400, "Import failed", console_ns.models[RagPipelineImportResponse.__name__])
    @workflow_errors
    @dsl_import
    def post(self, context: RequestContext, import_id: str) -> JsonResponseWithStatus:
        result = application_services().knowledge.pipeline.dsl.confirm(
            context, import_id, partial(admit_dsl_import, context)
        )
        return _import_response(result)


@console_ns.route("/rag/pipelines/imports/<uuid:pipeline_id>/check-dependencies")
class RagPipelineImportCheckDependenciesApi(Resource):
    @console_ns.response(
        200,
        "Dependencies checked",
        console_ns.models[RagPipelineImportCheckDependenciesResponse.__name__],
    )
    @workflow_errors
    @pipeline_dependencies
    def get(self, scope: PipelineScope) -> JsonResponseWithStatus:
        result = application_services().knowledge.pipeline.dsl.dependencies(scope)
        return dump_response(RagPipelineImportCheckDependenciesResponse, result), 200


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/exports")
class RagPipelineExportApi(Resource):
    @console_ns.doc(params=query_params_from_model(IncludeSecretQuery))
    @console_ns.response(200, "Pipeline exported", console_ns.models[SimpleDataResponse.__name__])
    @workflow_errors
    @pipeline_export
    def get(self, scope: PipelineScope) -> JsonResponseWithStatus:
        query = validate_request(IncludeSecretQuery)
        result = application_services().knowledge.pipeline.dsl.export(
            scope, include_secret=query.include_secret == "true"
        )
        return dump_response(SimpleDataResponse, {"data": result}), 200
