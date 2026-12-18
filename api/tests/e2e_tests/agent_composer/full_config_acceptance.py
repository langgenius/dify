"""Exercise full delegation configuration through a disposable Console installation.

This extends the real Verify/Create and two-account P1 retry probe. Authentication,
Composer writes, publication, version reads, Builder Apply and persistence remain
ordinary product requests. A caller-provided model fixture may replace inference
for its exact model name; it must not replace the routes or services under test.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import override

import httpx

from tests.e2e_tests.agent_composer.candidate_retry_acceptance import Acceptance, require


def workflow_graph() -> dict:
    """Return a runnable, initially unbound inline Agent graph."""
    nodes = [
        {"id": "start", "type": "start", "title": "Start", "variables": []},
        {
            "id": "composer-agent",
            "type": "agent",
            "version": "2",
            "agent_node_kind": "dify_agent",
            "title": "Composer Agent",
        },
        {
            "id": "end",
            "type": "end",
            "title": "End",
            "outputs": [{"variable": "text", "value_type": "string", "value_selector": ["composer-agent", "text"]}],
        },
    ]
    return {
        "nodes": [
            {"id": data["id"], "type": "custom", "position": {"x": index * 300, "y": 0}, "data": data}
            for index, data in enumerate(nodes)
        ],
        "edges": [
            {
                "id": f"{source}-{target}",
                "type": "custom",
                "source": source,
                "target": target,
                "sourceHandle": "source",
                "targetHandle": "target",
            }
            for source, target in [("start", "composer-agent"), ("composer-agent", "end")]
        ],
        "viewport": {"x": 0, "y": 0, "zoom": 1},
    }


class FullConfigAcceptance(Acceptance):
    """Retain P1 checks and add both ordinary Composer configuration paths."""

    def __init__(self, *, fixture_config: dict, **kwargs) -> None:
        """Require an explicit configured model and retain only public fixture metadata."""
        super().__init__(**kwargs)
        require(bool(fixture_config.get("agent_soul", {}).get("model")), "An explicit fixture model is required")
        require(bool(fixture_config.get("expected_marker")), "An explicit runtime success marker is required")
        self.fixture_config = fixture_config
        self.report.update(
            source_commit=fixture_config.get("source_commit"),
            environment=fixture_config.get("environment"),
            model_adapter=fixture_config.get("model_adapter"),
            scope="Console backend HTTP; no browser Alpha or child Agent Call execution",
            versions=[],
            runtime=[],
        )

    @override
    def create_target(self, variant: str) -> tuple[str, dict]:
        """Create real configured drafts with a runnable Workflow and legacy-shaped first save."""
        name = f"Composer full {variant} {self.run_id[:12]} {len(self.report['targets'])}"
        if variant == "agent_app":
            created = self.request("POST", "/agent", payload={"name": name}, expected=201)
            agent_id = created.get("agent_id") or created["id"]
            path = f"/agent/{agent_id}/composer"
        else:
            created = self.request("POST", "/apps", payload={"name": name, "mode": "workflow"}, expected=201)
            app_id = created["id"]
            self.request(
                "POST",
                f"/apps/{app_id}/workflows/draft",
                payload={"graph": workflow_graph(), "features": {}, "conversation_variables": []},
            )
            path = f"/apps/{app_id}/workflows/draft/nodes/composer-agent/agent-composer"
        initial = self.request("GET", path)
        require(self.candidates(initial) == [], "A new Composer has candidates")
        require(initial["agent_soul"]["allow_temporary_agents"] is False, "Temporary Agents are enabled by default")
        soul = copy.deepcopy(self.fixture_config["agent_soul"])
        soul.pop("call_agents", None)
        soul.pop("allow_temporary_agents", None)
        soul.setdefault("prompt", {})["system_prompt"] = "Initial task prompt"
        payload = self.full_payload(variant, initial, soul)
        # This is the pre-managed compatibility path: no delegation fields or revision.
        payload.pop("expected_config_revision")
        state = self.request("PUT", path, payload=payload)
        require(self.candidates(state) == [], "Legacy-shaped first save invented candidates")
        require(state["agent_soul"]["allow_temporary_agents"] is False, "Legacy-shaped first save changed the default")
        self.report["targets"].append({"variant": variant, "path": path, "agent_id": state["agent"]["id"]})
        self.check(f"{variant}:new_defaults_and_unmanaged_legacy_payload")
        return path, state

    @staticmethod
    def typed_candidates(state: dict) -> list[dict]:
        """Read canonical target kind and identity, excluding display labels."""
        return state["agent_soul"]["call_agents"]

    def assert_unchanged(self, path: str, before: dict, *, editor: bool = False) -> dict:
        """Read persistence after a denied/replayed mutation."""
        after = self.request("GET", path, editor=editor)
        require(after["agent_soul"] == before["agent_soul"], "Rejected request changed the shared Soul")
        require(after["config_revision"] == before["config_revision"], "Rejected request advanced the revision")
        if "node_job" in before:
            require(after["node_job"] == before["node_job"], "Rejected request changed the Workflow Task")
        return after

    def publish_native_candidate(self) -> str:
        """Publish a same-tenant roster Agent through the actual publication chain."""
        path, state = self.create_target("agent_app")
        agent_id = state["agent"]["id"]
        published = self.request("POST", f"/agent/{agent_id}/publish", payload={})
        version_id = published["active_config_snapshot_id"]
        version = self.request("GET", f"/agent/{agent_id}/versions/{version_id}")
        require(version["config_snapshot"] == state["agent_soul"], "Native candidate publication changed its Soul")
        self.report["native_candidate"] = {"agent_id": agent_id, "version_id": version_id, "composer": path}
        self.check("native_candidate_real_roster_publish_and_version_read")
        return agent_id

    def exercise_configuration(self, variant: str, native: str, external: str) -> tuple[str, dict]:
        """Prove typed candidates, mention counters, removal and temporary permission persistence."""
        path, initial = self.create_target(variant)
        task = copy.deepcopy(initial.get("node_job"))
        soul = copy.deepcopy(initial["agent_soul"])
        soul["allow_temporary_agents"] = True
        missing = self.full_payload(variant, initial, soul)
        missing.pop("expected_config_revision")
        self.request("PUT", path, payload=missing, expected=409)
        self.assert_unchanged(path, initial)
        enabled = self.full_save(path, variant, initial, soul)
        require(enabled["agent_soul"]["allow_temporary_agents"] is True, "Temporary permission did not persist")
        self.check(f"{variant}:first_temporary_change_requires_revision")

        original = self.add_payload(variant, native, enabled["config_revision"], f"{self.run_id}-{variant}-native")
        original["candidate_kind"] = "dify"
        added = self.request("PUT", path, payload=original)
        receipt = copy.deepcopy(added["candidate_operation"])
        require(self.typed_candidates(added) == [{"agent_id": native, "kind": "dify"}], "Typed native Add failed")
        require(added["agent_soul"]["prompt"] == enabled["agent_soul"]["prompt"], "Add rewrote Prompt")
        duplicate = self.add_payload(variant, native, added["config_revision"], f"{self.run_id}-{variant}-duplicate")
        duplicate["candidate_kind"] = "dify"
        once = self.request("PUT", path, payload=duplicate)
        require(self.typed_candidates(once) == self.typed_candidates(added), "Duplicate native Add appended twice")
        self.check(f"{variant}:typed_native_add_keeps_prompt_and_deduplicates")

        # An ordinary revision-bearing save may add a workspace External candidate.
        read_b = self.request("GET", path, editor=True)
        soul = copy.deepcopy(read_b["agent_soul"])
        soul["call_agents"].append({"agent_id": external, "kind": "external"})
        soul.pop("allow_temporary_agents")
        both = self.full_save(path, variant, read_b, soul, editor=True)
        require(set(self.candidates(both)) == {native, external}, "B could not save workspace candidates")
        require(both["agent_soul"]["allow_temporary_agents"] is True, "Omitted temporary permission was reset")
        self.check(f"{variant}:second_account_full_save_and_omitted_permission_preserved")

        soul = copy.deepcopy(both["agent_soul"])
        soul.update(call_agents=[], allow_temporary_agents=False)
        emptied = self.full_save(path, variant, both, soul, editor=True)
        native_token = f"[§agent:{native}:Native fixture§]"
        external_token = f"[§agent:{external}:External fixture§]"
        prompt = f"Ask {native_token}; ask again {native_token}; also {external_token}."
        soul = copy.deepcopy(emptied["agent_soul"])
        soul["prompt"]["system_prompt"] = prompt
        missing = self.full_payload(variant, emptied, soul)
        missing.pop("expected_config_revision")
        self.request("PUT", path, payload=missing, expected=409)
        self.assert_unchanged(path, emptied)
        mentioned = self.full_save(path, variant, emptied, soul)
        require(
            self.typed_candidates(mentioned)
            == [{"agent_id": native, "kind": "dify"}, {"agent_id": external, "kind": "external"}],
            "New mentions did not add each typed target exactly once",
        )
        require(mentioned["agent_soul"]["prompt"]["system_prompt"] == prompt, "Mention insertion rewrote Prompt")
        self.check(f"{variant}:duplicate_mentions_auto_add_once_with_revision")

        soul = copy.deepcopy(mentioned["agent_soul"])
        soul["call_agents"] = [{"agent_id": external, "kind": "external"}]
        removed = self.full_save(path, variant, mentioned, soul, editor=True)
        require(removed["agent_soul"]["prompt"]["system_prompt"] == prompt, "Removal changed exact raw tokens")
        require(removed["invalid_call_agent_ids"] == [native], "Removed native mention was not invalid")
        same_prompt = self.full_save(path, variant, removed, copy.deepcopy(removed["agent_soul"]))
        require(self.candidates(same_prompt) == [external], "An unchanged unresolved mention re-added its target")
        replay = self.request("PUT", path, payload=original)
        require(replay["candidate_operation"] == receipt, "Native replay lost its original receipt")
        require(replay["invalid_call_agent_ids"] == [native], "Native replay lost invalid reference state")
        self.assert_unchanged(path, same_prompt)
        self.check(f"{variant}:explicit_removal_retains_invalid_tokens_and_old_native_replay_is_read_only")

        # Removing Prompt references alone does not remove configured candidates.
        soul = copy.deepcopy(same_prompt["agent_soul"])
        soul["prompt"]["system_prompt"] = "Configured agents remain available without mentions."
        unmentioned = self.full_save(path, variant, same_prompt, soul)
        require(self.candidates(unmentioned) == [external], "Removing mentions also removed candidates")
        require(unmentioned["invalid_call_agent_ids"] == [], "Removed mentions retained invalid markers")
        soul = copy.deepcopy(unmentioned["agent_soul"])
        soul.update(call_agents=[{"agent_id": native, "kind": "dify"}], allow_temporary_agents=True)
        soul["prompt"]["system_prompt"] = f"Configured {native_token}"
        configured = self.full_save(path, variant, unmentioned, soul)
        require(configured["agent_soul"]["allow_temporary_agents"] is True, "Temporary permission was not restored")
        if variant == "workflow":
            require(configured["node_job"] == task, "Delegation configuration rewrote the Workflow Task")
        self.check(f"{variant}:removing_mentions_keeps_candidates_and_task_is_preserved")
        return path, configured

    def exercise_publication(self, path: str, variant: str, state: dict) -> None:
        """Read the exact published configuration, then prove later draft edits are isolated."""
        if variant == "agent_app":
            agent_id = state["agent"]["id"]
            published = self.request("POST", f"/agent/{agent_id}/publish", payload={"version_note": "Composer e2e"})
            version_id = published["active_config_snapshot_id"]
            read_path = f"/agent/{agent_id}/versions/{version_id}"
            frozen = self.request("GET", read_path)["config_snapshot"]
        else:
            app_id = path.split("/")[2]
            self.request("POST", f"/apps/{app_id}/workflows/publish", payload={"marked_name": "Composer e2e"})
            published = self.request("GET", f"/apps/{app_id}/workflows/publish")
            # Published Workflow GET returns the stored graph. The authoritative
            # frozen binding is independently checked by the read-only SQL observer.
            version_id = state["binding"]["current_snapshot_id"]
            read_path = f"{path}?snapshot_id={version_id}"
            frozen = self.request("GET", read_path)["agent_soul"]
        require(frozen == state["agent_soul"], "Published version changed delegation configuration")
        soul = copy.deepcopy(state["agent_soul"])
        soul.update(call_agents=[], allow_temporary_agents=False)
        soul["prompt"]["system_prompt"] = "A later draft must not change the published version."
        newer = self.full_save(path, variant, state, soul, editor=True)
        reread = self.request("GET", read_path)
        require(reread.get("config_snapshot", reread.get("agent_soul")) == frozen, "Published version was mutated")
        if variant == "agent_app":
            agent_id = state["agent"]["id"]
            self.request("POST", f"/agent/{agent_id}/versions/{version_id}/restore")
            restored = self.request("GET", path)
            require(restored["agent_soul"] == frozen, "Version restore lost delegation configuration")
            stale = self.full_payload(variant, newer, soul)
            self.request("PUT", path, payload=stale, expected=409, editor=True)
            self.assert_unchanged(path, restored)
            self.check("agent_app:version_restore_preserves_delegation_and_fences_old_revision")
        version_receipt = {"variant": variant, "path": path, "snapshot_id": version_id}
        if variant == "workflow":
            version_receipt["published_workflow_id"] = published["id"]
        self.report["versions"].append(version_receipt)
        self.check(f"{variant}:published_version_retains_candidates_permission_and_exact_prompt")

    def stream(self, path: str, payload: dict, *, service_client: httpx.Client | None = None) -> None:
        """Consume actual SSE, retain event names only and require fixture completion."""
        events = []
        text = []
        client = service_client or self.client
        reported_path = f"/v1{path}" if service_client is not None else path
        with client.stream("POST", path, json=payload, timeout=120) as response:
            self.report["requests"].append(
                {
                    "actor": "EndUser" if service_client is not None else "A",
                    "method": "POST",
                    "path": reported_path,
                    "status": response.status_code,
                }
            )
            require(response.status_code == 200, f"POST {path}: expected 200, got {response.status_code}")
            for line in response.iter_lines():
                if not line.startswith("data:"):
                    continue
                raw = line.removeprefix("data:").strip()
                if not raw or raw == "[DONE]":
                    continue
                event = json.loads(raw)
                name = event.get("event")
                require(name != "error", f"POST {path}: runtime error event")
                events.append(name)
                if name in {"message", "agent_message"}:
                    text.append(event.get("answer", ""))
                if name == "workflow_finished":
                    require(event["data"]["status"] == "succeeded", "Workflow runtime did not succeed")
                    text.append(str(event["data"].get("outputs", {}).get("text", "")))
        require(any(name in {"message_end", "workflow_finished"} for name in events), "Runtime never completed")
        require(self.fixture_config["expected_marker"] in "".join(text), "Runtime fixture marker was absent")
        self.report["runtime"].append({"path": reported_path, "event_names": events, "expected_marker_observed": True})

    def exercise_runtime_and_builder(self, native: str) -> None:
        """Run delegation-free parents and Apply a real personal Builder draft with a checkpoint."""
        app_path, app_state = self.create_target("agent_app")
        agent_id = app_state["agent"]["id"]
        self.request("POST", f"/agent/{agent_id}/publish", payload={})
        access = self.request("GET", f"/agent/{agent_id}/api-access")
        if not access["enabled"]:
            self.request("POST", f"/agent/{agent_id}/api-enable", payload={"enable_api": True})
        key = self.request("POST", f"/agent/{agent_id}/api-keys", payload={}, expected=201)
        with httpx.Client(
            base_url=str(self.client.base_url.copy_with(path="/v1")),
            headers={"Authorization": "Bearer " + key["token"]},
            trust_env=False,
        ) as service_client:
            self.stream(
                "/chat-messages",
                {
                    "inputs": {},
                    "query": "Return the fixture success marker.",
                    "response_mode": "streaming",
                    "user": f"composer-{self.run_id}",
                },
                service_client=service_client,
            )
        self.check("agent_app:empty_candidates_and_disabled_temporary_agents_still_execute")
        workflow_path, workflow_state = self.create_target("workflow")
        app_id = workflow_path.split("/")[2]
        self.stream(f"/apps/{app_id}/workflows/draft/run", {"inputs": {}})
        self.check("workflow:empty_candidates_and_disabled_temporary_agents_still_execute")
        require(self.candidates(workflow_state) == [], "Runtime fixture started with delegation")

        token = f"[§agent:{native}:Protected fixture§]"
        app_state = self.request("GET", app_path)
        soul = copy.deepcopy(app_state["agent_soul"])
        soul["prompt"]["system_prompt"] = f"Keep exact {token}"
        soul["allow_temporary_agents"] = True
        app_state = self.full_save(app_path, "agent_app", app_state, soul)
        build_path = f"/agent/{agent_id}/build-draft"
        checked = self.request("POST", build_path + "/checkout", payload={"force": True})
        before = copy.deepcopy(checked["agent_soul"])
        for mutation in ["insert", "replace", "remove", "candidates", "temporary"]:
            changed = copy.deepcopy(before)
            if mutation == "insert":
                changed["prompt"]["system_prompt"] += f" {token}"
            elif mutation == "replace":
                changed["prompt"]["system_prompt"] = changed["prompt"]["system_prompt"].replace("Protected", "Changed")
            elif mutation == "remove":
                changed["prompt"]["system_prompt"] = "Removed protected token"
            elif mutation == "candidates":
                changed["call_agents"] = []
            else:
                changed["allow_temporary_agents"] = False
            self.request(
                "PUT",
                build_path,
                payload={"variant": "agent_app", "save_strategy": "save_to_current_version", "agent_soul": changed},
                expected=400,
            )
            require(
                self.request("GET", build_path)["agent_soul"] == before, "Rejected Builder edit mutated personal draft"
            )
            self.assert_unchanged(app_path, app_state)
        self.check("agent_app:builder_rejects_token_insert_replace_remove_and_delegation_edits_without_write")

        # Real Build chat creates the ordinary account-owned workspace/binding used by Apply.
        self.stream(
            f"/agent/{agent_id}/chat-messages",
            {
                "inputs": {},
                "query": "Return the fixture success marker.",
                "response_mode": "streaming",
                "draft_type": "debug_build",
            },
        )
        build = self.request("GET", build_path)
        edited = copy.deepcopy(build["agent_soul"])
        edited["prompt"]["system_prompt"] = f"Builder edits ordinary prose while retaining {token}"
        self.request(
            "PUT",
            build_path,
            payload={"variant": "agent_app", "save_strategy": "save_to_current_version", "agent_soul": edited},
        )
        # The shared manual removal after checkout must survive a later Builder Apply.
        current = self.request("GET", app_path, editor=True)
        removed_soul = copy.deepcopy(current["agent_soul"])
        removed_soul.update(call_agents=[], allow_temporary_agents=False)
        removed = self.full_save(app_path, "agent_app", current, removed_soul, editor=True)
        self.request("POST", build_path + "/apply", payload={})
        applied = self.request("GET", app_path)
        require(self.candidates(applied) == [], "Builder Apply restored a manually removed candidate")
        require(applied["agent_soul"]["allow_temporary_agents"] is False, "Builder Apply restored temporary permission")
        require(applied["invalid_call_agent_ids"] == [native], "Builder Apply lost the retained invalid token")
        require(
            applied["agent_soul"]["prompt"]["system_prompt"] == edited["prompt"]["system_prompt"],
            "Builder prose was not applied",
        )
        require(applied["config_revision"] != removed["config_revision"], "Builder Apply did not fence old revisions")
        self.check("agent_app:actual_builder_apply_preserves_latest_manual_removal_and_permission")

        # A changed raw token after checkout makes this personal draft stale.
        # Successful Apply consumes the previous personal draft and binding.
        self.request("POST", build_path + "/checkout", payload={"force": True})
        self.stream(
            f"/agent/{agent_id}/chat-messages",
            {
                "inputs": {},
                "query": "Return the fixture success marker.",
                "response_mode": "streaming",
                "draft_type": "debug_build",
            },
        )
        current = self.request("GET", app_path, editor=True)
        changed = copy.deepcopy(current["agent_soul"])
        changed["prompt"]["system_prompt"] = changed["prompt"]["system_prompt"].replace("Protected", "Newer")
        latest = self.full_save(app_path, "agent_app", current, changed, editor=True)
        self.request("POST", build_path + "/apply", payload={}, expected=409)
        self.assert_unchanged(app_path, latest)
        self.check("agent_app:stale_builder_apply_after_raw_token_change_conflicts_without_write")

    @override
    def run(self) -> dict:
        """Return only completed assertions; any blocked mandatory phase fails the full run."""
        self.report["started_at"] = datetime.now(UTC).isoformat()
        try:
            self.login()
            external_a, external_b = self.create_external_candidates()
            native = self.publish_native_candidate()
            for variant in ["agent_app", "workflow"]:
                self.exercise(variant, external_a, external_b)
                path, configured = self.exercise_configuration(variant, native, external_a)
                self.exercise_publication(path, variant, configured)
            self.exercise_runtime_and_builder(native)
            self.report["result"] = "passed"
            return self.report
        except Exception as exc:
            self.report["result"] = "failed"
            # Assertions contain only route/status or fixed contract text, never response bodies.
            self.report["failure_type"] = type(exc).__name__
            if isinstance(exc, AssertionError):
                self.report["failure"] = str(exc)
            raise
        finally:
            self.report["finished_at"] = datetime.now(UTC).isoformat()
            self.client.close()
            self.editor.close()


def main() -> None:
    """Load local fixture coordinates, keep passwords transient and write a sanitized receipt."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--fixture-url", required=True, action="append")
    parser.add_argument("--fixture-config", type=Path, required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--editor-email", required=True)
    parser.add_argument("--password-env", default="COMPOSER_ACCEPTANCE_PASSWORD")
    parser.add_argument("--editor-password-env", default="COMPOSER_EDITOR_ACCEPTANCE_PASSWORD")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require(len(args.fixture_url) == 2, "Exactly two real A2A fixture URLs are required")
    suite = FullConfigAcceptance(
        base_url=args.base_url,
        fixture_config=json.loads(args.fixture_config.read_text()),
        email=args.email,
        password=os.environ[args.password_env],
        editor_email=args.editor_email,
        editor_password=os.environ[args.editor_password_env],
        fixture_urls=args.fixture_url,
    )
    try:
        suite.run()
    finally:
        args.output.write_text(json.dumps(suite.report, indent=2) + "\n")


if __name__ == "__main__":
    main()
