from collections.abc import Callable
from functools import wraps
from uuid import UUID

from flask_restx import Resource

from controllers.common.controller_schemas import MetadataUpdatePayload
from controllers.common.errors import ForbiddenError, InvalidArgumentError, NotFoundError
from controllers.common.rbac import DatasetId, RBACCheck
from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import model_validate
from core.rbac import RBACPermission
from enums.account import TenantAccountRole
from extensions.ext_application_services import application_services
from fields.dataset_fields import (
    DatasetMetadataBuiltInFieldsResponse,
    DatasetMetadataListResponse,
    DatasetMetadataResponse,
)
from libs.helper import dump_response
from machinery.context import RequestContext
from services.errors.metadata import MetadataInvalidActionError, MetadataResourceNotFoundError
from services.knowledge.dataset_access import DatasetAccessDeniedError, DatasetNotFoundError
from services.knowledge.entities.knowledge_entities import (
    DocumentMetadataOperation,
    MetadataArgs,
    MetadataDetail,
    MetadataOperationData,
)

_DATASET_EDIT_ROLES = frozenset(filter(TenantAccountRole.is_dataset_edit_role, TenantAccountRole))


def metadata_errors[**P, T](method: Callable[P, T]) -> Callable[P, T]:
    @wraps(method)
    def wrapped(*args: P.args, **kwargs: P.kwargs) -> T:
        try:
            return method(*args, **kwargs)
        except (DatasetNotFoundError, MetadataResourceNotFoundError) as error:
            raise NotFoundError(str(error)) from error
        except DatasetAccessDeniedError as error:
            raise ForbiddenError(str(error)) from error
        except MetadataInvalidActionError as error:
            raise InvalidArgumentError("Invalid action.") from error

    return wrapped


register_schema_models(
    console_ns, MetadataArgs, MetadataOperationData, MetadataUpdatePayload, DocumentMetadataOperation, MetadataDetail
)
register_response_schema_models(
    console_ns,
    DatasetMetadataBuiltInFieldsResponse,
    DatasetMetadataListResponse,
    DatasetMetadataResponse,
)


@console_ns.route("/datasets/<uuid:dataset_id>/metadata")
class DatasetMetadataCreateApi(Resource):
    @console_ns.response(201, "Metadata created successfully", console_ns.models[DatasetMetadataResponse.__name__])
    @console_ns.response(422, "Invalid metadata field format")
    @console_ns.expect(console_ns.models[MetadataArgs.__name__])
    @console_account_admission(
        allowed_roles=_DATASET_EDIT_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.DATASET_EDIT, DatasetId()),),
    )
    @metadata_errors
    @model_validate(MetadataArgs)
    def post(self, req_data: MetadataArgs, request_context: RequestContext, dataset_id: UUID):
        """Create a field in the admitted dataset and return its public representation."""
        service = application_services().knowledge.metadata
        metadata = service.create_dataset_metadata(request_context, str(dataset_id), req_data)
        return dump_response(DatasetMetadataResponse, metadata), 201

    @console_ns.response(
        200, "Metadata retrieved successfully", console_ns.models[DatasetMetadataListResponse.__name__]
    )
    @console_account_admission(
        rbac_checks=(RBACCheck(RBACPermission.DATASET_READONLY, DatasetId()),),
    )
    @metadata_errors
    def get(self, request_context: RequestContext, dataset_id: UUID):
        """List fields and document counts for the accessible dataset."""
        service = application_services().knowledge.metadata
        return dump_response(
            DatasetMetadataListResponse, service.list_dataset_metadata(request_context, str(dataset_id))
        ), 200


@console_ns.route("/datasets/<uuid:dataset_id>/metadata/<uuid:metadata_id>")
class DatasetMetadataApi(Resource):
    @console_ns.response(200, "Metadata updated successfully", console_ns.models[DatasetMetadataResponse.__name__])
    @console_ns.response(422, "Invalid metadata field format")
    @console_ns.expect(console_ns.models[MetadataUpdatePayload.__name__])
    @console_account_admission(
        allowed_roles=_DATASET_EDIT_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.DATASET_EDIT, DatasetId()),),
    )
    @metadata_errors
    @model_validate(MetadataUpdatePayload)
    def patch(
        self, req_data: MetadataUpdatePayload, request_context: RequestContext, dataset_id: UUID, metadata_id: UUID
    ):
        """Rename the scoped field and return the updated representation."""
        service = application_services().knowledge.metadata
        metadata = service.rename_dataset_metadata(
            request_context, str(dataset_id), str(metadata_id), name=req_data.name
        )
        return dump_response(DatasetMetadataResponse, metadata), 200

    @console_ns.response(204, "Metadata deleted successfully")
    @console_account_admission(
        allowed_roles=_DATASET_EDIT_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.DATASET_EDIT, DatasetId()),),
    )
    @metadata_errors
    def delete(self, request_context: RequestContext, dataset_id: UUID, metadata_id: UUID):
        """Delete the scoped field and return an empty response."""
        service = application_services().knowledge.metadata
        service.delete_dataset_metadata(request_context, str(dataset_id), str(metadata_id))
        return "", 204


@console_ns.route("/datasets/metadata/built-in")
class DatasetMetadataBuiltInFieldApi(Resource):
    @console_ns.response(
        200,
        "Built-in fields retrieved successfully",
        console_ns.models[DatasetMetadataBuiltInFieldsResponse.__name__],
    )
    @console_account_admission()
    def get(self, request_context: RequestContext):
        """Return the built-in field catalog for an admitted Console account."""
        fields = application_services().knowledge.metadata.get_built_in_fields()
        return dump_response(DatasetMetadataBuiltInFieldsResponse, {"fields": fields}), 200


@console_ns.route("/datasets/<uuid:dataset_id>/metadata/built-in/<string:action>")
class DatasetMetadataBuiltInFieldActionApi(Resource):
    @console_ns.response(204, "Action completed successfully")
    @console_account_admission(
        allowed_roles=_DATASET_EDIT_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.DATASET_EDIT, DatasetId()),),
    )
    @metadata_errors
    def post(self, request_context: RequestContext, dataset_id: UUID, action: str):
        """Apply the requested built-in field action to the accessible dataset."""
        service = application_services().knowledge.metadata
        service.apply_dataset_built_in_field_action(request_context, str(dataset_id), action=action)
        return "", 204


@console_ns.route("/datasets/<uuid:dataset_id>/documents/metadata")
class DocumentMetadataEditApi(Resource):
    @console_ns.expect(console_ns.models[MetadataOperationData.__name__])
    @console_ns.response(
        204,
        "Documents metadata updated successfully",
    )
    @console_ns.response(404, "Dataset, document, or metadata not found")
    @console_account_admission(
        allowed_roles=_DATASET_EDIT_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.DATASET_EDIT, DatasetId()),),
    )
    @metadata_errors
    @model_validate(MetadataOperationData)
    def post(self, req_data: MetadataOperationData, request_context: RequestContext, dataset_id: UUID):
        """Apply the validated metadata batch in the admitted dataset."""
        service = application_services().knowledge.metadata
        service.update_dataset_documents_metadata(request_context, str(dataset_id), req_data)
        return "", 204
