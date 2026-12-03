"""Read delegation targets under the owning Composer's edit admission."""

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import asdict
from http import HTTPStatus
from uuid import UUID

from flask_restx import Resource

from controllers.common.rbac import AgentId, PlainApp, RBACCheck
from controllers.common.schema import query_params_from_model, register_response_schema_models
from controllers.console import console_ns
from controllers.console.agent.composer import _COMPOSER_EDIT_ROLES, _composer_errors, _workflow_composer_errors
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import RBACPermission, model_validate
from extensions.ext_application_services import application_services
from fields.agent_call_target_fields import (
    CallTargetCardResponse,
    CallTargetListQuery,
    CallTargetListResponse,
    CallTargetReferencesResponse,
)
from libs.exception import BaseHTTPException
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from models.agent_config_entities import AgentCallCandidateRef, AgentSoulConfig
from services.agent.workflow_composer_store import WorkflowComposerTarget, WorkflowComposerTargetKind
from services.agent_call_targets.contracts import TargetNotAvailableError, TargetReadError
from services.agent_calls.contracts import Target, TargetKind

register_response_schema_models(
    console_ns,
    CallTargetListResponse,
    CallTargetReferencesResponse,
    CallTargetCardResponse,
)


class CallTargetUnavailableHTTPError(BaseHTTPException):
    """Use the same Card error for absent, unauthorized, and unavailable targets."""

    error_code = "call_target_not_found"
    description = "Call Agent target not found."
    code = HTTPStatus.NOT_FOUND


class CallTargetReadHTTPError(BaseHTTPException):
    """Indicate that a catalog read should be retried."""

    error_code = "call_target_read_unavailable"
    description = "Unable to read Call Agent targets. Try again."
    code = HTTPStatus.SERVICE_UNAVAILABLE


@contextmanager
def _catalog_errors() -> Generator[None]:
    try:
        yield
    except TargetNotAvailableError as exc:
        raise CallTargetUnavailableHTTPError from exc
    except TargetReadError as exc:
        raise CallTargetReadHTTPError from exc


def _app_source(context: RequestContext, agent_id: UUID) -> tuple[str, tuple[AgentCallCandidateRef, ...]]:
    """Read an admitted Agent App's actual shared Composer config."""
    with _composer_errors():
        state = application_services().agent_apps.composer.get(context, str(agent_id))
    return state.agent.id, tuple(AgentSoulConfig.model_validate(state.agent_soul).call_agents)


def _workflow_source(
    context: RequestContext, app_id: UUID, node_id: str
) -> tuple[str | None, tuple[AgentCallCandidateRef, ...]]:
    """Read an admitted Workflow node without creating a Build conversation."""
    with _workflow_composer_errors():
        return application_services().workflow_composer_store.call_agent_source(
            tenant_id=context.active_workspace_id,
            target=WorkflowComposerTarget(WorkflowComposerTargetKind.WORKFLOW, str(app_id)),
            node_id=node_id,
        )


def _list_candidates(
    context: RequestContext, query: CallTargetListQuery, parent_agent_id: str | None
) -> dict[str, object]:
    with _catalog_errors():
        result = application_services().call_target_catalog.candidates(
            context,
            parent_agent_id=parent_agent_id,
            kind=TargetKind(query.kind.value) if query.kind is not None else None,
            keyword=query.keyword,
            page=query.page,
            limit=query.limit,
        )
    return dump_response(
        CallTargetListResponse,
        {
            "items": [
                {"target": asdict(item.target), "name": item.name, "version_id": item.version_id}
                for item in result.items
            ],
            "has_more": result.has_more,
            "can_connect_external": result.can_connect_external,
        },
    )


def _read_references(
    context: RequestContext, parent_agent_id: str | None, references: tuple[AgentCallCandidateRef, ...]
) -> dict[str, object]:
    result = application_services().call_target_catalog.references(
        context,
        parent_agent_id=parent_agent_id,
        targets=tuple(Target(TargetKind(ref.kind.value), ref.agent_id) for ref in references),
    )
    return dump_response(
        CallTargetReferencesResponse,
        {
            "items": [
                {"target": asdict(item.target), "state": item.state, "name": item.name, "version_id": item.version_id}
                for item in result
            ]
        },
    )


def _read_card(context: RequestContext, parent_agent_id: str | None, kind: str, target_id: UUID) -> dict[str, object]:
    try:
        target = Target(TargetKind(kind), str(target_id))
    except ValueError as exc:
        raise CallTargetUnavailableHTTPError from exc
    with _catalog_errors():
        card = application_services().call_target_catalog.card(context, parent_agent_id=parent_agent_id, target=target)
    return dump_response(CallTargetCardResponse, asdict(card))


@console_ns.route("/agent/<uuid:agent_id>/composer/call-agents")
class AgentCallTargetListApi(Resource):
    @console_ns.doc(params=query_params_from_model(CallTargetListQuery))
    @console_ns.response(HTTPStatus.OK, "Selectable Call Agents", console_ns.models[CallTargetListResponse.__name__])
    @error_responses(CallTargetReadHTTPError)
    @console_account_admission(
        allowed_roles=_COMPOSER_EDIT_ROLES,
        rbac_checks=[RBACCheck(RBACPermission.AGENT_EDIT, AgentId())],
    )
    @model_validate(CallTargetListQuery)
    def get(self, req_data: CallTargetListQuery, context: RequestContext, agent_id: UUID) -> dict[str, object]:
        """List targets for an owned Agent App configuration."""
        parent_id, _ = _app_source(context, agent_id)
        return _list_candidates(context, req_data, parent_id)


@console_ns.route("/agent/<uuid:agent_id>/composer/call-agents/references")
class AgentCallTargetReferencesApi(Resource):
    @console_ns.response(
        HTTPStatus.OK, "Saved Call Agent references", console_ns.models[CallTargetReferencesResponse.__name__]
    )
    @console_account_admission(
        allowed_roles=_COMPOSER_EDIT_ROLES,
        rbac_checks=[RBACCheck(RBACPermission.AGENT_EDIT, AgentId())],
    )
    def get(self, context: RequestContext, agent_id: UUID) -> dict[str, object]:
        """Check the saved references independently of the candidate list."""
        parent_id, references = _app_source(context, agent_id)
        return _read_references(context, parent_id, references)


@console_ns.route("/agent/<uuid:agent_id>/composer/call-agents/<string:kind>/<uuid:target_id>/card")
class AgentCallTargetCardApi(Resource):
    @console_ns.response(HTTPStatus.OK, "Call Agent Card", console_ns.models[CallTargetCardResponse.__name__])
    @error_responses(CallTargetUnavailableHTTPError, CallTargetReadHTTPError)
    @console_account_admission(
        allowed_roles=_COMPOSER_EDIT_ROLES,
        rbac_checks=[RBACCheck(RBACPermission.AGENT_EDIT, AgentId())],
    )
    def get(self, context: RequestContext, agent_id: UUID, kind: str, target_id: UUID) -> dict[str, object]:
        """Read an available candidate's Card and independent edit capability."""
        parent_id, _ = _app_source(context, agent_id)
        return _read_card(context, parent_id, kind, target_id)


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/nodes/<string:node_id>/agent-composer/call-agents")
class WorkflowCallTargetListApi(Resource):
    @console_ns.doc(params=query_params_from_model(CallTargetListQuery))
    @console_ns.response(HTTPStatus.OK, "Selectable Call Agents", console_ns.models[CallTargetListResponse.__name__])
    @error_responses(CallTargetReadHTTPError)
    @console_account_admission(
        allowed_roles=_COMPOSER_EDIT_ROLES,
        rbac_checks=[RBACCheck(RBACPermission.APP_EDIT, PlainApp())],
    )
    @model_validate(CallTargetListQuery)
    def get(
        self, req_data: CallTargetListQuery, context: RequestContext, app_id: UUID, node_id: str
    ) -> dict[str, object]:
        """List targets for an owned Workflow Agent node."""
        parent_id, _ = _workflow_source(context, app_id, node_id)
        return _list_candidates(context, req_data, parent_id)


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/nodes/<string:node_id>/agent-composer/call-agents/references")
class WorkflowCallTargetReferencesApi(Resource):
    @console_ns.response(
        HTTPStatus.OK, "Saved Call Agent references", console_ns.models[CallTargetReferencesResponse.__name__]
    )
    @console_account_admission(
        allowed_roles=_COMPOSER_EDIT_ROLES,
        rbac_checks=[RBACCheck(RBACPermission.APP_EDIT, PlainApp())],
    )
    def get(self, context: RequestContext, app_id: UUID, node_id: str) -> dict[str, object]:
        """Check the node's effective saved references exactly."""
        parent_id, references = _workflow_source(context, app_id, node_id)
        return _read_references(context, parent_id, references)


@console_ns.route(
    "/apps/<uuid:app_id>/workflows/draft/nodes/<string:node_id>/agent-composer/call-agents/<string:kind>/<uuid:target_id>/card"
)
class WorkflowCallTargetCardApi(Resource):
    @console_ns.response(HTTPStatus.OK, "Call Agent Card", console_ns.models[CallTargetCardResponse.__name__])
    @error_responses(CallTargetUnavailableHTTPError, CallTargetReadHTTPError)
    @console_account_admission(
        allowed_roles=_COMPOSER_EDIT_ROLES,
        rbac_checks=[RBACCheck(RBACPermission.APP_EDIT, PlainApp())],
    )
    def get(self, context: RequestContext, app_id: UUID, node_id: str, kind: str, target_id: UUID) -> dict[str, object]:
        """Read a safe version Card for the node's admitted target."""
        parent_id, _ = _workflow_source(context, app_id, node_id)
        return _read_card(context, parent_id, kind, target_id)
