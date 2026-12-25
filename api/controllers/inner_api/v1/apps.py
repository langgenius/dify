"""Generic inner API v1 read endpoints for apps, sites, and API tokens."""

from __future__ import annotations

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
from controllers.inner_api.v1.schemas import (
    InnerApiTokenLookupPayload,
    InnerApiTokenResponse,
    InnerAppListResponse,
    InnerAppResponse,
    InnerAppSearchPayload,
    InnerAppSearchResponse,
    InnerBatchGetByIdsPayload,
    InnerSiteListQuery,
    InnerSiteListResponse,
    InnerSiteResponse,
)
from controllers.inner_api.wraps import inner_api_only
from extensions.ext_application_services import application_services
from services.app.inner_query_service import InnerAppSearchParams, InnerSiteListParams

_SITE_QUERY_ARRAY_FIELDS = ("app_ids",)

register_schema_models(
    inner_api_ns,
    InnerAppSearchPayload,
    InnerBatchGetByIdsPayload,
    InnerApiTokenLookupPayload,
)
register_response_schema_models(
    inner_api_ns,
    InnerAppResponse,
    InnerAppSearchResponse,
    InnerAppListResponse,
    InnerSiteResponse,
    InnerSiteListResponse,
    InnerApiTokenResponse,
    SimpleMessageResponse,
)


def _uuid_tuple(values: list[UUID] | None) -> tuple[str, ...] | None:
    return None if values is None else tuple(str(item) for item in values)


@inner_api_ns.route("/v1/apps:search")
class InnerV1AppSearch(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_search_apps")
    @inner_api_ns.expect(inner_api_ns.models[InnerAppSearchPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerAppSearchResponse.__name__])
    @model_validate(InnerAppSearchPayload)
    def post(self, args: InnerAppSearchPayload):
        """Search apps with generic filters, sorting, and offset pagination.

        Preconditions:
            Caller is authenticated with the inner API key.
        Postconditions:
            Returns raw app projections without cross-resource joins.
        """
        result = application_services().apps.inner_queries.search_apps(
            InnerAppSearchParams(
                id_in=_uuid_tuple(args.id_in),
                id_not_in=_uuid_tuple(args.id_not_in),
                tenant_id_in=_uuid_tuple(args.tenant_id_in),
                status=args.status,
                mode_in=tuple(args.mode_in) if args.mode_in is not None else None,
                name_icontains=args.name_icontains,
                enable_site=args.enable_site,
                has_workflow=args.has_workflow,
                has_app_model_config=args.has_app_model_config,
                app_model_config_id=str(args.app_model_config_id) if args.app_model_config_id is not None else None,
                sort_by=args.sort_by,
                sort_order=args.sort_order,
                offset=args.offset,
                limit=args.limit,
                include_count=args.include_count,
            )
        )
        return InnerAppSearchResponse(
            items=[InnerAppResponse.from_record(item) for item in result.items],
            total=result.total,
            offset=result.offset,
            limit=result.limit,
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/apps:batch-get")
class InnerV1AppBatchGet(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_batch_get_apps")
    @inner_api_ns.expect(inner_api_ns.models[InnerBatchGetByIdsPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerAppListResponse.__name__])
    @model_validate(InnerBatchGetByIdsPayload)
    def post(self, args: InnerBatchGetByIdsPayload):
        """Batch-fetch apps by UUID list.

        Preconditions:
            Caller is authenticated with the inner API key.
        Postconditions:
            Returns existing matching app projections.
        """
        records = application_services().apps.inner_queries.batch_get_apps([str(item) for item in args.ids])
        return InnerAppListResponse(
            items=[InnerAppResponse.from_record(item) for item in records],
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/apps/<uuid:app_id>")
class InnerV1AppDetail(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_get_app")
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerAppResponse.__name__])
    @inner_api_ns.response(HTTPStatus.NOT_FOUND, "App not found", inner_api_ns.models[SimpleMessageResponse.__name__])
    def get(self, app_id: UUID):
        """Fetch a single app record by UUID.

        Preconditions:
            Caller is authenticated with the inner API key.
        Postconditions:
            Returns 200 with the app projection or 404 when absent.
        """
        record = application_services().apps.inner_queries.get_app(str(app_id))
        if record is None:
            return SimpleMessageResponse(message="app not found").model_dump(mode="json"), HTTPStatus.NOT_FOUND
        return InnerAppResponse.from_record(record).model_dump(mode="json")


@inner_api_ns.route("/v1/sites")
class InnerV1SiteList(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc(
        "inner_v1_list_sites",
        params=query_params_from_model(InnerSiteListQuery),
        responses={HTTPStatus.BAD_REQUEST: "Invalid query parameters"},
    )
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerSiteListResponse.__name__])
    def get(self):
        """List sites filtered by app IDs, site code, or status.

        Preconditions:
            Caller is authenticated with the inner API key and supplies valid query parameters.
        Postconditions:
            Returns matching site projections up to ``limit``.
        """
        try:
            query = query_params_from_request(InnerSiteListQuery, list_fields=_SITE_QUERY_ARRAY_FIELDS)
        except ValidationError as exc:
            raise BadRequest(str(exc)) from exc

        records = application_services().apps.inner_queries.list_sites(
            InnerSiteListParams(
                app_ids=tuple(str(item) for item in query.app_ids),
                code=query.code,
                status=query.status,
                limit=query.limit,
            )
        )
        return InnerSiteListResponse(
            items=[InnerSiteResponse.from_record(item) for item in records],
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/sites/<uuid:site_id>")
class InnerV1SiteDetail(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_get_site")
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerSiteResponse.__name__])
    @inner_api_ns.response(HTTPStatus.NOT_FOUND, "Site not found", inner_api_ns.models[SimpleMessageResponse.__name__])
    def get(self, site_id: UUID):
        """Fetch a single site by UUID.

        Preconditions:
            Caller is authenticated with the inner API key.
        Postconditions:
            Returns 200 with the site projection or 404 when absent.
        """
        record = application_services().apps.inner_queries.get_site(str(site_id))
        if record is None:
            return SimpleMessageResponse(message="site not found").model_dump(mode="json"), HTTPStatus.NOT_FOUND
        return InnerSiteResponse.from_record(record).model_dump(mode="json")


@inner_api_ns.route("/v1/api-tokens:lookup")
class InnerV1ApiTokenLookup(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_lookup_api_token")
    @inner_api_ns.expect(inner_api_ns.models[InnerApiTokenLookupPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerApiTokenResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "API token not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerApiTokenLookupPayload)
    def post(self, args: InnerApiTokenLookupPayload):
        """Resolve an API token via request body so secrets never appear in URLs or logs.

        Preconditions:
            Caller is authenticated with the inner API key and supplies a non-empty token.
        Postconditions:
            Returns 200 with token metadata (excluding the raw secret) or 404 when absent.
        """
        record = application_services().apps.inner_queries.lookup_api_token(args.token)
        if record is None:
            return SimpleMessageResponse(message="api token not found").model_dump(mode="json"), HTTPStatus.NOT_FOUND
        return InnerApiTokenResponse.from_record(record).model_dump(mode="json")


@inner_api_ns.route("/v1/api-tokens/<uuid:token_id>")
class InnerV1ApiTokenDetail(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_get_api_token")
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerApiTokenResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "API token not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    def get(self, token_id: UUID):
        """Fetch API token metadata by UUID.

        Preconditions:
            Caller is authenticated with the inner API key.
        Postconditions:
            Returns 200 with token metadata (excluding the raw secret) or 404 when absent.
        """
        record = application_services().apps.inner_queries.get_api_token(str(token_id))
        if record is None:
            return SimpleMessageResponse(message="api token not found").model_dump(mode="json"), HTTPStatus.NOT_FOUND
        return InnerApiTokenResponse.from_record(record).model_dump(mode="json")
