"""Real configuration/policy/PG integration through the trusted Parent runtime adapters.

Console and Service API requests create the actual configurations, actors and
uploads. Calls use application_services().agent_call_parents and .agent_calls.
Backend/conversation/Workflow execution IDs are explicit adapter fixtures:
this probe does not claim tool, worker, downstream execution or file handoff.
The isolated probe controls dispatch, so keep Native workers stopped during it.
"""

from __future__ import annotations

import argparse
import base64
import copy
import json
import os
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import override
from uuid import uuid4

import httpx
from sqlalchemy import delete, func, select

from core.app.apps.agent_app.runtime_request_builder import AgentAppRuntimeBuildContext
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from core.db.session_factory import get_session_maker
from core.workflow.nodes.agent_v2.runtime_request_builder import WorkflowAgentRuntimeBuildContext
from extensions.ext_application_services import application_services
from models.account import Tenant, TenantStatus
from models.agent import Agent, AgentConfigSnapshot, WorkflowAgentNodeBinding
from models.agent_call import AgentCall, AgentCallContext, AgentCallMessage
from models.agent_config_entities import AgentSoulConfig
from models.enums import CreatorUserRole
from models.model import EndUser, UploadFile
from models.workflow import Workflow
from services.agent_calls.contracts import (
    AdmissionDeniedError,
    AdmissionRequest,
    CallStatus,
    ParentScope,
    Target,
    TargetKind,
    TerminalResult,
)
from tests.e2e_tests.agent_composer.candidate_retry_acceptance import require
from tests.e2e_tests.agent_composer.full_config_acceptance import FullConfigAcceptance

_PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9ZlSAAAAAASUVORK5CYII=")


class EmptyVariables:
    """Unused empty variable reader for the internal registration context, not execution."""

    def get(self, selector: Sequence[str], /) -> None:
        return None

    def get_by_prefix(self, prefix: str, /) -> dict[str, object]:
        return {}


def uid() -> str:
    """Generate an explicitly synthetic execution/operation identifier."""
    return str(uuid4())


class RuntimePolicyProbe(FullConfigAcceptance):
    """Exercise the production policy and durable repository without injecting decisions."""

    def __init__(self, *, live_authority_checks: bool = False, **kwargs) -> None:
        super().__init__(**kwargs)
        require(os.environ.get("DIFY_3084_REAL_POLICY") == "1", "Explicit real-policy fixture opt-in is required")
        require(os.environ.get("DB_HOST") == "postgres", "Use only the owned Docker network database")
        require(os.environ.get("DB_DATABASE", "").startswith("callpublication3085_"), "Refusing another database")
        self.sessions = get_session_maker()
        self.calls = application_services().agent_calls
        self.parents = application_services().agent_call_parents
        self.live_authority_checks = live_authority_checks
        self.report.update(
            scope="production internal adapter, configuration/catalog/RBAC/material policy and PostgreSQL",
            observations=[],
            scopes=[],
            fixture_mutations=[],
            live_authority_checks=live_authority_checks,
            limitations=[
                "Execution/conversation/node IDs and unused backend binding fields are trusted-adapter fixtures.",
                "Synthetic started/terminal callbacks enable continuation testing; no child execution is claimed.",
                "External material egress is deliberately refused until a trusted recipient policy exists.",
                "No tool/worker/adapter dispatch, file handoff or Enterprise granular ACL proof is claimed.",
            ],
        )

    def counts(self) -> tuple[int, ...]:
        """Read the full owned database's durable Call/context/message cardinalities."""
        with self.sessions() as session:
            return tuple(
                session.scalar(select(func.count()).select_from(model)) or 0
                for model in (AgentCall, AgentCallContext, AgentCallMessage)
            )

    def denied(self, scope: ParentScope, target: Target, reason: str, materials: tuple[str, ...] = ()) -> None:
        """Use a new operation key and require a denial to create zero durable rows."""
        before = self.counts()
        try:
            self.calls.admit(scope, AdmissionRequest(uid(), target, {"probe": "denied"}, materials))
        except AdmissionDeniedError as exc:
            require(exc.reason == reason, f"Wrong denial reason: expected {reason}, got {exc.reason}")
        else:
            raise AssertionError("Admission unexpectedly allowed a denied target/material")
        require(self.counts() == before, "Denied admission created a Call, context or message")
        self.report["observations"].append(
            {
                "parent_run_id": scope.parent_run_id,
                "kind": "denied_zero_rows",
                "target": asdict(target),
                "reason": reason,
            }
        )

    def queued(self, scope: ParentScope, target: Target, materials: tuple[str, ...] = ()) -> str:
        """Require a durable queued receipt and exact same-key replay without another row."""
        request = AdmissionRequest(uid(), target, {"probe": "accepted"}, materials)
        receipt = self.calls.admit(scope, request)
        value = self.calls.get_call(scope, receipt.call_id)
        require(value.status == CallStatus.QUEUED, "Accepted Call was not queued")
        before = self.counts()
        require(
            self.calls.admit(scope, request) == receipt and self.counts() == before,
            "Same-key replay duplicated admission",
        )
        self.report["observations"].append(
            {
                "parent_run_id": scope.parent_run_id,
                "kind": "queued",
                "call_id": receipt.call_id,
                "target": asdict(target),
                "snapshot_id": value.snapshot_id,
                "context_id": receipt.context_id,
            }
        )
        return receipt.call_id

    def blocked_dispatch(self, scope: ParentScope, call_id: str, reason: str) -> None:
        """Retain the original Call as Not executed without returning a submission permit."""
        before = self.counts()
        require(self.calls.dispatch(scope, call_id) is None, "Blocked dispatch returned a permit")
        value = self.calls.get_call(scope, call_id)
        require(
            value.status == CallStatus.NOT_EXECUTED and value.terminal_reason == reason,
            "Blocked Call lost its durable reason",
        )
        require(self.counts() == before, "Blocked dispatch created another Call/context/message")
        self.report["observations"].append(
            {"parent_run_id": scope.parent_run_id, "kind": "not_executed", "call_id": call_id, "reason": reason}
        )

    def configure(
        self, path: str, variant: str, refs: list[dict], *, temporary: bool = False, variables: list[dict] | None = None
    ) -> dict:
        state = self.request("GET", path)
        soul = copy.deepcopy(state["agent_soul"])
        soul.update(call_agents=refs, allow_temporary_agents=temporary)
        if variables is not None:
            soul["app_variables"] = variables
        return self.full_save(path, variant, state, soul)

    def publish(self, path: str) -> str:
        agent_id = path.split("/")[2]
        return self.request("POST", f"/agent/{agent_id}/publish", payload={})["active_config_snapshot_id"]

    def upload(self, client: httpx.Client, *, actor: str, png: bool = False, user: str | None = None) -> str:
        """Store actual bytes through the ordinary Console or Service API upload endpoint."""
        name, content, media = (
            ("probe.png", _PNG, "image/png") if png else ("probe.txt", b"owned runtime material\n", "text/plain")
        )
        path = "/files/upload"
        response = client.post(
            path, data={"user": user} if user is not None else {}, files={"file": (name, content, media)}
        )
        self.report["requests"].append(
            {
                "actor": actor,
                "method": "POST",
                "path": ("/v1" if user is not None else "") + path,
                "status": response.status_code,
            }
        )
        require(response.status_code == 201, f"{actor} file upload returned {response.status_code}")
        return response.json()["id"]

    def app_uploads(self, agent_id: str) -> dict[str, str]:
        self.request("POST", f"/agent/{agent_id}/api-enable", payload={"enable_api": True})
        key = self.request("POST", f"/agent/{agent_id}/api-keys", payload={}, expected=201)
        with httpx.Client(
            base_url=str(self.client.base_url.copy_with(path="/v1")),
            headers={"Authorization": "Bearer " + key["token"]},
            trust_env=False,
            timeout=30,
        ) as client:
            user = "policy-" + self.run_id
            return {
                "text": self.upload(client, actor="EndUser", user=user),
                "image": self.upload(client, actor="EndUser", png=True, user=user),
                "ungranted": self.upload(client, actor="EndUser", user=user),
                "other_actor": self.upload(client, actor="other-EndUser", user=user + "-other"),
            }

    def register(self, variant: str, source: dict, materials: dict[str, str]) -> ParentScope:
        """Load real saved configuration records, then call the official trusted adapter."""
        with self.sessions() as session:
            agent = session.get(Agent, source["agent_id"])
            snapshot = session.get(AgentConfigSnapshot, source["snapshot_id"])
            require(agent is not None and snapshot is not None, "Saved Parent configuration disappeared")
            if agent is None or snapshot is None:
                raise AssertionError("Missing persisted Parent")
            grants = frozenset({materials["text"], materials["image"]})
            deadline = datetime.now(UTC) + timedelta(minutes=20)
            if variant == "agent_app":
                upload = session.get(UploadFile, materials["text"])
                require(
                    upload is not None and upload.created_by_role == CreatorUserRole.END_USER,
                    "App material did not create a real EndUser",
                )
                if upload is None:
                    raise AssertionError("Missing EndUser upload")
                end_user = session.get(EndUser, upload.created_by)
                require(
                    end_user is not None and end_user.app_id in {agent.app_id, agent.backing_app_id},
                    "EndUser belongs to another App",
                )
                if end_user is None or end_user.app_id is None:
                    raise AssertionError("Missing App-scoped EndUser")
                context = AgentAppRuntimeBuildContext(
                    dify_context=DifyRunContext(
                        tenant_id=agent.tenant_id,
                        app_id=str(end_user.app_id),
                        user_id=str(end_user.id),
                        user_from=UserFrom.END_USER,
                        invoke_from=InvokeFrom.SERVICE_API,
                    ),
                    agent_id=agent.id,
                    agent_config_snapshot_id=snapshot.id,
                    agent_soul=AgentSoulConfig.model_validate(snapshot.config_snapshot_dict),
                    conversation_id=uid(),
                    user_query="Internal policy probe",
                    idempotency_key=uid(),
                    binding_id=uid(),
                    backend_binding_ref="internal-adapter-fixture-not-executed",
                )
                scope = self.parents.register_agent_app(
                    context, backend_run_id=uid(), deadline_at=deadline, granted_upload_ids=grants
                )
            else:
                binding = session.scalar(
                    select(WorkflowAgentNodeBinding).where(
                        WorkflowAgentNodeBinding.app_id == source["app_id"],
                        WorkflowAgentNodeBinding.workflow_version == Workflow.VERSION_DRAFT,
                        WorkflowAgentNodeBinding.node_id == "composer-agent",
                    )
                )
                require(binding is not None, "Actual Workflow node binding disappeared")
                if binding is None:
                    raise AssertionError("Missing Workflow binding")
                context = WorkflowAgentRuntimeBuildContext(
                    dify_context=DifyRunContext(
                        tenant_id=agent.tenant_id,
                        app_id=binding.app_id,
                        user_id=self.report["actors"][1]["id"],
                        user_from=UserFrom.ACCOUNT,
                        invoke_from=InvokeFrom.DEBUGGER,
                    ),
                    workflow_id=binding.workflow_id,
                    workflow_run_id=uid(),
                    node_id=binding.node_id,
                    node_execution_id=uid(),
                    variable_pool=EmptyVariables(),
                    binding=binding,
                    agent=agent,
                    snapshot=snapshot,
                    binding_id=uid(),
                    backend_binding_ref="internal-adapter-fixture-not-executed",
                )
                scope = self.parents.register_workflow(
                    context, backend_run_id=uid(), deadline_at=deadline, granted_upload_ids=grants
                )
            selected = [session.get(UploadFile, identifier) for identifier in grants]
            require(
                all(
                    row is not None and row.tenant_id == scope.tenant_id and str(row.created_by) == scope.principal_id
                    for row in selected
                ),
                "Fixture grants did not originate from the actual execution actor's uploads",
            )
        self.report["scopes"].append(
            {**asdict(scope), "configuration_id": source["snapshot_id"], "trusted_granted_upload_ids": sorted(grants)}
        )
        return scope

    def change_connection(self, external: str, endpoint: str) -> str:
        current = self.request("GET", f"/external-agents/{external}")["connection"]["revision_id"]
        verified = self.request(
            "POST",
            "/external-agents/verify",
            payload={
                "agent_id": external,
                "endpoint": endpoint,
                "auth_type": "none",
                "credential_action": "remove",
                "expected_connection_revision_id": current,
            },
        )
        self.request(
            "PUT",
            f"/external-agents/{external}/connection",
            payload={
                "verification_id": verified["verification_id"],
                "expected_revision_id": current,
                "idempotency_key": uid(),
            },
        )
        return self.request("GET", f"/external-agents/{external}")["connection"]["revision_id"]

    def remove_fixture_upload(self, identifier: str, tenant_id: str) -> None:
        """Explicitly invalidate only this run's actual upload record; never claim a public delete API."""
        with self.sessions.begin() as session:
            row = session.get(UploadFile, identifier)
            require(row is not None and row.tenant_id == tenant_id, "Upload invalidation crossed fixture scope")
            session.execute(delete(UploadFile).where(UploadFile.id == identifier, UploadFile.tenant_id == tenant_id))
        self.report["fixture_mutations"].append(
            {"kind": "delete_owned_upload_metadata", "id": identifier, "blob_retained": True}
        )

    def exercise_surface(
        self,
        variant: str,
        source: dict,
        materials: dict[str, str],
        native: dict,
        text_only: str,
        unconfigured: str,
        external: str,
    ) -> tuple[ParentScope, str]:
        scope = self.register(variant, source, materials)
        nt, et = Target(TargetKind.DIFY, native["agent_id"]), Target(TargetKind.EXTERNAL, external)
        self.denied(scope, Target(TargetKind.DIFY, unconfigured), "target_not_configured")
        self.denied(scope, Target(TargetKind.TEMPORARY, uid()), "temporary_agents_disabled")
        for name in ["ungranted", "other_actor"]:
            self.denied(scope, nt, "material_scope_unavailable", (materials[name],))
        self.denied(scope, Target(TargetKind.DIFY, text_only), "material_media_not_supported", (materials["image"],))
        self.denied(scope, et, "external_material_policy_unavailable", (materials["image"],))
        self.check(f"{variant}:unconfigured_temporary_material_scope_media_and_egress_denials_create_zero_rows")

        current_native = self.request("GET", native["path"])["active_config_snapshot"]["id"]
        call_id = self.queued(scope, nt, (materials["image"],))
        self.configure(native["path"], "agent_app", [], variables=[])
        self.configure(source["path"], variant, [{"kind": "dify", "agent_id": unconfigured}], temporary=True)
        permit = self.calls.dispatch(scope, call_id)
        require(
            permit is not None and permit.snapshot_id == current_native,
            "Dirty target/Parent draft changed the frozen execution authority",
        )
        if permit is None:
            raise AssertionError("Missing native permit")
        self.calls.record_started(scope, call_id, permit.dispatch_token, uid())
        self.calls.finish_call(
            scope,
            call_id,
            permit.dispatch_token,
            TerminalResult(uid(), CallStatus.SUCCEEDED, {"fixture": "continuation-precondition-not-real-child"}),
        )
        queued_before_release = self.queued(scope, nt)
        require(
            self.calls.get_call(scope, queued_before_release).snapshot_id is None, "Fresh Native pinned at admission"
        )
        self.configure(native["path"], "agent_app", [], variables=[{"name": "material", "type": "file"}])
        latest = self.publish(native["path"])
        fresh_permit = self.calls.dispatch(scope, queued_before_release)
        require(
            fresh_permit is not None and fresh_permit.snapshot_id == latest,
            "Fresh Native did not resolve the current publication at dispatch",
        )
        fresh = self.queued(scope, nt)
        dispatched = self.calls.dispatch(scope, fresh)
        require(
            dispatched is not None and dispatched.snapshot_id == latest,
            "Fresh Native did not keep the exact dispatch-time publication",
        )
        continued = self.calls.admit(scope, AdmissionRequest(uid(), nt, {}, previous_call_id=call_id))
        continuation = self.calls.dispatch(scope, continued.call_id)
        require(
            continuation is not None and continuation.snapshot_id == current_native,
            "Continuation lost its original native pin",
        )
        self.denied(scope, Target(TargetKind.DIFY, unconfigured), "target_not_configured")
        self.check(f"{variant}:fresh_dispatch_uses_current_release_and_continuation_keeps_original_version")

        queued_external = self.queued(scope, et)
        require(
            self.calls.get_call(scope, queued_external).snapshot_id is None,
            "Fresh External admission pinned a stale preflight",
        )
        connection = self.change_connection(external, self.fixture_urls[1])
        external_permit = self.calls.dispatch(scope, queued_external)
        require(
            external_permit is not None and external_permit.snapshot_id == connection,
            "First External dispatch did not pin current connection",
        )
        require(
            external_permit is not None
            and external_permit.context_id is not None
            and self.calls.get_call(scope, queued_external).context_id == external_permit.context_id,
            "External dispatch did not retain its dedicated local branch",
        )
        self.change_connection(external, self.fixture_urls[0])
        require(
            self.calls.dispatch(scope, queued_external) is None
            and self.calls.get_call(scope, queued_external).snapshot_id == connection,
            "A pinned External replay changed identity or issued a second permit",
        )
        queued_disabled = self.queued(scope, et)
        try:
            self.request("PUT", f"/external-agents/{external}/enabled", payload={"enabled": False})
            self.blocked_dispatch(scope, queued_disabled, "disabled")
            self.denied(scope, et, "disabled")
        finally:
            self.request("PUT", f"/external-agents/{external}/enabled", payload={"enabled": True})
        self.check(f"{variant}:External_live_dispatch_pin_replay_and_post_queue_disable_keep_original_Call")

        enabled = self.configure(source["path"], variant, self.refs, temporary=True)
        source2 = {
            **source,
            "snapshot_id": self.publish(source["path"])
            if variant == "agent_app"
            else enabled["binding"]["current_snapshot_id"],
        }
        scope2 = self.register(variant, source2, materials)
        self.denied(scope, Target(TargetKind.TEMPORARY, uid()), "temporary_agents_disabled")
        temporary = self.queued(scope2, Target(TargetKind.TEMPORARY, uid()), (materials["image"],))
        require(
            self.calls.dispatch(scope2, temporary) is not None,
            "Enabled temporary grant did not permit safe material admission",
        )
        material_call = self.queued(scope, nt, (materials["text"],))
        self.remove_fixture_upload(materials["text"], scope.tenant_id)
        self.blocked_dispatch(scope, material_call, "material_not_available")
        self.denied(scope, nt, "material_not_available", (materials["text"],))
        self.check(f"{variant}:temporary_switch_is_frozen_per_run_and_deleted_granted_material_is_rechecked")

        if variant == "workflow":
            revoked = self.queued(scope, et)
            member = scope.principal_id
            try:
                self.request("PUT", f"/workspaces/current/members/{member}/update-role", payload={"role": "normal"})
                self.blocked_dispatch(scope, revoked, "parent_access_denied")
                self.denied(scope, et, "parent_access_denied")
            finally:
                self.request("PUT", f"/workspaces/current/members/{member}/update-role", payload={"role": "editor"})
            self.check(
                "workflow:actual_membership_downgrade_revokes_queued_and_fresh_admission_without_owner_substitution"
            )
        return scope, self.queued(scope, nt)

    def exercise_live_authority(self, scopes: list[ParentScope], app_agent_id: str, external: str) -> None:
        """Use a real API toggle and an explicit restored fixture Tenant archive state."""
        target = Target(TargetKind.EXTERNAL, external)
        call_id = self.queued(scopes[0], target)
        try:
            self.request("POST", f"/agent/{app_agent_id}/api-enable", payload={"enable_api": False})
            self.blocked_dispatch(scopes[0], call_id, "parent_access_denied")
            self.denied(scopes[0], target, "parent_access_denied")
        finally:
            self.request("POST", f"/agent/{app_agent_id}/api-enable", payload={"enable_api": True})
        self.check("agent_app:live_Service_API_disable_revokes_the_original_EndUser_before_dispatch")
        pending = [(scope, self.queued(scope, target)) for scope in scopes]
        with self.sessions.begin() as session:
            tenant = session.get(Tenant, scopes[0].tenant_id)
            require(tenant is not None and tenant.status == TenantStatus.NORMAL, "Fixture Tenant was not active")
            if tenant is None:
                raise AssertionError("Missing owned fixture Tenant")
            tenant.status = TenantStatus.ARCHIVE
        try:
            for scope, queued in pending:
                self.blocked_dispatch(scope, queued, "parent_access_denied")
                self.denied(scope, target, "parent_access_denied")
        finally:
            with self.sessions.begin() as session:
                tenant = session.get(Tenant, scopes[0].tenant_id)
                if tenant is not None:
                    tenant.status = TenantStatus.NORMAL
        self.report["fixture_mutations"].append(
            {"kind": "archive_owned_Tenant", "id": scopes[0].tenant_id, "restored": True}
        )
        self.check("both_surfaces:live_Tenant_archive_blocks_dispatch_and_fresh_admission_without_new_Call")

    @override
    def run(self) -> dict:
        self.report["started_at"] = datetime.now(UTC).isoformat()
        try:
            self.login()
            external, _unused = self.create_external_candidates()
            native_path, native_state = self.create_target("agent_app")
            self.configure(native_path, "agent_app", [], variables=[{"name": "material", "type": "file"}])
            self.publish(native_path)
            text_only = self.publish_native_candidate()
            unconfigured = self.publish_native_candidate()
            native = {"path": native_path, "agent_id": native_state["agent"]["id"]}
            self.refs = [
                {"kind": "dify", "agent_id": native["agent_id"]},
                {"kind": "dify", "agent_id": text_only},
                {"kind": "external", "agent_id": external},
            ]
            app_path, app_state = self.create_target("agent_app")
            self.configure(app_path, "agent_app", self.refs)
            app_source = {"path": app_path, "agent_id": app_state["agent"]["id"], "snapshot_id": self.publish(app_path)}
            app_materials = self.app_uploads(app_source["agent_id"])
            workflow_path, workflow_state = self.create_target("workflow")
            workflow_state = self.configure(workflow_path, "workflow", self.refs)
            workflow_source = {
                "path": workflow_path,
                "app_id": workflow_path.split("/")[2],
                "agent_id": workflow_state["agent"]["id"],
                "snapshot_id": workflow_state["binding"]["current_snapshot_id"],
            }
            workflow_materials = {
                "text": self.upload(self.editor, actor="B"),
                "image": self.upload(self.editor, actor="B", png=True),
                "ungranted": self.upload(self.editor, actor="B"),
                "other_actor": self.upload(self.client, actor="A"),
            }
            pending = []
            for variant, source, materials in [
                ("agent_app", app_source, app_materials),
                ("workflow", workflow_source, workflow_materials),
            ]:
                pending.append(
                    self.exercise_surface(variant, source, materials, native, text_only, unconfigured, external)
                )
            if self.live_authority_checks:
                self.exercise_live_authority([scope for scope, _call in pending], app_source["agent_id"], external)
            response = self.client.delete(f"/agent/{native['agent_id']}")
            self.report["requests"].append(
                {
                    "actor": "A",
                    "method": "DELETE",
                    "path": f"/agent/{native['agent_id']}",
                    "status": response.status_code,
                }
            )
            require(response.status_code == 204, "Native invalidation did not use the actual delete route")
            for scope, call_id in pending:
                self.blocked_dispatch(scope, call_id, "deleted")
                self.denied(scope, Target(TargetKind.DIFY, native["agent_id"]), "deleted")
            self.check("both_surfaces:queued_native_deletion_is_Not_executed_and_new_admission_is_zero_rows")
            app_scope = pending[0][0]
            queued = self.queued(app_scope, Target(TargetKind.EXTERNAL, external))
            response = self.client.delete(f"/agent/{app_source['agent_id']}")
            require(response.status_code == 204, "Parent App revocation failed")
            self.blocked_dispatch(app_scope, queued, "parent_access_denied")
            self.denied(app_scope, Target(TargetKind.EXTERNAL, external), "parent_access_denied")
            self.check("agent_app:actual_Parent_App_revocation_rechecks_original_EndUser_authority")
            self.report["result"] = "passed"
            return self.report
        except Exception as exc:
            self.report["result"] = "failed"
            self.report["failure_type"] = type(exc).__name__
            if isinstance(exc, AssertionError):
                self.report["failure"] = str(exc)
            raise
        finally:
            self.report["finished_at"] = datetime.now(UTC).isoformat()
            self.client.close()
            self.editor.close()


def main() -> None:
    """Run only against explicit task-owned infrastructure and write a sanitized report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--editor-email", required=True)
    parser.add_argument("--fixture-url", required=True, action="append")
    parser.add_argument("--fixture-config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--live-authority-checks", action="store_true")
    args = parser.parse_args()
    require(len(args.fixture_url) == 2, "Two trusted actual HTTPS peers are required")
    from app_factory import create_app

    _wsgi, app = create_app()
    with app.app_context():
        probe = RuntimePolicyProbe(
            live_authority_checks=args.live_authority_checks,
            base_url=args.base_url,
            email=args.email,
            editor_email=args.editor_email,
            fixture_urls=args.fixture_url,
            fixture_config=json.loads(args.fixture_config.read_text()),
            password=os.environ["COMPOSER_ACCEPTANCE_PASSWORD"],
            editor_password=os.environ["COMPOSER_EDITOR_ACCEPTANCE_PASSWORD"],
        )
        try:
            probe.run()
        finally:
            args.output.write_text(json.dumps(probe.report, indent=2, default=str) + "\n")


if __name__ == "__main__":
    main()
