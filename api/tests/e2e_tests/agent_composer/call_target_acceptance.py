"""Real Console acceptance for Call Agent discovery, saved references and safe Cards.

Use a disposable API, migrated PostgreSQL, Redis, two trusted HTTPS A2A peers,
an Owner and Editor in one workspace, and a real Owner in another workspace.
The explicit disconnect fixture helper changes only a task-owned asset's stored
connection state; all assertions use the ordinary product read endpoints.
"""

from __future__ import annotations

import argparse
import base64
import copy
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import override
from urllib.parse import urlencode
from uuid import uuid4

import httpx

from tests.e2e_tests.agent_composer.candidate_retry_acceptance import require
from tests.e2e_tests.agent_composer.full_config_acceptance import FullConfigAcceptance

_PRIVATE_KEYS = frozenset(
    {
        "agent_soul",
        "config_snapshot",
        "system_prompt",
        "config_note",
        "env",
        "secret_refs",
        "credential",
        "credential_ref",
        "credential_ciphertext",
        "api_key",
        "auth_token",
        "password",
    }
)


class CallTargetAcceptance(FullConfigAcceptance):
    """Read targets through both real Parent owners without executing a child."""

    def __init__(self, *, foreign_email: str, foreign_password: str, disconnect_helper: Path, **kwargs) -> None:
        """Require a separate identity and an explicit isolated-state fixture helper."""
        super().__init__(**kwargs)
        require(disconnect_helper.is_file(), "An explicit task-owned disconnect fixture helper is required")
        self.disconnect_helper = disconnect_helper
        self.foreign_email, self.foreign_password = foreign_email, foreign_password
        self.reference_names: dict[tuple[str, str, str], str] = {}
        self.external_connection_id: str | None = None
        self.foreign = httpx.Client(base_url=str(self.client.base_url), timeout=30, trust_env=False)
        self.report.update(
            cards=[],
            reference_observations=[],
            limitations=[
                "Community fixture has no Enterprise per-resource ACL backend; native use-without-edit and "
                "in-tenant revocation require separate policy fixture tests.",
                "Transient repository failures require separate service/controller failure-path tests.",
            ],
            disconnected_setup="Explicit isolated fixture helper; no public disconnect mutation endpoint is claimed.",
        )

    def foreign_request(self, method: str, path: str, *, payload: dict | None = None, expected: int = 200) -> dict:
        """Use the third account's actual HTTP session and retain no response body in errors."""
        response = self.foreign.request(method, path, json=payload)
        self.report["requests"].append({"actor": "C", "method": method, "path": path, "status": response.status_code})
        require(response.status_code == expected, f"C {method} {path}: expected {expected}, got {response.status_code}")
        return response.json()

    def login_foreign(self) -> None:
        """Authenticate a distinct real account and verify its workspace differs."""
        response = self.foreign_request(
            "POST",
            "/login",
            payload={
                "email": self.foreign_email,
                "password": base64.b64encode(self.foreign_password.encode()).decode(),
            },
        )
        require(response.get("result") == "success", "Foreign Console login did not succeed")
        csrf = self.foreign.cookies.get("csrf_token") or self.foreign.cookies.get("__Host-csrf_token")
        require(bool(csrf), "Foreign Console login did not issue CSRF")
        if csrf is None:
            raise AssertionError("Foreign Console CSRF is absent")
        self.foreign.headers["X-CSRF-Token"] = csrf
        profile = self.foreign_request("GET", "/account/profile")
        workspace = self.foreign_request("GET", "/workspaces/current/summary")
        local = self.request("GET", "/workspaces/current/summary")
        require(workspace["id"] != local["id"], "C must belong to a distinct workspace")
        require(all(actor["id"] != profile["id"] for actor in self.report["actors"]), "C is not a distinct account")
        self.report["foreign_actor"] = {"id": profile["id"], "workspace_id": workspace["id"]}
        self.report["workspace_id"] = local["id"]
        self.check("three_distinct_authenticated_accounts_and_two_workspaces")

    @staticmethod
    def targets(page: dict) -> set[tuple[str, str]]:
        """Project the stable typed identity independently of labels and pagination."""
        return {(item["target"]["kind"], item["target"]["id"]) for item in page["items"]}

    def references(self, path: str, expected: dict[tuple[str, str], str]) -> dict:
        """Read saved references independently of candidate-list membership."""
        value = self.request("GET", path + "/call-agents/references")
        actual = {(item["target"]["kind"], item["target"]["id"]): item["state"] for item in value["items"]}
        require(actual == expected, "Saved reference status did not match the authoritative asset state")
        for item in value["items"]:
            key = (path, item["target"]["kind"], item["target"]["id"])
            if item["state"] == "available" and item.get("name"):
                self.reference_names.setdefault(key, item["name"])
            if item["state"] in {"disabled", "not_connected"}:
                require(bool(item.get("name")), "Known disabled/disconnected reference lost its retained label")
                require(item["name"] == self.reference_names.get(key), "Unavailable reference changed its saved label")
        self.report["reference_observations"].append({"path": path, "items": value["items"]})
        return value

    def card(self, path: str, kind: str, identifier: str, *, editor: bool = False) -> dict:
        """Validate a safe presentation Card before retaining any public metadata."""
        value = self.request("GET", f"{path}/call-agents/{kind}/{identifier}/card", editor=editor)
        require(value["target"] == {"kind": kind, "id": identifier}, "Card changed target identity")
        require(isinstance(value["can_edit"], bool), "Card omitted edit capability")

        def walk(item) -> None:
            if isinstance(item, dict):
                require(not (_PRIVATE_KEYS & set(item)), "Card exposed raw Soul or credential fields")
                for child in item.values():
                    walk(child)
            elif isinstance(item, list):
                for child in item:
                    walk(child)

        walk(value)
        encoded = json.dumps(value)
        require("PRIVATE_PROMPT_SENTINEL" not in encoded, "Card exposed a raw private Prompt")
        require("PRIVATE_NOTE_SENTINEL" not in encoded, "Card exposed a raw private config note")
        require("draft_material" not in encoded, "Card mixed in dirty draft inputs")
        self.report["cards"].append(
            {
                "path": path,
                "target": value["target"],
                "version_id": value["card"]["version_id"],
                "can_edit": value["can_edit"],
            }
        )
        return value

    def native(self) -> tuple[str, str, dict]:
        """Create a published input contract and a deliberately different unpublished draft."""
        path, state = self.create_target("agent_app")
        soul = copy.deepcopy(state["agent_soul"])
        soul["prompt"]["system_prompt"] = "PRIVATE_PROMPT_SENTINEL published"
        soul["config_note"] = "PRIVATE_NOTE_SENTINEL published"
        soul["app_variables"] = [{"name": "published_material", "type": "string", "required": True}]
        state = self.full_save(path, "agent_app", state, soul)
        identifier = state["agent"]["id"]
        published = self.request("POST", f"/agent/{identifier}/publish", payload={})
        version_id = published["active_config_snapshot_id"]
        soul = copy.deepcopy(state["agent_soul"])
        soul["prompt"]["system_prompt"] = "PRIVATE_PROMPT_SENTINEL dirty draft"
        soul["config_note"] = "PRIVATE_NOTE_SENTINEL dirty draft"
        soul["app_variables"] = [{"name": "draft_material", "type": "number", "required": False}]
        dirty = self.full_save(path, "agent_app", state, soul)
        self.report["native_candidate"] = {"agent_id": identifier, "version_id": version_id, "composer": path}
        return path, version_id, dirty

    def foreign_target(self) -> str:
        """Create a real published target in C's tenant for opaque non-disclosure checks."""
        created = self.foreign_request(
            "POST", "/agent", payload={"name": f"Foreign target {self.run_id}"}, expected=201
        )
        identifier = created.get("agent_id") or created["id"]
        path = f"/agent/{identifier}/composer"
        state = self.foreign_request("GET", path)
        self.foreign_request(
            "PUT", path, payload=self.full_payload("agent_app", state, copy.deepcopy(self.fixture_config["agent_soul"]))
        )
        self.foreign_request("POST", f"/agent/{identifier}/publish", payload={})
        self.report["foreign_target"] = {"id": identifier, "workspace_id": self.report["foreign_actor"]["workspace_id"]}
        return identifier

    def exercise_parents(
        self, native: str, version_id: str, external: str, foreign: str, unpublished: str
    ) -> list[str]:
        """Read the same targets from Agent App and inline Workflow owners."""
        paths = []
        for variant in ["agent_app", "workflow"]:
            path, state = self.create_target(variant)
            parent = state["agent"]["id"]
            if variant == "agent_app":
                self.request("POST", f"/agent/{parent}/publish", payload={})
            soul = copy.deepcopy(state["agent_soul"])
            soul["call_agents"] = [{"kind": "dify", "agent_id": native}, {"kind": "external", "agent_id": external}]
            saved = self.full_save(path, variant, state, soul)
            paths.append(path)
            candidates = self.request(
                "GET", path + "/call-agents?" + urlencode({"kind": "dify", "keyword": self.run_id[:12]})
            )
            keys = self.targets(candidates)
            require(all(kind == "dify" for kind, _identifier in keys), "Native kind filter returned another kind")
            require(("dify", native) in keys, "Published target with dirty draft disappeared from candidates")
            require(("dify", parent) not in keys, "Parent selected itself")
            require(("dify", unpublished) not in keys, "Unpublished native target became callable")
            require(("dify", foreign) not in keys, "Foreign target leaked into candidates")
            require(candidates["can_connect_external"] is True, "Owner lost existing BYOA connect capability")
            editor_page = self.request("GET", path + "/call-agents?kind=external", editor=True)
            require(
                all(kind == "external" for kind, _identifier in self.targets(editor_page)),
                "External kind filter failed",
            )
            require(("external", external) in self.targets(editor_page), "Editor could not use a workspace External")
            require(editor_page["can_connect_external"] is False, "Editor incorrectly received BYOA connect capability")
            card = self.card(path, "dify", native)
            require(card["can_edit"] is True, "Native owner lost existing edit capability")
            require(card["card"]["version_id"] == version_id, "Native Card did not use the published snapshot")
            require(
                "published_material" in json.dumps(card["card"]["inputs"]), "Native Card lost published input contract"
            )
            self.card(path, "dify", native, editor=True)
            external_card = self.card(path, "external", external, editor=True)
            require(
                external_card["can_edit"] is False,
                "Editor gained External management",
            )
            require(
                external_card["card"]["version_id"] == self.external_connection_id,
                "External Card did not use the saved immutable connection",
            )
            for kind, identifier in [("dify", foreign), ("dify", str(uuid4())), ("dify", parent)]:
                opaque = self.request("GET", f"{path}/call-agents/{kind}/{identifier}/card", expected=404)
                require("card" not in opaque and "agent_soul" not in opaque, "Opaque denial exposed resource details")
                require("Foreign target " not in json.dumps(opaque), "Foreign denial exposed the target name")
            miss = self.request(
                "GET", path + "/call-agents?" + urlencode({"keyword": f"absent-{self.run_id}", "limit": 1})
            )
            require(miss["items"] == [], "The negative search did not filter the page")
            self.references(path, {("dify", native): "available", ("external", external): "available"})
            require(
                self.request("GET", path)["agent_soul"] == saved["agent_soul"],
                "Read endpoints mutated the saved config",
            )
            self.check(f"{variant}:dirty_published_discovery_safe_cards_self_foreign_and_filtered_reference_separation")
        return paths

    def status(
        self, paths: list[str], native: str, external: str, external_state: str, native_state: str = "available"
    ) -> None:
        """Observe identical persisted status semantics for both Parent surfaces."""
        for path in paths:
            self.references(path, {("dify", native): native_state, ("external", external): external_state})
            if external_state != "available":
                page = self.request("GET", path + "/call-agents?kind=external")
                require(("external", external) not in self.targets(page), "Unavailable External remained selectable")
                self.request("GET", f"{path}/call-agents/external/{external}/card", expected=404)
        self.check(f"both_parents:reference_state_{native_state}_{external_state}_retained")

    def delete_native(self, identifier: str) -> None:
        """Use the actual deletion endpoint without trying to parse an empty HTTP 204."""
        path = f"/agent/{identifier}"
        response = self.client.delete(path)
        self.report["requests"].append({"actor": "A", "method": "DELETE", "path": path, "status": response.status_code})
        require(response.status_code == 204, "Native target deletion failed")

    @override
    def run(self) -> dict:
        """Complete authoritative reads; unrelated policy failure paths remain explicitly scoped."""
        self.report["started_at"] = datetime.now(UTC).isoformat()
        try:
            self.login()
            self.login_foreign()
            external, _other = self.create_external_candidates()
            external_detail = self.request("GET", f"/external-agents/{external}")
            self.external_connection_id = external_detail["connection"]["revision_id"]
            native_path, version_id, dirty = self.native()
            native = dirty["agent"]["id"]
            foreign = self.foreign_target()
            _unpublished_path, unpublished = self.create_target("agent_app")
            paths = self.exercise_parents(native, version_id, external, foreign, unpublished["agent"]["id"])
            self.request("POST", f"/agent/{unpublished['agent']['id']}/publish", payload={})
            for path in paths:
                seen = set()
                for page in range(1, 11):
                    result = self.request(
                        "GET",
                        path
                        + "/call-agents?"
                        + urlencode({"kind": "dify", "keyword": self.run_id[:12], "page": page, "limit": 1}),
                    )
                    keys = self.targets(result)
                    require(
                        len(result["items"]) <= 1 and not (seen & keys), "Pagination duplicated or overfilled a page"
                    )
                    require(isinstance(result["has_more"], bool), "Pagination omitted has_more")
                    if page == 1:
                        require(result["has_more"] is True, "Two published targets did not produce another page")
                    seen |= keys
                    if not result["has_more"]:
                        break
                else:
                    raise AssertionError("Candidate pagination did not terminate")
                require(
                    {("dify", native), ("dify", unpublished["agent"]["id"])} <= seen,
                    "Pagination lost published targets",
                )
                self.references(path, {("dify", native): "available", ("external", external): "available"})
            self.check("both_parents:typed_pagination_and_has_more_preserve_saved_reference_state")
            verify = self.request(
                "POST",
                "/external-agents/verify",
                payload={"endpoint": self.fixture_urls[0], "auth_type": "none", "credential_action": "remove"},
            )
            self.request(
                "POST",
                "/external-agents/verify",
                editor=True,
                expected=403,
                payload={"endpoint": self.fixture_urls[0], "auth_type": "none", "credential_action": "remove"},
            )
            self.request(
                "POST",
                "/external-agents",
                editor=True,
                expected=403,
                payload={
                    "verification_id": verify["verification_id"],
                    "idempotency_key": f"denied-{self.run_id}",
                    "metadata": {"name": "Denied fixture"},
                },
            )
            self.check("editor_can_use_existing_external_but_real_verify_and_create_are_forbidden")
            # A new publication changes Card and resolution version, while mere draft edits did not.
            soul = copy.deepcopy(dirty["agent_soul"])
            soul["app_variables"] = [{"name": "published_material", "type": "string", "required": False}]
            latest = self.full_save(native_path, "agent_app", dirty, soul)
            published = self.request("POST", f"/agent/{native}/publish", payload={})
            newer = published["active_config_snapshot_id"]
            self.report["native_current_published_version_id"] = newer
            require(newer != version_id, "New native publication did not create a new snapshot")
            for path in paths:
                require(
                    self.card(path, "dify", native)["card"]["version_id"] == newer,
                    "Card did not resolve current publication",
                )
            self.check("both_parents:current_publication_changes_resolution_without_draft_card_mixing")
            self.request("PUT", f"/external-agents/{external}/enabled", payload={"enabled": False})
            self.status(paths, native, external, "disabled")
            self.request("PUT", f"/external-agents/{external}/enabled", payload={"enabled": True})
            self.status(paths, native, external, "available")
            seeded = subprocess.run(
                [sys.executable, str(self.disconnect_helper), external], capture_output=True, check=False
            )
            require(seeded.returncode == 0, "Explicit isolated disconnect fixture setup failed")
            self.status(paths, native, external, "not_connected")
            self.delete_native(native)
            self.status(paths, native, external, "not_connected", "deleted")
            for path in paths:
                self.request("GET", f"{path}/call-agents/dify/{native}/card", expected=404)
                require(
                    len(self.request("GET", path)["agent_soul"]["call_agents"]) == 2,
                    "Invalid references were auto-removed",
                )
            self.report["native_last_revision"] = latest["config_revision"]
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
            self.foreign.close()


def main() -> None:
    """Read transient credentials and an explicit isolated-state helper; retain a sanitized receipt."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--fixture-url", required=True, action="append")
    parser.add_argument("--fixture-config", type=Path, required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--editor-email", required=True)
    parser.add_argument("--foreign-email", required=True)
    parser.add_argument("--disconnect-helper", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require(len(args.fixture_url) == 2, "Exactly two real HTTPS A2A peers are required")
    suite = CallTargetAcceptance(
        base_url=args.base_url,
        fixture_config=json.loads(args.fixture_config.read_text()),
        fixture_urls=args.fixture_url,
        email=args.email,
        editor_email=args.editor_email,
        foreign_email=args.foreign_email,
        disconnect_helper=args.disconnect_helper,
        password=os.environ["COMPOSER_ACCEPTANCE_PASSWORD"],
        editor_password=os.environ["COMPOSER_EDITOR_ACCEPTANCE_PASSWORD"],
        foreign_password=os.environ["COMPOSER_FOREIGN_ACCEPTANCE_PASSWORD"],
    )
    try:
        suite.run()
    finally:
        args.output.write_text(json.dumps(suite.report, indent=2) + "\n")


if __name__ == "__main__":
    main()
