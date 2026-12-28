"""Real-HTTP acceptance for Composer candidate retries on an isolated installation.

Run against a disposable local Flask application with real PostgreSQL and Redis.
All setup and mutations use public Console routes, including login and CSRF. No
admission, service, repository, or persistence dependency is replaced. The two
A2A fixture URLs must expose a trusted HTTPS Agent Card for real Verify/Create.
"""

from __future__ import annotations

import argparse
import base64
import copy
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import httpx


class AcceptanceError(AssertionError):
    """A real HTTP result violated the candidate-operation contract."""


def require(condition: bool, message: str) -> None:
    """Require an observed contract fact without logging credentials or cookies."""
    if not condition:
        raise AcceptanceError(message)


class Acceptance:
    """Drive authentic Console requests and retain a sanitized receipt."""

    def __init__(
        self,
        *,
        base_url: str,
        email: str,
        password: str,
        editor_email: str,
        editor_password: str,
        fixture_urls: list[str],
    ) -> None:
        """Require an explicit local installation; keep authentication out of receipts."""
        require(urlsplit(base_url).hostname in {"127.0.0.1", "localhost"}, "Only a local disposable API is allowed")
        self.client = httpx.Client(base_url=base_url.rstrip("/") + "/console/api", timeout=30, trust_env=False)
        self.editor = httpx.Client(base_url=base_url.rstrip("/") + "/console/api", timeout=30, trust_env=False)
        self.email, self.password, self.fixture_urls = email, password, fixture_urls
        self.editor_email, self.editor_password = editor_email, editor_password
        self.run_id = uuid4().hex
        self.report: dict[str, Any] = {"run_id": self.run_id, "requests": [], "checks": [], "targets": []}

    def request(
        self, method: str, path: str, *, payload: dict | None = None, expected: int = 200, editor: bool = False
    ) -> dict:
        """Send a real request, record method/path/status, and validate its HTTP result."""
        client = self.editor if editor else self.client
        response = client.request(method, path, json=payload)
        self.report["requests"].append(
            {"actor": "B" if editor else "A", "method": method, "path": path, "status": response.status_code}
        )
        value = response.json()
        require(
            response.status_code == expected,
            f"{method} {path}: expected {expected}, got {response.status_code}",
        )
        return value

    def check(self, name: str) -> None:
        """Record only checks whose assertions already passed."""
        self.report["checks"].append(name)

    def login(self) -> None:
        """Obtain the real Console session and use its CSRF cookie on mutations."""
        actors = []
        for label, client, email, password in [
            ("A", self.client, self.email, self.password),
            ("B", self.editor, self.editor_email, self.editor_password),
        ]:
            value = self.request(
                "POST",
                "/login",
                editor=label == "B",
                payload={
                    "email": email,
                    "password": base64.b64encode(password.encode()).decode(),
                    "remember_me": False,
                },
            )
            require(value.get("result") == "success", "Console login did not succeed")
            csrf = client.cookies.get("csrf_token") or client.cookies.get("__Host-csrf_token")
            if not csrf:
                raise AcceptanceError("Console login did not issue a CSRF cookie")
            client.headers["X-CSRF-Token"] = csrf
            profile = self.request("GET", "/account/profile", editor=label == "B")
            actors.append({"label": label, "id": profile["id"]})
        require(actors[0]["id"] != actors[1]["id"], "The editor must be a distinct real account")
        self.report["actors"] = actors
        self.check("two_distinct_real_console_accounts_and_csrf")

    def create_external_candidates(self) -> list[str]:
        """Use real Verify/Create HTTP routes for two distinct A2A fixture endpoints."""
        identifiers = []
        for index, endpoint in enumerate(self.fixture_urls):
            verified = self.request(
                "POST",
                "/external-agents/verify",
                payload={
                    "endpoint": endpoint,
                    "auth_type": "none",
                    "credential_action": "remove",
                },
            )
            create_payload = {
                "verification_id": verified["verification_id"],
                "idempotency_key": f"fixture-{self.run_id}-{index}",
                "metadata": {"name": f"Composer retry fixture {self.run_id[:12]} {index}"},
            }
            created = self.request("POST", "/external-agents", payload=create_payload, expected=201)
            recovered = self.request("POST", "/external-agents", payload=create_payload, expected=201)
            require(recovered["resource_id"] == created["resource_id"], "Create retry duplicated its External asset")
            identifiers.append(created["resource_id"])
        self.check("external_candidates_created_through_verified_routes")
        return identifiers

    def create_target(self, variant: str) -> tuple[str, dict]:
        """Create an Agent App or inline Workflow through ordinary Console APIs."""
        name = f"Composer retry {variant} {self.run_id[:12]}"
        if variant == "agent_app":
            created = self.request("POST", "/agent", payload={"name": name}, expected=201)
            agent_id = created.get("agent_id") or created["id"]
            path = f"/agent/{agent_id}/composer"
        else:
            created = self.request("POST", "/apps", payload={"name": name, "mode": "workflow"}, expected=201)
            app_id = created["id"]
            node_id = "composer-agent"
            self.request(
                "POST",
                f"/apps/{app_id}/workflows/draft",
                payload={
                    "graph": {
                        "nodes": [
                            {
                                "id": node_id,
                                "type": "custom",
                                "position": {"x": 0, "y": 0},
                                "data": {
                                    "type": "agent",
                                    "version": "2",
                                    "agent_node_kind": "dify_agent",
                                    "title": "Composer Agent",
                                },
                            }
                        ],
                        "edges": [],
                    },
                    "features": {},
                },
            )
            path = f"/apps/{app_id}/workflows/draft/nodes/{node_id}/agent-composer"
        state = self.request("GET", path)
        soul = copy.deepcopy(state["agent_soul"])
        soul["prompt"]["system_prompt"] = "Initial task prompt"
        state = self.full_save(path, variant, state, soul)
        self.report["targets"].append({"variant": variant, "path": path})
        return path, state

    @staticmethod
    def candidates(state: dict) -> list[str]:
        """Project persisted ordered candidate identities without assuming display labels."""
        return [item["agent_id"] for item in state["agent_soul"].get("call_agents", [])]

    def full_payload(self, variant: str, state: dict, soul: dict) -> dict:
        """Build the existing full-save shape with the state revision being edited."""
        payload = {
            "variant": variant,
            "save_strategy": "save_to_current_version" if variant == "agent_app" else "node_job_only",
            "agent_soul": soul,
            "expected_config_revision": state["config_revision"],
        }
        if variant == "workflow":
            payload.update(soul_lock={"locked": False}, node_job=state["node_job"])
            if state.get("binding"):
                payload["binding"] = state["binding"]
        return payload

    def full_save(self, path: str, variant: str, state: dict, soul: dict, *, editor: bool = False) -> dict:
        """Commit an ordinary full save using the expected persisted revision."""
        return self.request("PUT", path, payload=self.full_payload(variant, state, soul), editor=editor)

    @staticmethod
    def add_payload(variant: str, candidate: str, revision: str, key: str) -> dict:
        """Represent one stable logical Add; retries retain the original request."""
        return {
            "variant": variant,
            "save_strategy": "add_call_agent",
            "candidate_agent_id": candidate,
            "expected_config_revision": revision,
            "idempotency_key": key,
        }

    def exercise(self, variant: str, candidate_a: str, candidate_b: str) -> None:
        """Prove replay does not restore removed candidates or overwrite newer full edits."""
        path, initial = self.create_target(variant)
        original = self.add_payload(variant, candidate_a, initial["config_revision"], f"{variant}-{self.run_id}-a")
        committed = self.request("PUT", path, payload=original)
        # Discarding this reply models an unknown client result after the real
        # server transaction committed; it does not model a pre-commit outage.
        first_receipt = copy.deepcopy(committed["candidate_operation"])
        require(self.candidates(committed) == [candidate_a], "First Add was not persisted exactly once")
        editor_read = self.request("GET", path, editor=True)
        require(editor_read["config_revision"] == committed["config_revision"], "B did not read the committed Add")
        soul = copy.deepcopy(editor_read["agent_soul"])
        mention = f"[§agent:{candidate_a}:Fixture A§]"
        soul["prompt"]["system_prompt"] = f"Initial task prompt {mention}"
        mentioned = self.full_save(path, variant, editor_read, soul, editor=True)
        soul = copy.deepcopy(mentioned["agent_soul"])
        soul["call_agents"] = []
        removed = self.full_save(path, variant, mentioned, soul, editor=True)
        require(self.candidates(removed) == [], "Explicit removal did not persist")
        require(
            removed["agent_soul"]["prompt"]["system_prompt"].endswith(mention), "Removal rewrote the Prompt reference"
        )
        require(removed["invalid_call_agent_ids"] == [candidate_a], "Removed Prompt reference was not marked invalid")
        recovery_read = self.request("GET", path)
        require(self.candidates(recovery_read) == [], "A's recovery GET restored the removed candidate")
        require(recovery_read["agent_soul"] == removed["agent_soul"], "A's recovery GET returned stale Soul")
        newer = self.request(
            "PUT",
            path,
            payload=self.add_payload(
                variant, candidate_b, recovery_read["config_revision"], f"{variant}-{self.run_id}-b"
            ),
        )
        editor_before_prompt = self.request("GET", path, editor=True)
        require(editor_before_prompt["config_revision"] == newer["config_revision"], "B did not read newer B")
        soul = copy.deepcopy(editor_before_prompt["agent_soul"])
        soul["prompt"]["system_prompt"] = f"Newer prompt must survive original Add replay {mention}"
        latest = self.full_save(path, variant, editor_before_prompt, soul, editor=True)
        require(
            latest["config_revision"] != recovery_read["config_revision"],
            "The interposed B edit did not advance A's recovery-read revision",
        )
        replay = self.request("PUT", path, payload=original)
        require(self.candidates(replay) == [candidate_b], "Replay restored removed A or lost B")
        require(replay["agent_soul"]["prompt"] == latest["agent_soul"]["prompt"], "Replay overwrote newer prompt")
        require(replay["candidate_operation"] == first_receipt, "Replay lost the original operation receipt")
        require(replay["config_revision"] == latest["config_revision"], "Replay mutated the Composer revision")
        require(replay["invalid_call_agent_ids"] == [candidate_a], "Replay lost the invalid reference marker")
        persisted = self.request("GET", path)
        require(
            persisted["agent_soul"] == latest["agent_soul"], "Fresh GET differs from the committed newer configuration"
        )
        self.check(f"{variant}:unknown_response_retry_after_remove_and_newer_edits")

        unknown = self.add_payload(variant, candidate_a, initial["config_revision"], f"{variant}-{self.run_id}-unknown")
        self.request("PUT", path, payload=unknown, expected=409)
        require(
            self.request("GET", path)["agent_soul"] == persisted["agent_soul"], "Unknown stale operation mutated state"
        )
        self.check(f"{variant}:unknown_stale_key_conflicts_without_mutation")

        stale_full = self.full_payload(variant, persisted, copy.deepcopy(persisted["agent_soul"]))
        stale_full["agent_soul"]["prompt"]["system_prompt"] = "Stale full save must not win"
        added = self.request(
            "PUT",
            path,
            payload=self.add_payload(
                variant, candidate_a, persisted["config_revision"], f"{variant}-{self.run_id}-a-again"
            ),
        )
        self.request("PUT", path, payload=stale_full, expected=409, editor=True)
        current = self.request("GET", path)
        require(current["agent_soul"] == added["agent_soul"], "Stale full save overwrote newer Add")
        require(
            set(self.candidates(current)) == {candidate_a, candidate_b}, "New Add disappeared after stale full save"
        )
        self.check(f"{variant}:stale_full_save_after_newer_add_conflicts")

        missing_revision = self.full_payload(variant, current, copy.deepcopy(current["agent_soul"]))
        missing_revision.pop("expected_config_revision")
        self.request("PUT", path, payload=missing_revision, expected=409)
        require(self.request("GET", path)["agent_soul"] == current["agent_soul"], "Legacy managed save mutated state")
        self.check(f"{variant}:managed_full_save_requires_revision")

        final_soul = copy.deepcopy(current["agent_soul"])
        final_soul["call_agents"] = []
        final = self.full_save(path, variant, current, final_soul, editor=True)
        require(self.candidates(final) == [], "Final explicit removal failed")
        self.request("PUT", path, payload=stale_full, expected=409, editor=True)
        missing_after_remove = self.full_payload(variant, final, copy.deepcopy(final_soul))
        missing_after_remove.pop("expected_config_revision")
        self.request("PUT", path, payload=missing_after_remove, expected=409, editor=True)
        final_replay = self.request("PUT", path, payload=original)
        require(self.candidates(final_replay) == [], "Final removal was undone by replay")
        require(
            final_replay["config_revision"] == final["config_revision"], "Replay advanced revision after final removal"
        )
        require(
            final_replay["invalid_call_agent_ids"] == [candidate_a], "Final replay lost the unresolved Prompt reference"
        )
        self.check(f"{variant}:final_removal_keeps_revision_gate_and_original_receipt")
        self.report["targets"][-1].update(
            final_revision=final["config_revision"],
            candidate_a=candidate_a,
            candidate_b=candidate_b,
            final_agent_id=final["agent"]["id"],
            binding_id=(final.get("binding") or {}).get("id"),
            recovery_read_revision=recovery_read["config_revision"],
            interposed_editor_revision=latest["config_revision"],
            original_operation_receipt=first_receipt,
            final_prompt=final["agent_soul"]["prompt"]["system_prompt"],
            final_invalid_call_agent_ids=final["invalid_call_agent_ids"],
        )

        with httpx.Client(base_url=str(self.client.base_url), trust_env=False) as anonymous:
            response = anonymous.put(path, json=original)
            require(response.status_code in {401, 403}, "Anonymous Add bypassed Console admission")
        self.check(f"{variant}:anonymous_candidate_write_denied")

    def run(self) -> dict:
        """Run both authentic Parent configuration paths and return only proven facts."""
        self.report["started_at"] = datetime.now(UTC).isoformat()
        try:
            self.login()
            candidate_a, candidate_b = self.create_external_candidates()
            for variant in ["agent_app", "workflow"]:
                self.exercise(variant, candidate_a, candidate_b)
            self.report["result"] = "passed"
            return self.report
        except Exception:
            self.report["result"] = "failed"
            raise
        finally:
            self.report["finished_at"] = datetime.now(UTC).isoformat()
            self.client.close()
            self.editor.close()


def main() -> None:
    """Read local fixture coordinates and a transient password, then write a receipt."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--fixture-url", required=True, action="append")
    parser.add_argument("--email", required=True)
    parser.add_argument("--editor-email", required=True)
    parser.add_argument("--password-env", default="COMPOSER_ACCEPTANCE_PASSWORD")
    parser.add_argument("--editor-password-env", default="COMPOSER_EDITOR_ACCEPTANCE_PASSWORD")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require(len(args.fixture_url) == 2, "Exactly two real A2A fixture URLs are required")
    suite = Acceptance(
        base_url=args.base_url,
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
