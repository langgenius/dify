"""Which connected account a step of a draft uses. A folder never chooses one, so this is its own act.

Both operations save the draft the way the canvas does, and take only an account the caller sees listed for the
step's own provider.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any, Final

from flask_restx import Resource
from werkzeug.exceptions import BadRequest

from constants.oauth_bearer import Scope
from constants.personal_access_token import PersonalAccessTokenPolicy
from constants.trigger import TRIGGER_PLUGIN_NODE_TYPE
from controllers.common.rbac import RBACCheck, RBACPermission, Workspace
from controllers.openapi import openapi_ns
from controllers.openapi._contract import Example, Kind, endpoint
from controllers.openapi._errors import DraftChanged, NodeNotFound
from controllers.openapi._models import StepAccountResponse, StepCredentialPayload, StepSubscriptionPayload
from controllers.openapi.app_workflow import require_draft
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.requirements import EDITOR_ROLES, CheckRBACPermission, account_app_guards
from controllers.openapi.tool_providers import visible_credential
from controllers.openapi.trigger_providers import find_subscription
from graphon.enums import BuiltinNodeTypes
from models import AppMode
from models.workflow import Workflow
from services.errors.app import WorkflowHashNotEqualError
from services.workflow.graph_check import GRAPH_MODES, shape_issues
from services.workflow.step_accounts import with_account
from services.workflow.tool_credentials import ToolCredentialSource
from services.workflow_service import WorkflowService

_CREDENTIAL_GUARDS: Final = account_app_guards(
    RBACPermission.APP_VIEW_LAYOUT, scope=Scope.WORKSPACE_WRITE, roles=EDITOR_ROLES, modes=GRAPH_MODES
)
# Seeing which subscriptions there are takes this right too, in the console as here.
_SUBSCRIPTION_GUARDS: Final = (
    *account_app_guards(
        RBACPermission.APP_VIEW_LAYOUT, scope=Scope.WORKSPACE_WRITE, roles=EDITOR_ROLES, modes=(AppMode.WORKFLOW,)
    ),
    CheckRBACPermission(RBACCheck(RBACPermission.PLUGIN_PREFERENCES, Workspace())),
)


def _step(draft: Workflow, node_id: str, *, step_type: str, wanted: str) -> dict[str, Any]:
    if issues := shape_issues(draft.graph_dict):
        raise BadRequest(issues[0].message)
    data = next((node["data"] for node in draft.graph_dict["nodes"] if node["id"] == node_id), None)
    if data is None:
        raise NodeNotFound()
    if data.get("type") != step_type:
        raise BadRequest(f"Step {node_id!r} is not a {wanted} step")
    return data


def _save(ctx: Context, draft: Workflow, node_id: str, data: dict[str, Any]) -> None:
    graph = draft.graph_dict
    nodes = [{**node, "data": data} if node["id"] == node_id else node for node in graph["nodes"]]
    try:
        WorkflowService().sync_draft_workflow(
            app_model=ctx.app,
            graph={**graph, "nodes": nodes},
            features={},
            unique_hash=draft.unique_hash,
            account=ctx.account,
            environment_variables=[],
            conversation_variables=[],
            session=ctx.session,
            graph_only=True,
            # An Agent step's task may be newer in its binding than in this graph.
            sync_agent_bindings=False,
        )
    except WorkflowHashNotEqualError as error:
        raise DraftChanged() from error
    except ValueError as error:
        raise BadRequest(str(error)) from error


@openapi_ns.route("/apps/<string:app_id>/nodes/<string:node_id>/credential")
class StepCredentialApi(Resource):
    @endpoint(
        op="set.console_app.credential",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="Choose which saved credential a tool step of the draft uses",
        examples=(
            Example(
                title="Use one credential",
                input={"app_id": "<app_id>", "node_id": "<step id>", "credential_id": "<credential_id>"},
            ),
            Example(
                title="Use the workspace's default again",
                input={"app_id": "<app_id>", "node_id": "<step id>", "credential_id": None},
            ),
        ),
        requirements=_CREDENTIAL_GUARDS,
        body=StepCredentialPayload,
        returns=(HTTPStatus.OK, StepAccountResponse, "The step's account"),
    )
    def put(self, ctx: Context, app_id: str, node_id: str, *, body: StepCredentialPayload):
        draft = require_draft(ctx)
        data = _step(draft, node_id, step_type=BuiltinNodeTypes.TOOL, wanted="tool")
        if data.get("credential_source", ToolCredentialSource.WORKSPACE) != ToolCredentialSource.WORKSPACE:
            raise BadRequest(f"Step {node_id!r} runs with each user's own account, so none can be chosen for it")
        chosen = None
        if body.credential_id is not None:
            chosen = visible_credential(ctx, str(data.get("provider_id")), body.credential_id)
        _save(ctx, draft, node_id, with_account(data, body.credential_id))
        return StepAccountResponse(node_id=node_id, account=chosen.name if chosen else None)


@openapi_ns.route("/apps/<string:app_id>/nodes/<string:node_id>/subscription")
class StepSubscriptionApi(Resource):
    @endpoint(
        op="set.console_app.subscription",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="Choose which subscription a plugin trigger step of the draft listens to",
        examples=(
            Example(
                title="Use one subscription",
                input={"app_id": "<app_id>", "node_id": "<step id>", "subscription_id": "<subscription_id>"},
            ),
        ),
        requirements=_SUBSCRIPTION_GUARDS,
        body=StepSubscriptionPayload,
        returns=(HTTPStatus.OK, StepAccountResponse, "The step's subscription"),
    )
    def put(self, ctx: Context, app_id: str, node_id: str, *, body: StepSubscriptionPayload):
        draft = require_draft(ctx)
        data = _step(draft, node_id, step_type=TRIGGER_PLUGIN_NODE_TYPE, wanted="plugin trigger")
        chosen = find_subscription(ctx, str(data.get("provider_id")), body.subscription_id)
        _save(ctx, draft, node_id, with_account(data, body.subscription_id))
        return StepAccountResponse(node_id=node_id, account=chosen.name)
