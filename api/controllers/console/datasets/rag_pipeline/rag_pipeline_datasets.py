from flask_restx import Resource
from pydantic import BaseModel
from werkzeug.exceptions import Forbidden

from configs import dify_config
from controllers.common.schema import JsonResponseWithStatus, register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.datasets.permission_keys import get_dataset_permission_keys
from controllers.console.wraps import (
    account_initialization_required,
    cloud_edition_billing_rate_limit_check,
    model_validate,
    setup_required,
    with_current_tenant_id,
    with_current_user,
)
from core.logging.context import get_request_id, get_trace_id
from extensions.ext_application_services import application_services
from fields.dataset_fields import (
    DatasetDetailResponse,
)
from fields.rag_pipeline_fields import RagPipelineImportResponse
from libs.helper import dump_response
from libs.login import login_required
from machinery.context import RequestContext
from models import Account
from models.dataset import DatasetPermissionEnum
from services.enterprise import rbac_service as enterprise_rbac_service
from services.entities.knowledge_entities.rag_pipeline_entities import IconInfo
from services.rag_pipeline.dsl.contracts import CreateDatasetFromDslCommand, ImportCompleted, PipelineIcon
from services.rbac import contracts as rbac_contracts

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
    @setup_required
    @login_required
    @account_initialization_required
    @cloud_edition_billing_rate_limit_check("knowledge")
    @with_current_user
    @with_current_tenant_id
    @model_validate(RagPipelineDatasetImportPayload)
    def post(
        self,
        req_data: RagPipelineDatasetImportPayload,
        current_tenant_id: str,
        current_user: Account,
    ) -> JsonResponseWithStatus:
        # The role of the current user in the ta table must be admin, owner, or editor, or dataset_operator
        if not current_user.is_dataset_editor:
            raise Forbidden()
        icon = req_data.icon_info or DEFAULT_RAG_PIPELINE_DATASET_ICON
        result = application_services().pipeline_dsl.importing.create_dataset_from_dsl(
            RequestContext(
                request_id=get_request_id(),
                trace_id=get_trace_id(),
                account_id=current_user.id,
                active_workspace_id=current_tenant_id,
            ),
            CreateDatasetFromDslCommand(
                yaml_content=req_data.yaml_content,
                icon=PipelineIcon(
                    icon=icon.icon,
                    icon_type=icon.icon_type,
                    icon_background=icon.icon_background,
                    icon_url=icon.icon_url,
                ),
            ),
        )
        dataset_id = result.dataset_id if isinstance(result, ImportCompleted) else None

        if dify_config.RBAC_ENABLED and dataset_id is not None:
            enterprise_rbac_service.RBACService.DatasetAccess.replace_whitelist(
                current_tenant_id,
                current_user.id,
                dataset_id,
                rbac_contracts.ReplaceMemberBindings(automatic_include_workspace_members=False),
            )
            enterprise_rbac_service.try_sync_creator_access_policy_member_bindings(
                current_tenant_id,
                current_user.id,
                rbac_contracts.RBACResourceType.DATASET,
                dataset_id,
            )

        return RagPipelineImportResponse.from_result(result).model_dump(mode="json"), 201


@console_ns.route("/rag/pipeline/empty-dataset")
class CreateEmptyRagPipelineDatasetApi(Resource):
    @console_ns.response(201, "RAG pipeline dataset created", console_ns.models[DatasetDetailResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @cloud_edition_billing_rate_limit_check("knowledge")
    @with_current_user
    @with_current_tenant_id
    def post(self, current_tenant_id: str, current_user: Account) -> JsonResponseWithStatus:
        # The role of the current user in the ta table must be admin, owner, or editor, or dataset_operator
        if not current_user.is_dataset_editor:
            raise Forbidden()
        context = RequestContext(
            request_id=get_request_id(),
            trace_id=get_trace_id(),
            account_id=current_user.id,
            active_workspace_id=current_tenant_id,
        )
        dataset = application_services().knowledge.datasets.create_rag_pipeline_dataset(
            context,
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
            {**dataset, "permission_keys": get_dataset_permission_keys(context, dataset["id"])},
        ), 201
