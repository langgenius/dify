"""Console endpoints for creating the knowledge base of a knowledge pipeline."""

from flask_restx import Resource
from pydantic import BaseModel

from controllers.common.schema import JsonResponseWithStatus, register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.datasets.permission_keys import get_dataset_permission_keys
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import model_validate
from enums.account import TenantAccountRole
from extensions.ext_application_services import application_services
from fields.dataset_fields import DatasetDetailResponse
from fields.rag_pipeline_fields import RagPipelineImportResponse, rag_pipeline_import_fields
from libs.helper import dump_response
from machinery.context import RequestContext
from models.dataset import DatasetPermissionEnum
from services.entities.knowledge_entities.rag_pipeline_entities import IconInfo
from services.rag_pipeline.dataset_from_dsl import CreateDatasetFromDslCommand
from services.rag_pipeline.dsl.contracts import DatasetIconChoice

_DATASET_EDIT_ROLES = frozenset(
    {
        TenantAccountRole.OWNER,
        TenantAccountRole.ADMIN,
        TenantAccountRole.EDITOR,
        TenantAccountRole.DATASET_OPERATOR,
    }
)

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
    @console_ns.response(
        201,
        "RAG pipeline dataset import started",
        console_ns.models[RagPipelineImportResponse.__name__],
    )
    @console_account_admission(allowed_roles=_DATASET_EDIT_ROLES, billing_rate_limit="knowledge")
    @model_validate(RagPipelineDatasetImportPayload)
    def post(
        self, req_data: RagPipelineDatasetImportPayload, request_context: RequestContext
    ) -> JsonResponseWithStatus:
        icon = req_data.icon_info or DEFAULT_RAG_PIPELINE_DATASET_ICON
        result = application_services().knowledge.pipeline_dsl.dataset_creation.create(
            request_context,
            CreateDatasetFromDslCommand(
                yaml_content=req_data.yaml_content,
                icon=DatasetIconChoice(
                    icon=icon.icon,
                    icon_type=icon.icon_type,
                    icon_background=icon.icon_background,
                    icon_url=icon.icon_url,
                ),
            ),
        )
        return dump_response(RagPipelineImportResponse, rag_pipeline_import_fields(result)), 201


@console_ns.route("/rag/pipeline/empty-dataset")
class CreateEmptyRagPipelineDatasetApi(Resource):
    @console_ns.response(201, "RAG pipeline dataset created", console_ns.models[DatasetDetailResponse.__name__])
    @console_account_admission(allowed_roles=_DATASET_EDIT_ROLES, billing_rate_limit="knowledge")
    def post(self, request_context: RequestContext) -> JsonResponseWithStatus:
        dataset = application_services().knowledge.datasets.create_rag_pipeline_dataset(
            request_context,
            values={
                "name": "",
                "description": "",
                "icon_info": DEFAULT_RAG_PIPELINE_DATASET_ICON.model_dump(),
                "permission": DatasetPermissionEnum.ONLY_ME,
                "partial_member_list": None,
            },
        )
        return dump_response(
            DatasetDetailResponse,
            {**dataset, "permission_keys": get_dataset_permission_keys(request_context, dataset["id"])},
        ), 201
