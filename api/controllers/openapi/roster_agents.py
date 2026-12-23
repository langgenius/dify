"""Standalone Agents: create, list, look at and publish them. Their settings are edited as a folder."""

from __future__ import annotations

from http import HTTPStatus

from flask_restx import Resource

from constants.oauth_bearer import Scope
from constants.personal_access_token import PersonalAccessTokenPolicy
from controllers.common.errors import PaidPlanRequiredError
from controllers.common.fields import Parameters
from controllers.common.rbac import RBACPermission
from controllers.openapi import openapi_ns
from controllers.openapi._contract import Effect, Example, Kind, endpoint, op_of
from controllers.openapi._errors import VersionNotFound, require_uuid
from controllers.openapi._input_schema import build_input_schema
from controllers.openapi._models import (
    CreatedRosterAgentResponse,
    CreateRosterAgentPayload,
    Hint,
    PageQuery,
    PublishRosterAgentPayload,
    PublishRosterAgentResponse,
    RestoredRosterAgentResponse,
    RosterAgentDescribeResponse,
    RosterAgentListQuery,
    RosterAgentListResponse,
    RosterAgentRow,
    RosterAgentVersionListResponse,
    RosterAgentVersionRow,
)
from controllers.openapi.app_info import AgentServiceApiApi
from controllers.openapi.app_run import draft_test_hint, published_run_hint
from controllers.openapi.auth.requirements import (
    EDITOR_ROLES,
    CheckScope,
    CheckSubject,
    CheckWorkspaceMember,
    roster_agent_guards,
    workspace_write_guards,
)
from controllers.openapi.auth.subjects import AccountSubject
from controllers.openapi.roster_agent_package import RosterAgentPackageExportApi
from extensions.ext_application_services import application_services
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from models.model import AppMode
from services.agent.agent_app_contracts import AgentAppNameConflictError, AgentAppNotFoundError
from services.agent.app_composer_store import (
    AgentComposerAgentMissingError,
    AgentComposerSnapshotMissingError,
    AgentPublicationChangedError,
    AgentPublicationHomeUnavailableError,
    AgentPublicationKind,
    AgentPublicationModelMissingError,
)
from services.agent.errors import (
    AgentModelNotConfiguredError,
    AgentNameConflictError,
    AgentNotFoundError,
    AgentVersionConflictError,
    AgentVersionNotFoundError,
    InvalidComposerConfigError,
)
from services.agent.roster_directory import RosterAgentQuery, RosterAgentSummary
from services.agent.version_store import (
    AgentVersionPlanRequiredError,
    AgentVersionUnavailableError,
    VersionAgentNotFoundError,
)
from services.entities.app_entities import CreateAppParams
from services.feature_service import FeatureService


def _roster_agent(ctx: RequestContext, app_id: str) -> RosterAgentSummary:
    try:
        return application_services().agent_apps.directory.get(ctx, app_id)
    except AgentAppNotFoundError as exc:
        raise AgentNotFoundError() from exc


def _run_hint(app_id: str) -> Hint:
    return published_run_hint(AppMode.AGENT, app_id=app_id, summary="Run the published version")


def _export_hint(app_id: str) -> Hint:
    return Hint(
        summary="Get the draft as a folder to edit",
        op=op_of(RosterAgentPackageExportApi.get),
        input={"app_id": app_id},
    )


def _next_step(agent: RosterAgentSummary) -> Hint:
    """What gets this Agent running from where it is now."""
    if not agent.published and FeatureService.is_agent_preview_enabled():
        return draft_test_hint(AppMode.AGENT, app_id=agent.app_id, summary="Test the draft")
    if not agent.published:
        return Hint(
            summary="Publish the draft, which running it needs",
            op=op_of(RosterAgentPublishApi.post),
            input={"app_id": agent.app_id},
        )
    if not agent.service_api_enabled:
        return Hint(
            summary="Switch its API on, which running it needs",
            op=op_of(AgentServiceApiApi.patch),
            input={"app_id": agent.app_id, "enabled": True},
        )
    return _run_hint(agent.app_id)


@openapi_ns.route("/workspaces/<string:workspace_id>/agents")
class RosterAgentsApi(Resource):
    @endpoint(
        context="workspace",
        op="get.roster_agent",
        pat_policy=PersonalAccessTokenPolicy.RESOURCE_DISCOVERY,
        kind=Kind.LIST,
        summary="List the standalone Agents you can see in a workspace, published or not",
        examples=(
            Example(title="Find Agents by name", input={"name": "support"}),
            Example(title="Only the ones that can be run", input={"published": True}),
        ),
        requirements=(
            CheckSubject(allowed=(AccountSubject,)),
            CheckScope(Scope.APPS_READ),
            CheckWorkspaceMember(),
        ),
        query=RosterAgentListQuery,
        returns=(HTTPStatus.OK, RosterAgentListResponse, "Agent list"),
    )
    def get(self, ctx: RequestContext, workspace_id: str, *, query: RosterAgentListQuery):
        result = application_services().agent_apps.directory.list_agents(
            ctx, RosterAgentQuery(page=query.page, limit=query.limit, name=query.name, published=query.published)
        )
        return RosterAgentListResponse.build(
            page=result.page,
            limit=result.per_page,
            total=result.total,
            items=[RosterAgentRow.model_validate(agent) for agent in result.items],
        )

    @endpoint(
        context="workspace",
        op="create.roster_agent",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="Create a standalone Agent with the workspace's default model; export it as a folder to build it",
        examples=(Example(title="Create an Agent", input={"name": "Market watch", "role": "Analyst"}),),
        requirements=workspace_write_guards(RBACPermission.AGENT_CREATE, roles=EDITOR_ROLES),
        body=CreateRosterAgentPayload,
        returns=(HTTPStatus.CREATED, CreatedRosterAgentResponse, "Created"),
    )
    def post(self, ctx: RequestContext, workspace_id: str, *, body: CreateRosterAgentPayload):
        params = CreateAppParams(
            mode=AppMode.AGENT.value,
            agent_role=(body.role or "").strip(),
            **body.model_dump(exclude={"role"}, exclude_none=True),
        )
        try:
            app = application_services().agent_apps.collection.create(ctx, params).app
        except AgentAppNameConflictError as exc:
            raise AgentNameConflictError() from exc
        return (
            CreatedRosterAgentResponse(app_id=app.id, name=app.name, hints=[_export_hint(app.id)]),
            HTTPStatus.CREATED,
        )


@openapi_ns.route("/apps/<string:app_id>/agent")
class RosterAgentDescribeApi(Resource):
    @endpoint(
        context="workspace",
        op="describe.roster_agent",
        pat_policy=PersonalAccessTokenPolicy.RESOURCE_CALLS,
        kind=Kind.OBJECT,
        summary="Look at one standalone Agent: whether it is published, and the inputs a run takes",
        examples=(Example(title="Describe an Agent", input={"app_id": "<app_id>"}),),
        requirements=roster_agent_guards(RBACPermission.AGENT_PREVIEW, scope=Scope.APPS_READ, roles=None),
        returns=(HTTPStatus.OK, RosterAgentDescribeResponse, "Agent description"),
    )
    def get(self, ctx: RequestContext, app_id: str):
        agent = _roster_agent(ctx, app_id)
        response = RosterAgentDescribeResponse(
            info=RosterAgentRow.model_validate(agent), hints=[_next_step(agent), _export_hint(agent.app_id)]
        )
        if agent.published:
            parameters = application_services().app_definitions.get_public_parameters(agent.app_id)
            response.parameters = dump_response(Parameters, parameters)
            response.input_schema = build_input_schema(AppMode.AGENT, parameters["user_input_form"])
        return response


@openapi_ns.route("/apps/<string:app_id>/agent:publish")
class RosterAgentPublishApi(Resource):
    """Publish the draft as a new version, which running it and workflows that use it then take.

    Refuses an unfinished Agent, such as one without a model; checking its folder lists every reason. The first
    publication also switches the web page and the API on.
    """

    @endpoint(
        context="workspace",
        op="publish.roster_agent",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        effect=Effect.WRITE,
        summary="Publish a standalone Agent's draft; the first time also switches its web page and API on",
        examples=(
            Example(title="Publish the draft", input={"app_id": "<app_id>"}),
            Example(title="Publish with a note", input={"app_id": "<app_id>", "version_note": "Shorter answers"}),
        ),
        requirements=roster_agent_guards(
            RBACPermission.AGENT_RELEASE_AND_VERSION, scope=Scope.WORKSPACE_WRITE, roles=EDITOR_ROLES
        ),
        body=PublishRosterAgentPayload,
        returns=(HTTPStatus.OK, PublishRosterAgentResponse, "Published"),
    )
    def post(self, ctx: RequestContext, app_id: str, *, body: PublishRosterAgentPayload):
        agent = _roster_agent(ctx, app_id)
        try:
            published = application_services().agent_apps.composer.publish(ctx, agent.agent_id, body.version_note)
        except AgentComposerAgentMissingError as exc:
            raise AgentNotFoundError() from exc
        except AgentComposerSnapshotMissingError as exc:
            raise AgentVersionNotFoundError() from exc
        except AgentPublicationModelMissingError as exc:
            raise AgentModelNotConfiguredError() from exc
        except AgentPublicationChangedError as exc:
            raise AgentVersionConflictError() from exc
        except AgentPublicationHomeUnavailableError as exc:
            raise InvalidComposerConfigError("The Agent draft Home snapshot is unavailable.") from exc
        return PublishRosterAgentResponse(
            version_id=published.active_config_snapshot_id,
            version=published.active_config_snapshot.version,
            first_publication=published.publication_kind is AgentPublicationKind.FIRST,
            hints=[_run_hint(agent.app_id)],
        )


@openapi_ns.route("/apps/<string:app_id>/agent/versions")
class RosterAgentVersionsApi(Resource):
    @endpoint(
        context="workspace",
        op="get.roster_agent.version",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.LIST,
        summary="Published versions of a standalone Agent, newest first",
        examples=(Example(title="Latest versions", input={"app_id": "<app_id>"}),),
        requirements=roster_agent_guards(RBACPermission.AGENT_RELEASE_AND_VERSION, scope=Scope.APPS_READ, roles=None),
        query=PageQuery,
        returns=(HTTPStatus.OK, RosterAgentVersionListResponse, "Versions"),
    )
    def get(self, ctx: RequestContext, app_id: str, *, query: PageQuery):
        agent = _roster_agent(ctx, app_id)
        try:
            versions = application_services().agent_versions.list_versions(ctx, agent.agent_id)
        except VersionAgentNotFoundError as exc:
            raise AgentNotFoundError() from exc
        rows = [RosterAgentVersionRow.model_validate(version) for version in versions]
        return RosterAgentVersionListResponse.page_of(rows, query=query)


@openapi_ns.route("/apps/<string:app_id>/agent/versions/<string:version_id>:restore")
class RosterAgentVersionRestoreApi(Resource):
    @error_responses(PaidPlanRequiredError)
    @endpoint(
        context="workspace",
        op="restore.roster_agent.version",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        effect=Effect.DESTRUCTIVE,
        summary="Copy a published standalone Agent version into its draft, all but shared skills; publish to go live",
        examples=(
            Example(title="Restore an older version", input={"app_id": "<app_id>", "version_id": "<version_id>"}),
        ),
        requirements=roster_agent_guards(
            RBACPermission.AGENT_RELEASE_AND_VERSION, scope=Scope.WORKSPACE_WRITE, roles=EDITOR_ROLES
        ),
        returns=(HTTPStatus.OK, RestoredRosterAgentResponse, "Restored into the draft"),
    )
    def post(self, ctx: RequestContext, app_id: str, version_id: str):
        version_id = require_uuid(version_id, not_found=VersionNotFound)
        agent = _roster_agent(ctx, app_id)
        try:
            restored = application_services().agent_versions.restore_version(ctx, agent.agent_id, version_id)
        except VersionAgentNotFoundError as exc:
            raise AgentNotFoundError() from exc
        except AgentVersionUnavailableError as exc:
            raise VersionNotFound() from exc
        except AgentVersionPlanRequiredError as exc:
            raise PaidPlanRequiredError() from exc
        return RestoredRosterAgentResponse(version_id=restored.restored_version_id)
