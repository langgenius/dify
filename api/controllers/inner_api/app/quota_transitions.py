"""Billing owns entitlement decisions. This endpoint never accepts a caller-provided retention list."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from flask_restx import Resource
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool
from werkzeug.exceptions import BadRequest, Conflict, NotFound, ServiceUnavailable

from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.console.wraps import validate_request
from controllers.inner_api import inner_api_ns
from controllers.inner_api.wraps import inner_api_only
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from services.app.quota_transition import (
    CapacityChange,
    ChangeConflictError,
    ChangeOutcome,
    ChangeUnavailableError,
    WorkspaceNotFoundError,
)


class AppQuotaTransitionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transition_id: UUID
    revision: int = Field(strict=True, gt=0, le=2**63 - 1)
    effective_at: AwareDatetime = Field(description="Effective entitlement instant, in whole seconds with a timezone")
    target_limit: Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)] | None
    disable_excess: StrictBool
    preview: StrictBool


class AppQuotaTransitionResponse(ResponseModel):
    transition_id: UUID
    outcome: ChangeOutcome
    disabled_apps: int
    disabled_agents: int
    adjustment_deadline: datetime | None


register_schema_models(inner_api_ns, AppQuotaTransitionPayload)
register_response_schema_models(inner_api_ns, AppQuotaTransitionResponse)


@inner_api_ns.route("/workspaces/<uuid:tenant_id>/app-quota-transitions")
class WorkspaceAppQuotaTransition(Resource):
    @inner_api_only
    @inner_api_ns.doc("apply_workspace_app_quota_transition")
    @inner_api_ns.expect(inner_api_ns.models[AppQuotaTransitionPayload.__name__])
    @inner_api_ns.response(200, "Transition result", inner_api_ns.models[AppQuotaTransitionResponse.__name__])
    def post(self, tenant_id: UUID):
        """Validate one authenticated Billing command and return only committed counts or a preview."""
        payload = validate_request(AppQuotaTransitionPayload)
        try:
            change = CapacityChange(
                str(tenant_id),
                str(payload.transition_id),
                payload.revision,
                payload.effective_at.astimezone(UTC).replace(tzinfo=None),
                payload.target_limit,
                payload.disable_excess,
            )
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        try:
            result = application_services().apps.quota_transitions.reconcile(change, preview=payload.preview)
        except WorkspaceNotFoundError as exc:
            raise NotFound("Workspace not found") from exc
        except ChangeConflictError as exc:
            raise Conflict("Conflicting entitlement revision") from exc
        except ChangeUnavailableError as exc:
            raise ServiceUnavailable("App quota transition unavailable") from exc
        deadline = result.adjustment_deadline
        return AppQuotaTransitionResponse(
            transition_id=payload.transition_id,
            outcome=result.outcome,
            disabled_apps=result.disabled_apps,
            disabled_agents=result.disabled_agents,
            adjustment_deadline=deadline.replace(tzinfo=UTC) if deadline else None,
        ).model_dump(mode="json")
