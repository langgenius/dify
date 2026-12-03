"""Read-only inner API exposing canonical workspace quota ranking.

Invariants:
- Ranking is computed in Dify by merging live Redis starts with a fresh primary
  SQL snapshot; callers never query Dify Redis directly or reimplement ordering.
- This endpoint is read-only and never mutates resource entitlement status.
"""

from datetime import UTC, datetime
from http import HTTPStatus
from uuid import UUID

from flask_restx import Resource
from werkzeug.exceptions import ServiceUnavailable

from controllers.common.schema import register_response_schema_models
from controllers.console.wraps import setup_required
from controllers.inner_api import inner_api_ns
from controllers.inner_api.wraps import inner_api_only
from domain.app.run_recency import ResourceKind
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from services.app.run_recency import RunRecencyUnavailableError


class RankedAppResourceResponse(ResponseModel):
    kind: ResourceKind
    id: str
    status: str
    effective_last_run_at: datetime | None
    updated_at: datetime
    created_at: datetime


class AppQuotaRankingResponse(ResponseModel):
    tenant_id: str
    items: list[RankedAppResourceResponse]


register_response_schema_models(inner_api_ns, AppQuotaRankingResponse)


@inner_api_ns.route("/workspaces/<uuid:tenant_id>/apps/quota-ranking")
class AppQuotaRanking(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.response(
        HTTPStatus.OK,
        "Eligible resources in quota order",
        inner_api_ns.models[AppQuotaRankingResponse.__name__],
    )
    @inner_api_ns.response(HTTPStatus.SERVICE_UNAVAILABLE, "Pending run recency is unavailable; retry")
    def get(self, tenant_id: UUID):
        """Return all eligible workspace resources in canonical quota order.

        Precondition: Caller authenticated via ``X-Inner-Api-Key`` with ``INNER_API`` enabled.
        Postcondition: Returns the complete eligible pool (without top-N slicing)
        with UTC timestamps and resource status, or HTTP 503 if pending buffered
        state is unreadable.
        """
        try:
            candidates = application_services().apps.run_recency.rank(str(tenant_id))
        except RunRecencyUnavailableError as exc:
            raise ServiceUnavailable("Pending run recency is unavailable") from exc
        return AppQuotaRankingResponse(
            tenant_id=str(tenant_id),
            items=[
                RankedAppResourceResponse(
                    kind=c.resource.kind,
                    id=c.resource.id,
                    status=c.status,
                    effective_last_run_at=c.last_run_at.replace(tzinfo=UTC) if c.last_run_at is not None else None,
                    updated_at=c.updated_at.replace(tzinfo=UTC),
                    created_at=c.created_at.replace(tzinfo=UTC),
                )
                for c in candidates
            ],
        ).model_dump(mode="json")
