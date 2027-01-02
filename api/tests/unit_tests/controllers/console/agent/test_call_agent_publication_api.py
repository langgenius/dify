"""Check the public shapes for publication errors and Workflow findings."""

import json
from http import HTTPStatus
from uuid import uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from controllers.console.agent import call_agent_checklist
from core.rbac import RBACPermission
from machinery.context import RequestContext
from models.account import TenantAccountJoin, TenantAccountRole
from models.agent import (
    Agent,
    AgentConfigSnapshot,
    AgentScope,
    AgentSource,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import AgentSoulConfig, WorkflowNodeJobConfig
from models.model import App
from models.workflow import Workflow
from services.agent_call_publication import PublicationCheckResult
from tests.helpers.unit.config_override import config_overrides_context
from tests.unit_tests.controllers.console.agent import test_api_access as api_access_tests
from tests.unit_tests.controllers.console.agent.test_api_access import ComposerBackends, Harness, NodeComposerTarget
from tests.unit_tests.repositories.agent import test_agent_app_call_publication as publication_tests
from tests.unit_tests.repositories.agent.test_agent_app_call_publication import PublicationState

harness = api_access_tests.harness
node_composer_target = api_access_tests.node_composer_target
composer_backends = api_access_tests.composer_backends
publication = publication_tests.publication


def test_direct_app_publish_error_exposes_only_safe_findings(publication: PublicationState) -> None:
    missing = str(uuid4())
    soul = publication_tests._soul(
        call_agents=[{"agent_id": missing, "kind": "dify"}],
        prompt={"system_prompt": "PRIVATE_PROMPT_VALUE"},
    )
    publication.set_draft(soul)

    response = publication.harness.client.post(
        f"/console/api/agent/{publication.agent_id}/publish", headers=publication.harness.headers, json={}
    )

    assert response.status_code == HTTPStatus.BAD_REQUEST, response.get_json()
    assert "PRIVATE_PROMPT_VALUE" not in response.get_data(as_text=True)
    details = response.get_json()["details"]
    assert details["status"] == "invalid"
    assert details["retryable"] is False
    [finding] = details["findings"]
    assert finding["reason"] == "deleted"
    assert finding["reference"]["id"] == missing
    assert finding["fix"]["kind"] == "agent_config"
    assert finding["fix"]["agent_id"] == publication.agent_id
    publication.assert_unchanged(soul)


def test_direct_app_publish_reports_incomplete_authoritative_read(publication: PublicationState) -> None:
    soul = publication_tests._soul(call_agents=[{"agent_id": str(uuid4()), "kind": "dify"}])
    publication.set_draft(soul)

    def fail_catalog(_connection: object, _cursor: object, statement: str, *_args: object) -> None:
        if "FROM agents" in statement and "agents.id IN" in statement:
            raise OperationalError(statement, None, RuntimeError("private database fault"))

    engine = publication.harness.sessions.kw["bind"]
    event.listen(engine, "before_cursor_execute", fail_catalog)
    try:
        response = publication.harness.client.post(
            f"/console/api/agent/{publication.agent_id}/publish", headers=publication.harness.headers, json={}
        )
    finally:
        event.remove(engine, "before_cursor_execute", fail_catalog)

    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE, response.get_json()
    assert "private database fault" not in response.get_data(as_text=True)
    details = response.get_json()["details"]
    assert details["status"] == "incomplete"
    assert details["reason"] == "check_incomplete"
    assert details["retryable"] is True
    [finding] = details["findings"]
    assert finding["reason"] == "check_incomplete"
    assert finding["fix"]["kind"] == "retry"
    publication.assert_unchanged(soul)


@pytest.fixture
def invalid_inline_reference(harness: Harness, node_composer_target: NodeComposerTarget) -> tuple[str, str]:
    missing = str(uuid4())
    parent = str(uuid4())
    with harness.sessions.begin() as session:
        workflow = session.get_one(Workflow, node_composer_target.workflow_id)
        workflow.graph = json.dumps(
            {
                "nodes": [
                    {
                        "id": "node-1",
                        "data": {
                            "type": "agent",
                            "version": "2",
                            "agent_node_kind": "dify_agent",
                            "title": "Owned inline node",
                        },
                    }
                ],
                "edges": [],
            }
        )
        config = AgentSoulConfig.model_validate({"call_agents": [{"agent_id": missing, "kind": "external"}]})
        snapshot = AgentConfigSnapshot(tenant_id=harness.tenant_id, agent_id=parent, version=1, config_snapshot=config)
        session.add(snapshot)
        session.flush()
        session.add_all(
            [
                Agent(
                    id=parent,
                    tenant_id=harness.tenant_id,
                    app_id=workflow.app_id,
                    name="Inline source",
                    scope=AgentScope.WORKFLOW_ONLY,
                    source=AgentSource.WORKFLOW,
                    workflow_id=workflow.id,
                    workflow_node_id="node-1",
                    active_config_snapshot_id=snapshot.id,
                ),
                WorkflowAgentNodeBinding(
                    tenant_id=harness.tenant_id,
                    app_id=workflow.app_id,
                    workflow_id=workflow.id,
                    workflow_version=Workflow.VERSION_DRAFT,
                    node_id="node-1",
                    binding_type=WorkflowAgentBindingType.INLINE_AGENT,
                    agent_id=parent,
                    current_snapshot_id=snapshot.id,
                    node_job_config=WorkflowNodeJobConfig(),
                ),
            ]
        )

    return parent, missing


@pytest.mark.parametrize("node_composer_target", ["workflow"], indirect=True)
def test_workflow_checklist_reports_inline_fix_location(
    harness: Harness, node_composer_target: NodeComposerTarget, invalid_inline_reference: tuple[str, str]
) -> None:
    parent, missing = invalid_inline_reference
    response = harness.client.get(
        f"/console/api/apps/{node_composer_target.app_id}/workflows/draft/call-agent-checklist",
        headers=harness.headers,
    )
    assert response.status_code == HTTPStatus.OK, response.get_json()
    body = response.get_json()
    assert body["status"] == "invalid"
    [finding] = body["findings"]
    assert finding["node_id"] == "node-1"
    assert finding["source_agent_id"] == parent
    assert finding["reference"]["id"] == missing
    assert finding["reason"] == "deleted"
    assert finding["fix"]["kind"] == "workflow_node"
    assert finding["fix"]["node_id"] == "node-1"


@pytest.mark.parametrize("node_composer_target", ["workflow"], indirect=True)
def test_checklist_releases_one_read_session_before_rendering(
    harness: Harness,
    node_composer_target: NodeComposerTarget,
    invalid_inline_reference: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """App admission, draft and references share a session, closed before permission-aware rendering."""
    reads: dict[type, set[Session]] = {}

    def observe(session: Session, instance: object) -> None:
        if isinstance(instance, (App, Workflow, WorkflowAgentNodeBinding, AgentConfigSnapshot)):
            reads.setdefault(type(instance), set()).add(session)

    original = call_agent_checklist.render_call_agent_check

    def render(
        context: RequestContext, report: PublicationCheckResult, *, inline_edit_allowed: bool
    ) -> dict[str, object]:
        [session] = reads[App]
        assert reads[Workflow] == reads[WorkflowAgentNodeBinding] == reads[AgentConfigSnapshot] == {session}
        assert not session.in_transaction()
        assert not session.identity_map
        return original(context, report, inline_edit_allowed=inline_edit_allowed)

    monkeypatch.setattr(call_agent_checklist, "render_call_agent_check", render)
    event.listen(Session, "loaded_as_persistent", observe)
    try:
        response = harness.client.get(
            f"/console/api/apps/{node_composer_target.app_id}/workflows/draft/call-agent-checklist",
            headers=harness.headers,
        )
    finally:
        event.remove(Session, "loaded_as_persistent", observe)

    assert response.status_code == HTTPStatus.OK
    assert response.get_json()["findings"][0]["reference"]["id"] == invalid_inline_reference[1]


@pytest.mark.parametrize("node_composer_target", ["workflow"], indirect=True)
def test_workflow_checklist_denies_member_without_workspace_edit_role(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    with harness.sessions.begin() as session:
        membership = session.scalars(
            select(TenantAccountJoin).where(TenantAccountJoin.account_id == harness.account_id)
        ).one()
        membership.role = TenantAccountRole.NORMAL

    response = harness.client.get(
        f"/console/api/apps/{node_composer_target.app_id}/workflows/draft/call-agent-checklist", headers=harness.headers
    )

    assert response.status_code == HTTPStatus.FORBIDDEN, response.get_json()


@pytest.mark.parametrize("node_composer_target", ["workflow"], indirect=True)
@pytest.mark.parametrize(("can_edit", "fix_kind"), [(False, "contact_maintainer"), (True, "workflow_node")])
def test_workflow_publish_offers_inline_fix_to_rbac_editors(
    harness: Harness,
    node_composer_target: NodeComposerTarget,
    invalid_inline_reference: tuple[str, str],
    composer_backends: ComposerBackends,
    can_edit: bool,
    fix_kind: str,
) -> None:
    composer_backends.allowed_scenes.add(RBACPermission.APP_RELEASE_AND_VERSION)
    if can_edit:
        composer_backends.allowed_scenes.add(RBACPermission.APP_EDIT)

    with config_overrides_context(RBAC_ENABLED=True):
        response = harness.client.post(
            f"/console/api/apps/{node_composer_target.app_id}/workflows/publish", headers=harness.headers, json={}
        )

    assert response.status_code == HTTPStatus.BAD_REQUEST, response.get_json()
    [finding] = response.get_json()["details"]["findings"]
    assert finding["reference"]["id"] == invalid_inline_reference[1]
    assert finding["can_edit"] is can_edit
    assert finding["fix"]["kind"] == fix_kind
