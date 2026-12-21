#!/usr/bin/env python3
"""Check that the Claude Code and Codex manifests and marketplace files agree.

Versions, the difyctl checksums and the difyctl skill are written by release/build.py,
which checks them on the built plugin, so the source holds none of them.

usage: python3 scripts/check_manifests.py    (exit 1 and a list when something differs)
"""

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
errors = []


def load(path):
    try:
        return json.loads((ROOT / path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        sys.exit(f"{path}: {e}")


claude, codex = load(".claude-plugin/plugin.json"), load(".codex-plugin/plugin.json")
# Each app reads its marketplace file from the repository root.
claude_market, codex_market = (
    load("../../.claude-plugin/marketplace.json"),
    load("../../.agents/plugins/marketplace.json"),
)


def same(label, a, b):
    if a != b:
        errors.append(f"{label}: {a!r} != {b!r}")


for label, manifest in (("claude", claude), ("codex", codex)):
    if "version" in manifest:
        errors.append(f"{label} plugin.json: remove version, release/build.py writes it")
for key in ("name", "author", "homepage", "repository", "license", "keywords", "skills"):
    same(f"plugin.json {key}", claude.get(key), codex.get(key))
ui = codex.get("interface", {})
same("display name", claude.get("displayName"), ui.get("displayName"))
same("publisher", claude.get("author", {}).get("name"), ui.get("developerName"))
same("privacy URL", claude.get("privacyPolicyUrl"), ui.get("privacyPolicyURL"))
same("terms URL", claude.get("termsOfServiceUrl"), ui.get("termsOfServiceURL"))
same("marketplace name", claude_market.get("name"), codex_market.get("name"))
same("marketplace plugins", [p["name"] for p in claude_market["plugins"]], [p["name"] for p in codex_market["plugins"]])
# Both apps install the plugin the release workflow publishes to one branch.
# Full https URL: the owner/repo shorthand makes Claude Code fetch over SSH, which fails without a GitHub SSH key.
EXPECTED_SOURCE = {
    "source": "git-subdir",
    "url": "https://github.com/langgenius/dify.git",
    "path": "connectors/agent-plugin",
    "ref": "agent-plugin-stable",
}
for label, market in (("claude", claude_market), ("codex", codex_market)):
    for p in market["plugins"]:
        same(f"{label} marketplace source of {p['name']}", p.get("source"), EXPECTED_SOURCE)
        if "version" in p:
            errors.append(f"{label} marketplace entry {p['name']}: remove version, plugin.json holds it")
for key in ("composerIcon", "logo"):
    if not (ROOT / ui.get(key, "missing")).is_file():
        errors.append(f"codex interface.{key}: file not found")
for skill in sorted((ROOT / "skills").iterdir()):
    text = (skill / "SKILL.md").read_text(encoding="utf-8")
    if f"\nname: {skill.name}\n" not in text:
        errors.append(f"skills/{skill.name}: name in SKILL.md differs from the folder")
    if "CLAUDE_PLUGIN_ROOT" in text and "references/codex.md" not in text:
        errors.append(f"skills/{skill.name}: uses CLAUDE_PLUGIN_ROOT without pointing Codex to references/codex.md")

if errors:
    print("\n".join(errors))
    sys.exit(1)
print(f"OK: {claude['name']}, manifests agree, both marketplaces install {EXPECTED_SOURCE['ref']}")
