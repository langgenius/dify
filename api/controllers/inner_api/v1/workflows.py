"""Generic inner API v1 read endpoints for workflows, runs, app logs, app model configs, and messages."""

from __future__ import annotations

from datetime import UTC, datetime
from http import HTTPStatus
from uuid import UUID

from flask_restx import Resource
from pydantic import ValidationError
from werkzeug.exceptions import BadRequest

from controllers.common.fields import SimpleMessageResponse
from controllers.common.schema import (
    query_params_from_model,
    query_params_from_request,
    register_response_schema_models,
    register_schema_models,
)
from controllers.console.wraps import model_validate, setup_required
from controllers.inner_api import inner_api_ns
from controllers.inner_api.v1.workflows_schemas import (
    InnerAppModelConfigResponse,
    InnerAppModelConfigSearchPayload,
    InnerAppModelConfigSearchResponse,
    InnerMessageResponse,
    InnerMessageSearchPayload,
    InnerMessageSearchResponse,
    InnerToolWorkflowProviderQuery,
    InnerToolWorkflowProviderResponse,
    InnerWorkflowAppLogListResponse,
    InnerWorkflowAppLogResponse,
    InnerWorkflowAppLogSearchPayload,
    InnerWorkflowBatchGetPayload,
    InnerWorkflowDetailQuery,
    InnerWorkflowListResponse,
    InnerWorkflowResponse,
    InnerWorkflowRunResponse,
    InnerWorkflowRunSearchPayload,
    InnerWorkflowRunSearchResponse,
    InnerWorkflowSearchPayload,
    InnerWorkflowSearchResponse,
)
from controllers.inner_api.wraps import inner_api_only
from extensions.ext_application_services import application_services
from libs.datetime_utils import ensure_naive_utc, to_utc_iso
from services.app.inner_query_service import InnerAppModelConfigSearchParams, InnerMessageSearchParams
from services.workflow.inner_query_service import (
    InnerWorkflowAppLogSearchParams,
    InnerWorkflowRunSearchParams,
    InnerWorkflowSearchParams,
)

register_schema_models(
    inner_api_ns,
    InnerWorkflowSearchPayload,
    InnerWorkflowBatchGetPayload,
    InnerWorkflowRunSearchPayload,
    InnerWorkflowAppLogSearchPayload,
    InnerAppModelConfigSearchPayload,
    InnerMessageSearchPayload,
)
register_response_schema_models(
    inner_api_ns,
    InnerWorkflowResponse,
    InnerWorkflowSearchResponse,
    InnerWorkflowListResponse,
    InnerToolWorkflowProviderResponse,
    InnerWorkflowRunResponse,
    InnerWorkflowRunSearchResponse,
    InnerWorkflowAppLogResponse,
    InnerWorkflowAppLogListResponse,
    InnerAppModelConfigResponse,
    InnerAppModelConfigSearchResponse,
    InnerMessageResponse,
    InnerMessageSearchResponse,
    SimpleMessageResponse,
)


def _uuid_tuple(values: list[UUID] | None) -> tuple[str, ...] | None:
    return None if values is None else tuple(str(item) for item in values)


def _opt_dt(ts: int | None) -> datetime | None:
    return None if ts is None else datetime.fromtimestamp(ts, tz=UTC).replace(tzinfo=None)


@inner_api_ns.route("/v1/workflows:search")
class InnerV1WorkflowSearch(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_search_workflows")
    @inner_api_ns.expect(inner_api_ns.models[InnerWorkflowSearchPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerWorkflowSearchResponse.__name__])
    @model_validate(InnerWorkflowSearchPayload)
    def post(self, args: InnerWorkflowSearchPayload):
        result = application_services().inner_workflows.search_workflows(
            InnerWorkflowSearchParams(
                id_in=_uuid_tuple(args.id_in),
                tenant_id=str(args.tenant_id) if args.tenant_id is not None else None,
                app_id_in=_uuid_tuple(args.app_id_in),
                version=args.version,
                version_neq=args.version_neq,
                version_gt=args.version_gt,
                graph_contains=args.graph_contains,
                graph_contains_any=tuple(args.graph_contains_any) if args.graph_contains_any is not None else None,
                include_graph=args.include_graph,
                include_environment_variables=args.include_environment_variables,
                sort_by=args.sort_by,
                sort_order=args.sort_order,
                offset=args.offset,
                limit=args.limit,
                include_count=args.include_count,
            )
        )
        return InnerWorkflowSearchResponse(
            items=[InnerWorkflowResponse.from_record(item) for item in result.items],
            total=result.total,
            offset=result.offset,
            limit=result.limit,
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/workflows:batchGet")
class InnerV1WorkflowBatchGet(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_batch_get_workflows")
    @inner_api_ns.expect(inner_api_ns.models[InnerWorkflowBatchGetPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerWorkflowListResponse.__name__])
    @model_validate(InnerWorkflowBatchGetPayload)
    def post(self, args: InnerWorkflowBatchGetPayload):
        records = application_services().inner_workflows.batch_get_workflows(
            [str(item) for item in args.ids],
            include_graph=args.include_graph,
            include_environment_variables=args.include_environment_variables,
        )
        return InnerWorkflowListResponse(
            items=[InnerWorkflowResponse.from_record(item) for item in records],
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/workflows/<uuid:workflow_id>")
class InnerV1WorkflowDetail(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc(
        "inner_v1_get_workflow",
        params=query_params_from_model(InnerWorkflowDetailQuery),
        responses={HTTPStatus.BAD_REQUEST: "Invalid query parameters"},
    )
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerWorkflowResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Workflow not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    def get(self, workflow_id: UUID):
        try:
            query = query_params_from_request(InnerWorkflowDetailQuery)
        except ValidationError as exc:
            raise BadRequest(str(exc)) from exc

        record = application_services().inner_workflows.get_workflow(
            str(workflow_id),
            include_graph=query.include_graph,
            include_environment_variables=query.include_environment_variables,
        )
        if record is None:
            return SimpleMessageResponse(message="workflow not found").model_dump(mode="json"), HTTPStatus.NOT_FOUND
        return InnerWorkflowResponse.from_record(record).model_dump(mode="json")


@inner_api_ns.route("/v1/tool-workflow-providers/<uuid:provider_id>")
class InnerV1ToolWorkflowProviderDetail(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc(
        "inner_v1_get_tool_workflow_provider",
        params=query_params_from_model(InnerToolWorkflowProviderQuery),
        responses={HTTPStatus.BAD_REQUEST: "Invalid query parameters"},
    )
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerToolWorkflowProviderResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Tool workflow provider not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    def get(self, provider_id: UUID):
        try:
            query = query_params_from_request(InnerToolWorkflowProviderQuery)
        except ValidationError as exc:
            raise BadRequest(str(exc)) from exc

        record = application_services().inner_workflows.get_tool_workflow_provider(
            str(provider_id),
            tenant_id=str(query.tenant_id) if query.tenant_id is not None else None,
        )
        if record is None:
            return SimpleMessageResponse(message="tool workflow provider not found").model_dump(
                mode="json"
            ), HTTPStatus.NOT_FOUND
        return InnerToolWorkflowProviderResponse.from_record(record).model_dump(mode="json")


@inner_api_ns.route("/v1/workflow-runs:search")
class InnerV1WorkflowRunSearch(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_search_workflow_runs")
    @inner_api_ns.expect(inner_api_ns.models[InnerWorkflowRunSearchPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerWorkflowRunSearchResponse.__name__])
    @model_validate(InnerWorkflowRunSearchPayload)
    def post(self, args: InnerWorkflowRunSearchPayload):
        result = application_services().inner_workflows.search_workflow_runs(
            InnerWorkflowRunSearchParams(
                tenant_id_in=_uuid_tuple(args.tenant_id_in),
                app_id_in=_uuid_tuple(args.app_id_in),
                app_name_icontains=args.app_name_icontains,
                type_in=tuple(args.type_in) if args.type_in is not None else None,
                triggered_from_in=tuple(args.triggered_from_in) if args.triggered_from_in is not None else None,
                invocation_source_in=(
                    tuple(args.invocation_source_in) if args.invocation_source_in is not None else None
                ),
                source_match_mode=args.source_match_mode,
                status_in=tuple(args.status_in) if args.status_in is not None else None,
                created_by_in=_uuid_tuple(args.created_by_in),
                created_at_gte=_opt_dt(args.created_at_gte),
                created_at_lt=_opt_dt(args.created_at_lt),
                cursor_created_at=ensure_naive_utc(args.cursor_created_at)
                if args.cursor_created_at is not None
                else None,
                cursor_id=str(args.cursor_id) if args.cursor_id is not None else None,
                include_payload=args.include_payload,
                sort_order=args.sort_order,
                limit=args.limit,
                include_count=args.include_count,
            )
        )
        last_item = result.items[-1] if result.items else None
        return InnerWorkflowRunSearchResponse(
            items=[InnerWorkflowRunResponse.from_record(item) for item in result.items],
            total=result.total,
            limit=result.limit,
            next_cursor_created_at=to_utc_iso(last_item.created_at) if last_item is not None else None,
            next_cursor_id=last_item.id if last_item is not None else None,
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/workflow-app-logs:search")
class InnerV1WorkflowAppLogSearch(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_search_workflow_app_logs")
    @inner_api_ns.expect(inner_api_ns.models[InnerWorkflowAppLogSearchPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerWorkflowAppLogListResponse.__name__])
    @model_validate(InnerWorkflowAppLogSearchPayload)
    def post(self, args: InnerWorkflowAppLogSearchPayload):
        records = application_services().inner_workflows.search_workflow_app_logs(
            InnerWorkflowAppLogSearchParams(
                workflow_run_id_in=_uuid_tuple(args.workflow_run_id_in),
                created_from_in=tuple(args.created_from_in) if args.created_from_in is not None else None,
                limit=args.limit,
            )
        )
        return InnerWorkflowAppLogListResponse(
            items=[InnerWorkflowAppLogResponse.from_record(item) for item in records],
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/app-model-configs:search")
class InnerV1AppModelConfigSearch(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_search_app_model_configs")
    @inner_api_ns.expect(inner_api_ns.models[InnerAppModelConfigSearchPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerAppModelConfigSearchResponse.__name__])
    @model_validate(InnerAppModelConfigSearchPayload)
    def post(self, args: InnerAppModelConfigSearchPayload):
        result = application_services().apps.inner_queries.search_app_model_configs(
            InnerAppModelConfigSearchParams(
                id_in=_uuid_tuple(args.id_in),
                app_id=str(args.app_id) if args.app_id is not None else None,
                provider=args.provider,
                model_id=args.model_id,
                agent_mode_contains=args.agent_mode_contains,
                include_configs=args.include_configs,
                include_agent_mode=args.include_agent_mode,
                offset=args.offset,
                limit=args.limit,
                include_count=args.include_count,
            )
        )
        return InnerAppModelConfigSearchResponse(
            items=[InnerAppModelConfigResponse.from_record(item) for item in result.items],
            total=result.total,
            offset=result.offset,
            limit=result.limit,
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/messages:search")
class InnerV1MessageSearch(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_search_messages")
    @inner_api_ns.expect(inner_api_ns.models[InnerMessageSearchPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerMessageSearchResponse.__name__])
    @model_validate(InnerMessageSearchPayload)
    def post(self, args: InnerMessageSearchPayload):
        result = application_services().apps.inner_queries.search_messages(
            InnerMessageSearchParams(
                app_id_in=_uuid_tuple(args.app_id_in),
                tenant_id_in=_uuid_tuple(args.tenant_id_in),
                app_name_icontains=args.app_name_icontains,
                exclude_deleted_apps=args.exclude_deleted_apps,
                workflow_run_id_in=_uuid_tuple(args.workflow_run_id_in),
                workflow_run_id_is_null=args.workflow_run_id_is_null,
                app_mode_in=tuple(args.app_mode_in) if args.app_mode_in is not None else None,
                invoke_from_in=tuple(args.invoke_from_in) if args.invoke_from_in is not None else None,
                status=args.status,
                status_in=tuple(args.status_in) if args.status_in is not None else None,
                has_error=args.has_error,
                effective_error=args.effective_error,
                effective_status_in=(tuple(args.effective_status_in) if args.effective_status_in is not None else None),
                from_account_id=str(args.from_account_id) if args.from_account_id is not None else None,
                from_end_user_id=str(args.from_end_user_id) if args.from_end_user_id is not None else None,
                actor_id_in=_uuid_tuple(args.actor_id_in),
                created_at_gte=_opt_dt(args.created_at_gte),
                created_at_lt=_opt_dt(args.created_at_lt),
                cursor_created_at=ensure_naive_utc(args.cursor_created_at)
                if args.cursor_created_at is not None
                else None,
                cursor_id=str(args.cursor_id) if args.cursor_id is not None else None,
                sort_order=args.sort_order,
                limit=args.limit,
                include_count=args.include_count,
            )
        )
        last_item = result.items[-1] if result.items else None
        return InnerMessageSearchResponse(
            items=[InnerMessageResponse.from_record(item) for item in result.items],
            total=result.total,
            limit=result.limit,
            next_cursor_created_at=to_utc_iso(last_item.created_at) if last_item is not None else None,
            next_cursor_id=last_item.id if last_item is not None else None,
        ).model_dump(mode="json")
