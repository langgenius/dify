"""Generic inner API v1 read endpoints for datasets, pipelines, and documents."""

from __future__ import annotations

from http import HTTPStatus
from uuid import UUID

from flask_restx import Resource

from controllers.common.fields import SimpleMessageResponse
from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.console.wraps import model_validate, setup_required
from controllers.inner_api import inner_api_ns
from controllers.inner_api.v1.schemas import (
    InnerBatchGetByIdsPayload,
    InnerDatasetBatchGetPayload,
    InnerDatasetListResponse,
    InnerDatasetResponse,
    InnerDocumentResponse,
    InnerPipelineListResponse,
    InnerPipelineResponse,
)
from controllers.inner_api.wraps import inner_api_only
from extensions.ext_application_services import application_services

register_schema_models(inner_api_ns, InnerDatasetBatchGetPayload, InnerBatchGetByIdsPayload)
register_response_schema_models(
    inner_api_ns,
    InnerDatasetResponse,
    InnerDatasetListResponse,
    InnerPipelineResponse,
    InnerPipelineListResponse,
    InnerDocumentResponse,
    SimpleMessageResponse,
)


@inner_api_ns.route("/v1/datasets:batch-get")
class InnerV1DatasetBatchGet(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_batch_get_datasets")
    @inner_api_ns.expect(inner_api_ns.models[InnerDatasetBatchGetPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerDatasetListResponse.__name__])
    @model_validate(InnerDatasetBatchGetPayload)
    def post(self, args: InnerDatasetBatchGetPayload):
        """Batch-fetch datasets by dataset UUIDs and/or pipeline UUIDs.

        Preconditions:
            Caller is authenticated with the inner API key.
        Postconditions:
            Returns existing matching dataset projections.
        """
        records = application_services().knowledge.inner_queries.batch_get_datasets(
            ids=[str(item) for item in args.ids],
            pipeline_ids=[str(item) for item in args.pipeline_ids],
        )
        return InnerDatasetListResponse(
            items=[InnerDatasetResponse.from_record(item) for item in records],
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/datasets/<uuid:dataset_id>")
class InnerV1DatasetDetail(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_get_dataset")
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerDatasetResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Dataset not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    def get(self, dataset_id: UUID):
        """Fetch a single dataset by UUID.

        Preconditions:
            Caller is authenticated with the inner API key.
        Postconditions:
            Returns 200 with the dataset projection or 404 when absent.
        """
        record = application_services().knowledge.inner_queries.get_dataset(str(dataset_id))
        if record is None:
            return SimpleMessageResponse(message="dataset not found").model_dump(mode="json"), HTTPStatus.NOT_FOUND
        return InnerDatasetResponse.from_record(record).model_dump(mode="json")


@inner_api_ns.route("/v1/pipelines:batch-get")
class InnerV1PipelineBatchGet(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_batch_get_pipelines")
    @inner_api_ns.expect(inner_api_ns.models[InnerBatchGetByIdsPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerPipelineListResponse.__name__])
    @model_validate(InnerBatchGetByIdsPayload)
    def post(self, args: InnerBatchGetByIdsPayload):
        """Batch-fetch pipelines by UUID list.

        Preconditions:
            Caller is authenticated with the inner API key.
        Postconditions:
            Returns existing matching pipeline projections.
        """
        records = application_services().knowledge.inner_queries.batch_get_pipelines([str(item) for item in args.ids])
        return InnerPipelineListResponse(
            items=[InnerPipelineResponse.from_record(item) for item in records],
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/documents/<uuid:document_id>")
class InnerV1DocumentDetail(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_get_document")
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerDocumentResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Document not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    def get(self, document_id: UUID):
        """Fetch a single document by UUID.

        Preconditions:
            Caller is authenticated with the inner API key.
        Postconditions:
            Returns 200 with the document projection or 404 when absent.
        """
        record = application_services().knowledge.inner_queries.get_document(str(document_id))
        if record is None:
            return SimpleMessageResponse(message="document not found").model_dump(mode="json"), HTTPStatus.NOT_FOUND
        return InnerDocumentResponse.from_record(record).model_dump(mode="json")
