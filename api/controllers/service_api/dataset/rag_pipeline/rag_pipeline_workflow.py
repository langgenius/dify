import logging
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Any
from uuid import UUID

from flask import request
from pydantic import BaseModel, Field, RootModel, field_validator
from werkzeug.exceptions import Forbidden, HTTPException, ServiceUnavailable

from controllers.common.errors import (
    FilenameNotExistsError,
    FileTooLargeError,
    InvalidArgumentError,
    NoFileUploadedError,
    NotFoundError,
    TooManyFilesError,
    UnsupportedFileTypeError,
)
from controllers.common.fields import WorkflowBlockingResponse
from controllers.common.schema import (
    query_params_from_model,
    query_params_from_request,
    register_response_schema_models,
    register_schema_model,
)
from controllers.console.wraps import validate_request
from controllers.service_api import service_api_ns
from controllers.service_api.dataset.error import PipelineRunError
from controllers.service_api.flask_admission import DatasetApiResource
from controllers.service_api.schema import event_stream_response, json_or_event_stream_response, multipart_file_params
from core.entities.knowledge_entities import PipelineDataset, PipelineDocument
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs import helper
from libs.external_api import error_responses
from libs.helper import dump_response
from libs.uuid_utils import UUIDStrOrEmpty
from machinery.context import RequestContext
from services.data_source.credential_gateway import DatasourceCredentialNotFoundError
from services.errors import file as file_errors
from services.errors.rag_pipeline import PipelineNotFoundError
from services.knowledge.dataset_access import DatasetAccessError
from services.knowledge.documents.contracts import (
    DocumentVectorSpaceLimitExceededError,
    DocumentVectorSpaceUnavailableError,
)
from services.rag_pipeline.entity.pipeline_service_api_entities import (
    DatasourceType,
    PipelineRunApiEntity,
)


class DatasourceNodeRunPayload(BaseModel):
    inputs: dict[str, Any] = Field(description="Input variables for the datasource node.")
    datasource_type: DatasourceType = Field(description="Type of the datasource.")
    credential_id: UUIDStrOrEmpty | None = Field(
        default=None, description="Datasource credential ID. Uses the default if omitted."
    )
    is_published: bool = Field(
        description=(
            "Whether to run the published or draft version of the node. `true` runs the published version, "
            "`false` runs the draft."
        )
    )


class DatasourcePluginsQuery(BaseModel):
    is_published: bool = Field(
        default=True,
        description=(
            "Whether to retrieve nodes from the published or draft pipeline. `true` returns nodes from the published "
            "version, `false` returns nodes from the draft."
        ),
    )


class DatasourceCredentialInfoResponse(ResponseModel):
    id: str | None = None
    name: str | None = None
    type: str | None = None
    is_default: bool | None = None


class DatasourcePluginResponse(ResponseModel):
    node_id: str | None = None
    plugin_id: str | None = None
    provider_name: str | None = None
    datasource_type: str | None = None
    title: str | None = None
    user_input_variables: list[dict[str, Any]] = Field(default_factory=list)
    credentials: list[DatasourceCredentialInfoResponse] = Field(default_factory=list)


class DatasourcePluginListResponse(RootModel[list[DatasourcePluginResponse]]):
    pass


class PipelineUploadFileResponse(ResponseModel):
    id: str
    name: str
    size: int
    extension: str
    mime_type: str | None = None
    created_by: str
    created_at: str | None = None

    @field_validator("created_at", mode="before")
    @classmethod
    def _normalize_created_at(cls, value: datetime | str | None) -> str | None:
        if isinstance(value, datetime):
            return value.isoformat()
        return value


class PublishedPipelineRunResponse(ResponseModel):
    batch: str
    dataset: PipelineDataset
    documents: list[PipelineDocument]


class PipelineRunJsonResponse(RootModel[PublishedPipelineRunResponse | WorkflowBlockingResponse]):
    """JSON result for published runs and draft runs using `response_mode: blocking`."""


register_schema_model(service_api_ns, DatasourceNodeRunPayload)
register_schema_model(service_api_ns, DatasourcePluginsQuery)
register_schema_model(service_api_ns, PipelineRunApiEntity)
register_response_schema_models(
    service_api_ns,
    DatasourceCredentialInfoResponse,
    DatasourcePluginResponse,
    DatasourcePluginListResponse,
    PipelineUploadFileResponse,
    WorkflowBlockingResponse,
    PublishedPipelineRunResponse,
    PipelineRunJsonResponse,
)


@contextmanager
def _pipeline_binding_errors() -> Generator[None]:
    """Translate an unconfigured or concurrently removed pipeline binding to the dataset API's 400 response."""
    try:
        yield
    except PipelineNotFoundError as exc:
        raise InvalidArgumentError("Pipeline not found") from exc


@service_api_ns.route("/datasets/<uuid:dataset_id>/pipeline/datasource-plugins")
class DatasourcePluginsApi(DatasetApiResource):
    """Resource for datasource plugins."""

    @service_api_ns.doc(
        summary="List Datasource Plugins",
        description=(
            "List the datasource nodes configured in the knowledge pipeline. Each node includes the plugin it uses "
            "plus the metadata needed to run it."
        ),
        tags=["Knowledge Pipeline"],
        responses={
            200: "List of datasource nodes configured in the pipeline.",
            404: "`not_found` : Dataset not found.",
        },
    )
    @service_api_ns.doc(shortcut="list_rag_pipeline_datasource_plugins")
    @service_api_ns.doc(description="List all datasource plugins for a rag pipeline")
    @service_api_ns.doc(params={"dataset_id": "Knowledge base ID."})
    @service_api_ns.doc(params=query_params_from_model(DatasourcePluginsQuery))
    @service_api_ns.doc(
        responses={
            200: "Datasource plugins retrieved successfully",
            400: "Bad request - pipeline is not configured",
            401: "Unauthorized - invalid API token",
        }
    )
    @service_api_ns.response(
        200,
        "Datasource plugins retrieved successfully",
        service_api_ns.models[DatasourcePluginListResponse.__name__],
    )
    def get(self, request_context: RequestContext, dataset_id: UUID):
        """List datasource metadata for the admitted dataset and selected workflow version."""
        query = query_params_from_request(DatasourcePluginsQuery)
        with _pipeline_binding_errors():
            datasource_plugins = application_services().knowledge.pipeline.dataset_api.datasource_plugins(
                request_context,
                str(dataset_id),
                published=query.is_published,
            )
        return dump_response(DatasourcePluginListResponse, datasource_plugins), 200


@service_api_ns.route("/datasets/<uuid:dataset_id>/pipeline/datasource/nodes/<string:node_id>/run")
class DatasourceNodeRunApi(DatasetApiResource):
    """Resource for datasource node run."""

    @service_api_ns.doc(
        summary="Run Datasource Node",
        description=(
            "Execute a single datasource node within the knowledge pipeline. Returns a streaming response with the "
            "node execution results."
        ),
        tags=["Knowledge Pipeline"],
        responses={
            200: "Streaming response with node execution events.",
            404: "`not_found` : Dataset not found.",
        },
    )
    @event_stream_response(service_api_ns)
    @service_api_ns.doc(shortcut="run_datasource_node")
    @service_api_ns.doc(description="Run a datasource node for a rag pipeline")
    @service_api_ns.doc(params={"dataset_id": "Knowledge base ID.", "node_id": "ID of the datasource node to execute."})
    @service_api_ns.doc(
        responses={
            200: "Datasource node run successfully",
            400: "Bad request - invalid payload or pipeline is not configured",
            401: "Unauthorized - invalid API token",
        }
    )
    @service_api_ns.expect(service_api_ns.models[DatasourceNodeRunPayload.__name__])
    def post(
        self,
        request_context: RequestContext,
        dataset_id: UUID,
        node_id: str,
    ):
        """Return datasource execution events for the admitted dataset."""
        payload = validate_request(DatasourceNodeRunPayload)
        with _pipeline_binding_errors():
            response = application_services().knowledge.pipeline.dataset_api.run_datasource(
                request_context,
                str(dataset_id),
                node_id,
                payload.inputs,
                payload.datasource_type,
                payload.credential_id,
                published=payload.is_published,
            )
        # response-contract:ignore compact_generate_response
        return helper.compact_generate_response(response)


@service_api_ns.route("/datasets/<uuid:dataset_id>/pipeline/run")
class PipelineRunApi(DatasetApiResource):
    """Resource for datasource node run."""

    @error_responses(PipelineRunError)
    @service_api_ns.doc(
        summary="Run Pipeline",
        description=(
            "Execute the full knowledge pipeline for a knowledge base. Published runs are queued and return batch "
            "metadata as JSON. Draft runs support blocking JSON and streaming Server-Sent Events."
        ),
        tags=["Knowledge Pipeline"],
        responses={
            200: (
                "Pipeline execution result. Published runs return a JSON object containing `batch`, `dataset`, and "
                "`documents`. Draft runs return `text/event-stream` for streaming mode or a workflow result JSON "
                "object for blocking mode."
            ),
            403: "`forbidden` : Forbidden.",
            404: "`not_found` : Dataset not found.",
            500: "`pipeline_run_error` : Pipeline execution failed.",
        },
    )
    @json_or_event_stream_response(service_api_ns)
    @service_api_ns.doc(shortcut="run_pipeline")
    @service_api_ns.doc(description="Run a datasource node for a rag pipeline")
    @service_api_ns.doc(params={"dataset_id": "Knowledge base ID."})
    @service_api_ns.doc(
        responses={
            200: "Pipeline run successfully",
            400: "Bad request - invalid payload or pipeline is not configured",
            401: "Unauthorized - invalid API token",
        }
    )
    @service_api_ns.expect(service_api_ns.models[PipelineRunApiEntity.__name__])
    @service_api_ns.response(
        200,
        "Pipeline run successfully",
        service_api_ns.models[PipelineRunJsonResponse.__name__],
    )
    def post(self, request_context: RequestContext, dataset_id: UUID):
        """Serialize the admitted pipeline run as JSON or an event stream."""
        payload = PipelineRunApiEntity.model_validate(service_api_ns.payload or {})
        try:
            with _pipeline_binding_errors():
                response = application_services().knowledge.pipeline.dataset_api.run(
                    request_context, str(dataset_id), payload
                )
            # response-contract:ignore compact_generate_response
            return helper.compact_generate_response(response)
        except DatasourceCredentialNotFoundError as exc:
            raise NotFoundError("Datasource credential not available.") from exc
        except DocumentVectorSpaceLimitExceededError as exc:
            raise Forbidden("The capacity of the vector space has reached the limit of your subscription.") from exc
        except DocumentVectorSpaceUnavailableError as exc:
            raise ServiceUnavailable(str(exc)) from exc
        except (ValueError, HTTPException, DatasetAccessError):
            # Invalid caller input (missing or malformed pipeline variables, unknown start node,
            # plan limits) and already-mapped HTTP errors keep their own status code. The shared
            # error handler turns ValueError into a 400 carrying the original message.
            raise
        except Exception as ex:
            logging.getLogger(__name__).exception("Pipeline execution failed")
            raise PipelineRunError() from ex


@service_api_ns.route("/datasets/pipeline/file-upload")
class KnowledgebasePipelineFileUploadApi(DatasetApiResource):
    """Resource for uploading a file to a knowledgebase pipeline."""

    @error_responses(
        FilenameNotExistsError, FileTooLargeError, NoFileUploadedError, TooManyFilesError, UnsupportedFileTypeError
    )
    @service_api_ns.doc(
        summary="Upload Pipeline File",
        description="Upload a file for use in a knowledge pipeline. Accepts a single file via `multipart/form-data`.",
        tags=["Knowledge Pipeline"],
        responses={
            201: "File uploaded successfully.",
            400: (
                "- `no_file_uploaded` : Please upload your file.\n"
                "- `filename_not_exists_error` : The specified filename does not exist.\n"
                "- `too_many_files` : Only one file is allowed."
            ),
            413: "`file_too_large` : File size exceeded.",
            415: "`unsupported_file_type` : File type not allowed.",
        },
    )
    @service_api_ns.doc(shortcut="knowledgebase_pipeline_file_upload")
    @service_api_ns.doc(description="Upload a file to a knowledgebase pipeline")
    @service_api_ns.doc(consumes=["multipart/form-data"], params=multipart_file_params(include_user=False))
    @service_api_ns.doc(
        responses={
            201: "File uploaded successfully",
            400: "Bad request - no file or invalid file",
            401: "Unauthorized - invalid API token",
            413: "File too large",
            415: "Unsupported file type",
        }
    )
    @service_api_ns.response(
        201,
        "File uploaded successfully",
        service_api_ns.models[PipelineUploadFileResponse.__name__],
    )
    def post(self, request_context: RequestContext):
        """Store a single multipart file for the admitted workspace and return its upload metadata."""
        if "file" not in request.files:
            raise NoFileUploadedError()

        if len(request.files) > 1:
            raise TooManyFilesError()

        file = request.files["file"]
        if not file.mimetype:
            raise UnsupportedFileTypeError()

        if not file.filename:
            raise FilenameNotExistsError

        try:
            upload_file = application_services().knowledge.pipeline.dataset_api.upload_file(
                request_context,
                filename=file.filename,
                content=file.stream.read(),
                mimetype=file.mimetype,
            )
        except file_errors.FileTooLargeError as file_too_large_error:
            raise FileTooLargeError(file_too_large_error.description) from file_too_large_error
        except file_errors.UnsupportedFileTypeError as caught_error:
            raise UnsupportedFileTypeError() from caught_error

        return dump_response(PipelineUploadFileResponse, upload_file), 201
