from __future__ import annotations

from http import HTTPStatus

from flask_restx import Resource

from constants.personal_access_token import PersonalAccessTokenPolicy
from controllers.openapi import openapi_ns
from controllers.openapi._contract import Example, Kind, endpoint, op_of
from controllers.openapi._models import (
    DslIssueRow,
    Hint,
    ReleaseCheckName,
    ReleaseCheckResponse,
    ReleaseCheckRow,
    ReleaseState,
)
from controllers.openapi.app_dsl import AppDslExportApi
from controllers.openapi.app_run import draft_test_hint
from controllers.openapi.app_workflow import VERSION_READ_GUARDS, require_draft
from controllers.openapi.auth.context import Context
from extensions.ext_application_services import application_services
from factories import variable_factory
from graphon.enums import WorkflowExecutionStatus
from models import AppMode, WorkflowRunTriggeredFrom
from models.workflow import WorkflowRun
from services.workflow.contracts import WorkflowOwner, WorkflowRecord
from services.workflow.graph_check import check_graph, credential_check
from services.workflow.graph_diff import WorkflowSnapshot, diff_workflows, same_graph


def _snapshot(workflow: WorkflowRecord) -> WorkflowSnapshot:
    return WorkflowSnapshot(
        graph=workflow.graph,
        features=workflow.features,
        environment_variable_names=frozenset(v.name for v in workflow.environment_variables),
    )


def passed_on_draft(run: WorkflowRun | None, draft: WorkflowRecord) -> bool:
    """The run passed on this draft. A run keeps only its graph, so a draft saved after the run started
    (environment variables, conversation variables, features) counts as untested."""
    return (
        run is not None
        and run.status == WorkflowExecutionStatus.SUCCEEDED
        and same_graph(run.graph_dict, draft.graph)
        and draft.updated_at <= run.created_at
    )


@openapi_ns.route("/apps/<string:app_id>/release:check")
class ReleaseCheckApi(Resource):
    @endpoint(
        op="check.console_app.release",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="Is the draft ready to publish: draft valid, last test passed on this draft, and what changed",
        examples=(Example(title="Before publishing", input={"app_id": "<app_id>"}),),
        requirements=VERSION_READ_GUARDS,
        returns=(HTTPStatus.OK, ReleaseCheckResponse, "Release check"),
    )
    def get(self, ctx: Context, app_id: str):
        draft = require_draft(ctx)
        mode = AppMode(ctx.app.mode)
        environment = {
            variable.name: variable
            for variable in (
                variable_factory.build_environment_variable_from_mapping(value)
                for value in application_services().console_workflow_variables.environment(
                    ctx.request_context, WorkflowOwner(ctx.app.id)
                )
            )
        }
        issues = check_graph(
            draft.graph,
            mode=mode,
            resources=credential_check(ctx.workspace.id, environment, application_services().credential_queries),
        )
        runs = (
            application_services()
            .workflow_runs.get_paginate_workflow_runs(
                ctx.request_context,
                app_id=ctx.app.id,
                args={"limit": 1},
                triggered_from=WorkflowRunTriggeredFrom.DEBUGGING,
            )
            .data
        )
        tested = passed_on_draft(runs[0] if runs else None, draft)
        published = application_services().console_workflows.published(ctx.request_context, ctx.app.id)
        diff = diff_workflows(_snapshot(published) if published else None, _snapshot(draft))
        checks = [
            ReleaseCheckRow(
                name=ReleaseCheckName.DRAFT_VALID,
                passed=not issues,
                detail=f"{len(issues)} issue(s)" if issues else "No issues",
            ),
            ReleaseCheckRow(
                name=ReleaseCheckName.TESTED,
                passed=tested,
                detail="The last draft test passed on this draft"
                if tested
                else "No passing draft test on the current draft",
            ),
        ]
        hints = []
        if issues:
            hints.append(
                Hint(
                    summary="Export the draft, fix each issue by its loc, then check and import",
                    op=op_of(AppDslExportApi.get),
                    input={"app_id": ctx.app.id},
                )
            )
        if not tested:
            hints.append(draft_test_hint(mode, app_id=ctx.app.id, summary="Run the draft on the acceptance cases"))
        return ReleaseCheckResponse(
            ready=all(c.passed for c in checks),
            checks=checks,
            issues=[DslIssueRow.of(i) for i in issues],
            state=ReleaseState(service_api_enabled=ctx.app.enable_api, webapp_enabled=ctx.app.enable_site),
            changes=diff,
            hints=hints,
        )
