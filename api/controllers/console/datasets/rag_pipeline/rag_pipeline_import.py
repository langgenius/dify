"""Console endpoints for importing and exporting knowledge pipeline DSL documents."""

from collections.abc import Generator
from contextlib import contextmanager
from http import HTTPStatus

from flask_restx import Resource
from pydantic import BaseModel, Field, field_validator

from controllers.common.errors import InvalidArgumentError
from controllers.common.fields import SimpleDataResponse
from controllers.common.rbac import DatasetByPipeline, RBACCheck, Workspace
from controllers.common.schema import (
    JsonResponseWithStatus,
    query_params_from_model,
    register_response_schema_models,
    register_schema_models,
)
from controllers.console import console_ns
from controllers.console.datasets.error import PipelineNotFoundError as PipelineNotFoundHttpError
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import RBACPermission, model_validate
from core.plugin.entities.plugin import PluginDependency
from enums.account import TenantAccountRole
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from fields.rag_pipeline_fields import RagPipelineImportResponse, rag_pipeline_import_fields
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from services.entities.dsl_import_status import ImportMode
from services.rag_pipeline.dsl.contracts import (
    ImportFailed,
    ImportPending,
    ImportPipelineCommand,
    PipelineImportResult,
)
from services.rag_pipeline.dsl.errors import (
    PipelineDslDependencyError,
    PipelineExportError,
    PipelineNotFoundError,
)

_EDIT_ROLES = frozenset({TenantAccountRole.OWNER, TenantAccountRole.ADMIN, TenantAccountRole.EDITOR})


class RagPipelineImportPayload(BaseModel):
    mode: ImportMode
    yaml_content: str | None = None
    yaml_url: str | None = None
    name: str | None = None
    description: str | None = None
    icon_type: str | None = None
    icon: str | None = None
    icon_background: str | None = None
    pipeline_id: str | None = None

    @field_validator("mode", mode="before")
    @classmethod
    def _require_known_mode(cls, value: object) -> ImportMode:
        """Refuse an unknown mode with the endpoint's own 400 instead of a generic validation error."""
        try:
            return ImportMode(value)
        except ValueError as error:
            raise InvalidArgumentError(f"Invalid import_mode: {value}") from error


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


@contextmanager
def _pipeline_dsl_errors() -> Generator[None]:
    """Translate the failures of reading a pipeline for export or for its dependency check."""
    try:
        yield
    except PipelineNotFoundError as error:
        raise PipelineNotFoundHttpError() from error
    except (PipelineDslDependencyError, PipelineExportError) as error:
        raise InvalidArgumentError(str(error)) from error


def _import_response(result: PipelineImportResult) -> JsonResponseWithStatus:
    """Serialize an import result with the status its variant maps to."""
    match result:
        case ImportFailed():
            status = HTTPStatus.BAD_REQUEST
        case ImportPending():
            status = HTTPStatus.ACCEPTED
        case _:
            status = HTTPStatus.OK
    return dump_response(RagPipelineImportResponse, rag_pipeline_import_fields(result)), status


@console_ns.route("/rag/pipelines/imports")
class RagPipelineImportApi(Resource):
    @console_ns.expect(console_ns.models[RagPipelineImportPayload.__name__])
    @console_ns.response(200, "Import completed", console_ns.models[RagPipelineImportResponse.__name__])
    @console_ns.response(202, "Import pending confirmation", console_ns.models[RagPipelineImportResponse.__name__])
    @console_ns.response(400, "Import failed", console_ns.models[RagPipelineImportResponse.__name__])
    @console_account_admission(
        allowed_roles=_EDIT_ROLES,
        rbac_checks=[RBACCheck(RBACPermission.DATASET_CREATE_AND_MANAGEMENT, Workspace())],
    )
    @model_validate(RagPipelineImportPayload)
    def post(self, payload: RagPipelineImportPayload, request_context: RequestContext) -> JsonResponseWithStatus:
        result = application_services().knowledge.pipeline_dsl.importing.import_pipeline(
            request_context,
            ImportPipelineCommand(
                mode=payload.mode,
                yaml_content=payload.yaml_content,
                yaml_url=payload.yaml_url,
                target_pipeline_id=payload.pipeline_id,
            ),
        )
        return _import_response(result)


@console_ns.route("/rag/pipelines/imports/<string:import_id>/confirm")
class RagPipelineImportConfirmApi(Resource):
    @console_ns.response(200, "Import confirmed", console_ns.models[RagPipelineImportResponse.__name__])
    @console_ns.response(400, "Import failed", console_ns.models[RagPipelineImportResponse.__name__])
    @console_account_admission(
        allowed_roles=_EDIT_ROLES,
        rbac_checks=[RBACCheck(RBACPermission.DATASET_CREATE_AND_MANAGEMENT, Workspace())],
    )
    def post(self, request_context: RequestContext, import_id: str) -> JsonResponseWithStatus:
        return _import_response(
            application_services().knowledge.pipeline_dsl.importing.confirm_import(request_context, import_id)
        )


@console_ns.route("/rag/pipelines/imports/<string:pipeline_id>/check-dependencies")
class RagPipelineImportCheckDependenciesApi(Resource):
    @error_responses(PipelineNotFoundHttpError)
    @console_ns.response(
        200,
        "Dependencies checked",
        console_ns.models[RagPipelineImportCheckDependenciesResponse.__name__],
    )
    @console_account_admission(
        allowed_roles=_EDIT_ROLES,
        rbac_checks=[RBACCheck(RBACPermission.DATASET_READONLY, DatasetByPipeline())],
    )
    def get(self, request_context: RequestContext, pipeline_id: str) -> JsonResponseWithStatus:
        with _pipeline_dsl_errors():
            missing = application_services().knowledge.pipeline_dsl.exporting.check_dependencies(
                request_context, pipeline_id
            )
        return dump_response(RagPipelineImportCheckDependenciesResponse, {"leaked_dependencies": missing}), 200


@console_ns.route("/rag/pipelines/<string:pipeline_id>/exports")
class RagPipelineExportApi(Resource):
    @error_responses(PipelineNotFoundHttpError)
    @console_ns.doc(params=query_params_from_model(IncludeSecretQuery))
    @console_ns.response(200, "Pipeline exported", console_ns.models[SimpleDataResponse.__name__])
    @console_account_admission(
        allowed_roles=_EDIT_ROLES,
        rbac_checks=[RBACCheck(RBACPermission.DATASET_IMPORT_EXPORT_DSL, DatasetByPipeline())],
    )
    @model_validate(IncludeSecretQuery)
    def get(
        self, query: IncludeSecretQuery, request_context: RequestContext, pipeline_id: str
    ) -> JsonResponseWithStatus:
        with _pipeline_dsl_errors():
            document = application_services().knowledge.pipeline_dsl.exporting.export(
                request_context, pipeline_id, include_secret=query.include_secret == "true"
            )
        return dump_response(SimpleDataResponse, {"data": document}), 200
