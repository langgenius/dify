from functools import partial

from flask_restx import Resource
from pydantic import BaseModel, Field

from controllers.common.errors import InvalidArgumentError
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
from fields.rag_pipeline_fields import RagPipelineImportResponse, rag_pipeline_import_fields
from libs.helper import dump_response
from libs.uuid_utils import UUIDStr
from machinery.context import RequestContext
from services.entities.dsl_import_status import ImportMode
from services.rag_pipeline.dsl.contracts import ImportFailed, ImportPending, ImportPipelineCommand, PipelineImportResult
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
        try:
            mode = ImportMode(payload.mode)
        except ValueError as error:
            raise InvalidArgumentError(f"Invalid import_mode: {payload.mode}") from error
        result = application_services().knowledge.pipeline.importing.import_pipeline(
            context,
            ImportPipelineCommand(
                target_pipeline_id=payload.pipeline_id,
                expected_dataset_id=dataset_id,
                mode=mode,
                yaml_content=payload.yaml_content,
                yaml_url=payload.yaml_url,
                dataset_name=payload.name,
            ),
        )
        return _import_response(result)


def _import_response(result: PipelineImportResult) -> JsonResponseWithStatus:
    status = 400 if isinstance(result, ImportFailed) else 202 if isinstance(result, ImportPending) else 200
    return dump_response(RagPipelineImportResponse, rag_pipeline_import_fields(result)), status


@console_ns.route("/rag/pipelines/imports/<string:import_id>/confirm")
class RagPipelineImportConfirmApi(Resource):
    @console_ns.response(200, "Import confirmed", console_ns.models[RagPipelineImportResponse.__name__])
    @console_ns.response(400, "Import failed", console_ns.models[RagPipelineImportResponse.__name__])
    @workflow_errors
    @dsl_import
    def post(self, context: RequestContext, import_id: str) -> JsonResponseWithStatus:
        result = application_services().knowledge.pipeline.importing.confirm_import(
            context, import_id, partial(admit_dsl_import, context)
        )
        return _import_response(result)


@console_ns.route("/rag/pipelines/imports/<string:pipeline_id>/check-dependencies")
@console_ns.doc(params={"pipeline_id": {"in": "path", "format": "uuid"}})
class RagPipelineImportCheckDependenciesApi(Resource):
    @console_ns.response(
        200,
        "Dependencies checked",
        console_ns.models[RagPipelineImportCheckDependenciesResponse.__name__],
    )
    @workflow_errors
    @pipeline_dependencies
    def get(self, scope: PipelineScope) -> JsonResponseWithStatus:
        result = application_services().knowledge.pipeline.exporting.check_dependencies(
            scope.context, scope.pipeline_id, dataset_id=scope.dataset_id
        )
        return dump_response(RagPipelineImportCheckDependenciesResponse, {"leaked_dependencies": result}), 200


@console_ns.route("/rag/pipelines/<string:pipeline_id>/exports")
@console_ns.doc(params={"pipeline_id": {"in": "path", "format": "uuid"}})
class RagPipelineExportApi(Resource):
    @console_ns.doc(params=query_params_from_model(IncludeSecretQuery))
    @console_ns.response(200, "Pipeline exported", console_ns.models[SimpleDataResponse.__name__])
    @workflow_errors
    @pipeline_export
    def get(self, scope: PipelineScope) -> JsonResponseWithStatus:
        query = validate_request(IncludeSecretQuery)
        result = application_services().knowledge.pipeline.exporting.export(
            scope.context, scope.pipeline_id, dataset_id=scope.dataset_id, include_secret=query.include_secret == "true"
        )
        return dump_response(SimpleDataResponse, {"data": result}), 200
