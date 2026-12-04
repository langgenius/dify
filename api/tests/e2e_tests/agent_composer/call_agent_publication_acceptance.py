"""Real Console publication gates and Workflow Checklist on an isolated database.

The explicit lock helper holds one table in a task-owned PostgreSQL database.
Ordinary API queries reach the real lock timeout: no publication, checklist,
authorization, target resolver or repository dependency is replaced.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import select
import subprocess
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import override

import httpx

from tests.e2e_tests.agent_composer.candidate_retry_acceptance import require
from tests.e2e_tests.agent_composer.full_config_acceptance import FullConfigAcceptance, workflow_graph


class PublicationAcceptance(FullConfigAcceptance):
    """Exercise the shared gate through actual read and direct commit paths."""

    def __init__(self, *, lock_helper: Path, **kwargs) -> None:
        """Require an explicit isolated PostgreSQL lock helper, with no ambient production target."""
        super().__init__(**kwargs)
        require(lock_helper.is_file(), "A task-owned PostgreSQL lock helper is required")
        self.lock_helper = lock_helper
        self.report.update(
            gate_reports=[],
            releases=[],
            lock_proofs=[],
            limitations=[
                "Community fixture cannot prove per-resource source use-without-edit; "
                "contact_maintainer requires separate real policy/controller fixture tests.",
                "Published-version retention is verified through ordinary GET and independent SQL, "
                "without claiming child dispatch or browser Go to fix navigation.",
            ],
        )

    def configure(self, path: str, variant: str, refs: list[dict], *, prompt: str | None = None) -> dict:
        """Use the current revision in an ordinary Composer save."""
        state = self.request("GET", path)
        soul = copy.deepcopy(state["agent_soul"])
        soul["call_agents"] = refs
        if prompt is not None:
            soul["prompt"]["system_prompt"] = prompt
        return self.full_save(path, variant, state, soul)

    def agent_release(self, path: str) -> str:
        """Read the authoritative active publication without invoking a new release."""
        return self.request("GET", path)["active_config_snapshot"]["id"]

    def publish_agent(self, path: str, *, expected: int = 200) -> dict:
        """Call the existing direct Agent publish endpoint."""
        agent_id = path.split("/")[2]
        value = self.request("POST", f"/agent/{agent_id}/publish", payload={}, expected=expected)
        if expected == 200:
            self.report["releases"].append(
                {"kind": "agent", "agent_id": agent_id, "snapshot_id": value["active_config_snapshot_id"]}
            )
        return value

    def workflow_release(self, app_id: str) -> dict:
        """Read the still-published Workflow and retain its identity/version pair."""
        value = self.request("GET", f"/apps/{app_id}/workflows/publish")
        return {"id": value["id"], "version": value["version"]}

    def publish_workflow(self, app_id: str, *, expected: int = 200) -> dict:
        """Call the existing direct Workflow publish endpoint, independently of Checklist."""
        value = self.request("POST", f"/apps/{app_id}/workflows/publish", payload={}, expected=expected)
        if expected == 200:
            self.report["releases"].append({"kind": "workflow", "app_id": app_id, **self.workflow_release(app_id)})
        return value

    def checklist(self, app_id: str, status: str) -> dict:
        """Require explicit valid/invalid/incomplete results from the ordinary Checklist route."""
        path = f"/apps/{app_id}/workflows/draft/call-agent-checklist"
        value = self.request("GET", path)
        require(value["status"] == status, "Checklist returned the wrong completion/validity state")
        require(isinstance(value["findings"], list), "Checklist omitted structured findings")
        if status == "valid":
            require(value["findings"] == [], "A valid Checklist retained issues")
        self.report["gate_reports"].append({"path": path, "report": value})
        return value

    def error_report(self, value: dict, status: str, *, retryable: bool) -> dict:
        """Require direct publish to preserve the same structured report as Checklist."""
        details = value.get("details")
        require(isinstance(details, dict), "Publish error omitted structured details for Toast/Checklist")
        if not isinstance(details, dict):
            raise AssertionError("Missing publication report")
        require(details["status"] == status, "Direct publish used a different gate result")
        require(details["retryable"] is retryable, "Publish error lost retryability")
        require(bool(details["findings"]), "A blocked publication omitted actionable findings")
        if retryable:
            require(details["reason"] == "check_incomplete", "Incomplete publish lost its retry reason")
        self.report["gate_reports"].append({"direct_publish_error": True, "report": details})
        return details

    @staticmethod
    def finding(report: dict, reference_id: str, reason: str, fix_kind: str, *, node_id: str | None) -> dict:
        """Locate the actual reference and assert safe, actionable repair coordinates."""
        matches = [
            item
            for item in report["findings"]
            if item.get("reference") and item["reference"]["id"] == reference_id and item["reason"] == reason
        ]
        require(len(matches) == 1, "The gate did not identify the exact invalid direct reference")
        item = matches[0]
        require(item["node_id"] == node_id, "Finding pointed to another node")
        require(item["can_edit"] is True, "Owner lost the existing source edit capability")
        require(item["fix"]["kind"] == fix_kind, "Finding proposed the wrong repair owner")
        if reason == "not_configured":
            require(
                item["reference"]["kind"] is None and item["reference"]["name"] is None,
                "An unconfigured mention fabricated target metadata",
            )
        if node_id is not None:
            require(bool(item["node_title"]), "Finding lost the affected node title")
        if fix_kind == "workflow_node":
            require(item["fix"]["node_id"] == node_id, "Finding lost node repair location")
        elif fix_kind == "agent_config":
            require(item["fix"]["agent_id"] == item["source_agent_id"], "Finding points to a different source config")
        return item

    def roster_workflow(self, source_agent: str) -> str:
        """Bind an existing published Agent through the normal Workflow graph API."""
        created = self.request(
            "POST", "/apps", payload={"name": f"Publication source {self.run_id}", "mode": "workflow"}, expected=201
        )
        app_id = created["id"]
        graph = workflow_graph()
        node = next(node for node in graph["nodes"] if node["id"] == "composer-agent")
        node["data"].update(
            title="Published source node",
            agent_binding={"binding_type": "roster_agent", "agent_id": source_agent},
            agent_task="Use the source Agent's published configuration.",
        )
        self.request(
            "POST",
            f"/apps/{app_id}/workflows/draft",
            payload={"graph": graph, "features": {}, "conversation_variables": []},
        )
        self.report["source_workflow"] = {
            "app_id": app_id,
            "source_agent_id": source_agent,
            "node_id": "composer-agent",
        }
        return app_id

    @contextmanager
    def held_dependency_lock(self):
        """Hold only the guarded fixture table; release the child transaction on every path."""
        child = subprocess.Popen(
            [sys.executable, str(self.lock_helper)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        proof: dict = {}
        completed = False
        try:
            require(child.stdout is not None and child.stdin is not None, "Lock helper pipes were unavailable")
            if child.stdout is None or child.stdin is None:
                raise AssertionError("Lock helper pipes are absent")
            ready, _, _ = select.select([child.stdout], [], [], 10)
            require(bool(ready), "Scoped PostgreSQL lock helper did not become ready")
            proof = json.loads(child.stdout.readline())
            require(proof["table"] == "external_agent_heads", "The helper locked an unexpected table")
            require(proof["statement_timeout"] in {"1500ms", "2s"}, "The actual API role timeout was not bounded")
            self.report["lock_proofs"].append(proof)
            yield
            completed = True
        finally:
            if child.poll() is None and child.stdin is not None:
                try:
                    child.stdin.write("release\n")
                    child.stdin.flush()
                except BrokenPipeError:
                    pass
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=5)
            if child.stdout is not None:
                child.stdout.close()
            if child.stdin is not None:
                child.stdin.close()
            if proof and child.returncode == 0:
                observation = json.loads(Path(proof["observation_file"]).read_text())
                proof["observed_waiters"] = observation["waiters"]
                proof["released"] = True
            if completed:
                require(child.returncode == 0, "Scoped lock helper did not release normally")
                require(bool(proof.get("observed_waiters")), "No actual API database Lock wait was observed")
                require(
                    all(item["pid"] != proof["holder_pid"] for item in proof["observed_waiters"]),
                    "The lock proof confused the holder with the blocked API connection",
                )

    def exercise_cycle(self) -> None:
        """Prove the direct-only check does not reject an authorized indirect cycle."""
        x, xs = self.create_target("agent_app")
        self.publish_agent(x)
        y, ys = self.create_target("agent_app")
        self.configure(y, "agent_app", [{"kind": "dify", "agent_id": xs["agent"]["id"]}])
        self.publish_agent(y)
        self.configure(x, "agent_app", [{"kind": "dify", "agent_id": ys["agent"]["id"]}])
        self.publish_agent(x)
        cycle = self.roster_workflow(xs["agent"]["id"])
        self.checklist(cycle, "valid")
        self.publish_workflow(cycle)
        self.report["cycle"] = {"x": xs["agent"]["id"], "y": ys["agent"]["id"], "workflow": cycle}
        self.check("authorized_indirect_cycle_is_allowed_without_recursive_dependency_expansion")

    @override
    def run(self) -> dict:
        """Use real publication commits and a real bounded PG failure, retaining only proven facts."""
        self.report["started_at"] = datetime.now(UTC).isoformat()
        try:
            self.login()
            external, _unused = self.create_external_candidates()
            refs = [{"kind": "external", "agent_id": external}]
            app_path, app = self.create_target("agent_app")
            self.configure(app_path, "agent_app", refs)
            app_old = self.publish_agent(app_path)["active_config_snapshot_id"]
            inline_path, inline = self.create_target("workflow")
            inline_app = inline_path.split("/")[2]
            self.configure(inline_path, "workflow", refs)
            self.checklist(inline_app, "valid")
            self.publish_workflow(inline_app)
            inline_old = self.workflow_release(inline_app)
            source_path, source = self.create_target("agent_app")
            self.configure(source_path, "agent_app", refs)
            source_version = self.publish_agent(source_path)["active_config_snapshot_id"]
            source_id = source["agent"]["id"]
            source_workflow = self.roster_workflow(source_id)
            self.checklist(source_workflow, "valid")
            self.publish_workflow(source_workflow)
            source_old = self.workflow_release(source_workflow)
            self.report["parents"] = {
                "app_path": app_path,
                "app_id": app["agent"]["id"],
                "inline_path": inline_path,
                "inline_app_id": inline_app,
                "inline_agent_id": inline["agent"]["id"],
                "source_path": source_path,
                "source_agent_id": source_id,
                "source_workflow_id": source_workflow,
                "external_id": external,
            }
            self.check("both_direct_publish_paths_accept_valid_unmentioned_candidates")

            token = f"[§agent:{external}:Gate fixture§]"
            self.configure(source_path, "agent_app", refs, prompt=token)
            self.configure(source_path, "agent_app", [], prompt=token)
            bad = self.error_report(self.publish_agent(source_path, expected=400), "invalid", retryable=False)
            self.finding(bad, external, "not_configured", "agent_config", node_id=None)
            self.checklist(source_workflow, "valid")
            self.publish_workflow(source_workflow)
            source_old = self.workflow_release(source_workflow)
            self.check("source_dirty_invalid_draft_does_not_pollute_roster_workflow_published_config")

            self.request("PUT", f"/external-agents/{external}/enabled", payload={"enabled": False})
            bad = self.error_report(self.publish_agent(app_path, expected=400), "invalid", retryable=False)
            app_finding = self.finding(bad, external, "disabled", "agent_config", node_id=None)
            require(app_finding["source_agent_id"] == app["agent"]["id"], "App Toast did not identify its own config")
            require(self.agent_release(app_path) == app_old, "Rejected App publication replaced the prior release")
            inline_bad = self.checklist(inline_app, "invalid")
            self.finding(inline_bad, external, "disabled", "workflow_node", node_id="composer-agent")
            source_bad = self.checklist(source_workflow, "invalid")
            source_finding = self.finding(source_bad, external, "disabled", "agent_config", node_id="composer-agent")
            require(source_finding["source_agent_id"] == source_id, "Roster issue pointed to another source")
            require(
                source_finding["source_snapshot_id"] == source_version,
                "Roster check mixed dirty draft and published version",
            )
            for workflow, previous in [(inline_app, inline_old), (source_workflow, source_old)]:
                error = self.error_report(self.publish_workflow(workflow, expected=400), "invalid", retryable=False)
                self.finding(
                    error,
                    external,
                    "disabled",
                    "workflow_node" if workflow == inline_app else "agent_config",
                    node_id="composer-agent",
                )
                require(
                    self.workflow_release(workflow) == previous, "Rejected Workflow publish replaced the prior version"
                )
            self.check(
                "confirmed_invalid_refs_block_direct_commits_with_node_source_repair_details_and_keep_old_releases"
            )

            self.configure(source_path, "agent_app", [], prompt="Repaired source draft")
            self.publish_agent(source_path)
            self.checklist(source_workflow, "valid")
            require(
                self.workflow_release(source_workflow) == source_old,
                "Source repair automatically replaced published Workflow",
            )
            self.configure(app_path, "agent_app", [], prompt="Repaired App draft")
            self.publish_agent(app_path)
            self.configure(inline_path, "workflow", [], prompt="Repaired inline draft")
            self.checklist(inline_app, "valid")
            self.publish_workflow(inline_app)
            self.check("repair_recheck_clears_findings_and_old_published_workflow_is_not_automatically_unpublished")

            self.request("PUT", f"/external-agents/{external}/enabled", payload={"enabled": True})
            for path, variant in [(app_path, "agent_app"), (inline_path, "workflow")]:
                self.configure(path, variant, refs, prompt=token)
                retained = self.configure(path, variant, [], prompt=token)
                require(
                    retained["invalid_call_agent_ids"] == [external],
                    "Fixture did not retain the unresolved Prompt mention",
                )
                if variant == "agent_app":
                    invalid = self.error_report(self.publish_agent(path, expected=400), "invalid", retryable=False)
                else:
                    invalid = self.checklist(inline_app, "invalid")
                    self.error_report(self.publish_workflow(inline_app, expected=400), "invalid", retryable=False)
                item = self.finding(
                    invalid,
                    external,
                    "not_configured",
                    "agent_config" if variant == "agent_app" else "workflow_node",
                    node_id=None if variant == "agent_app" else "composer-agent",
                )
                require(item["reference"]["kind"] is None, "An unconfigured mention fabricated a target kind")
                self.configure(path, variant, [], prompt="Prompt reference repaired")
            self.publish_agent(app_path)
            self.checklist(inline_app, "valid")
            self.publish_workflow(inline_app)
            self.check("retained_prompt_only_mentions_block_both_publish_paths_until_explicit_repair")

            self.configure(app_path, "agent_app", refs, prompt="Valid draft for retry")
            self.configure(inline_path, "workflow", refs, prompt="Valid draft for retry")
            self.checklist(inline_app, "valid")
            app_before = self.agent_release(app_path)
            workflow_before = self.workflow_release(inline_app)
            with self.held_dependency_lock():
                pending = self.checklist(inline_app, "incomplete")
                require(bool(pending["findings"]), "Incomplete Checklist omitted the retry finding")
                require(
                    all(
                        item["reason"] == "check_incomplete" and item["fix"]["kind"] == "retry"
                        for item in pending["findings"]
                    ),
                    "Incomplete check misclassified the reference or proposed mutation",
                )
                for value in [
                    self.publish_agent(app_path, expected=503),
                    self.publish_workflow(inline_app, expected=503),
                ]:
                    self.error_report(value, "incomplete", retryable=True)
            require(self.agent_release(app_path) == app_before, "Timed-out App publish changed the active snapshot")
            require(
                self.workflow_release(inline_app) == workflow_before,
                "Timed-out Workflow publish changed the active version",
            )
            for path in [app_path, inline_path]:
                statuses = self.request("GET", path + "/call-agents/references")
                require(
                    len(statuses["items"]) == 1 and statuses["items"][0]["state"] == "available",
                    "Read timeout persisted an invalid asset status",
                )
            self.checklist(inline_app, "valid")
            self.publish_agent(app_path)
            self.publish_workflow(inline_app)
            self.check("real_PG_lock_timeout_yields_incomplete_503_without_commit_or_state_rewrite_and_retry_succeeds")
            self.exercise_cycle()

            with httpx.Client(base_url=str(self.client.base_url), trust_env=False, timeout=15) as anonymous:
                for method, path in [
                    ("GET", f"/apps/{inline_app}/workflows/draft/call-agent-checklist"),
                    ("POST", f"/apps/{inline_app}/workflows/publish"),
                    ("POST", f"/agent/{app['agent']['id']}/publish"),
                ]:
                    response = anonymous.request(method, path, json={} if method == "POST" else None)
                    self.report["requests"].append(
                        {"actor": "anonymous", "method": method, "path": path, "status": response.status_code}
                    )
                    require(response.status_code in {401, 403}, "Anonymous request bypassed publication admission")
            self.check("new_checklist_and_both_direct_publish_routes_require_real_authentication")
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
    """Read local fixture coordinates, retain no credentials and report real completion only."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--fixture-url", required=True, action="append")
    parser.add_argument("--fixture-config", type=Path, required=True)
    parser.add_argument("--lock-helper", type=Path, required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--editor-email", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require(len(args.fixture_url) == 2, "Exactly two trusted HTTPS A2A fixture URLs are required")
    suite = PublicationAcceptance(
        base_url=args.base_url,
        fixture_config=json.loads(args.fixture_config.read_text()),
        fixture_urls=args.fixture_url,
        email=args.email,
        editor_email=args.editor_email,
        lock_helper=args.lock_helper,
        password=os.environ["COMPOSER_ACCEPTANCE_PASSWORD"],
        editor_password=os.environ["COMPOSER_EDITOR_ACCEPTANCE_PASSWORD"],
    )
    try:
        suite.run()
    finally:
        args.output.write_text(json.dumps(suite.report, indent=2) + "\n")


if __name__ == "__main__":
    main()
