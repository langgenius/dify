#!/usr/bin/env python3
"""Check that the Claude Code and Codex manifests, the release tag, the difyctl pin and the difyctl skill copy agree.

usage: python3 scripts/check_manifests.py    (exit 1 and a list when something differs)
"""
import json
import re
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
# Codex only reads a marketplace file at the repository root, so that one lives outside this folder.
claude_market, codex_market = load(".claude-plugin/marketplace.json"), load("../../.agents/plugins/marketplace.json")


def same(label, a, b):
    if a != b:
        errors.append(f"{label}: {a!r} != {b!r}")


for key in ("name", "version", "author", "homepage", "repository", "license", "keywords", "skills"):
    same(f"plugin.json {key}", claude.get(key), codex.get(key))
ui = codex.get("interface", {})
same("display name", claude.get("displayName"), ui.get("displayName"))
same("publisher", claude.get("author", {}).get("name"), ui.get("developerName"))
same("privacy URL", claude.get("privacyPolicyUrl"), ui.get("privacyPolicyURL"))
same("terms URL", claude.get("termsOfServiceUrl"), ui.get("termsOfServiceURL"))
same("marketplace name", claude_market.get("name"), codex_market.get("name"))
same("marketplace plugins", [p["name"] for p in claude_market["plugins"]], [p["name"] for p in codex_market["plugins"]])
# Released installs follow a Dify release tag, never main: both marketplace entries fetch
# this folder of langgenius/dify at the same release tag (x.y.z, as Dify tags its releases).
PLUGIN_PATH = "connectors/claude-code"
TAG = re.compile(r"\d+\.\d+\.\d+")
refs = set()
# Full https URL: the owner/repo shorthand makes Claude Code fetch over SSH, which fails without a GitHub SSH key.
REPO_URL = "https://github.com/langgenius/dify.git"
for label, market, url in (("claude", claude_market, REPO_URL), ("codex", codex_market, REPO_URL)):
    for p in market["plugins"]:
        if label == "claude":
            same(f"marketplace version of {p['name']}", p.get("version"), claude.get("version"))
        src = p.get("source")
        if not isinstance(src, dict) or src.get("source") != "git-subdir":
            errors.append(f"{label} marketplace source of {p['name']}: must be a git-subdir source pinned to a Dify release tag")
            continue
        same(f"{label} marketplace source.url of {p['name']}", src.get("url"), url)
        same(f"{label} marketplace source.path of {p['name']}", src.get("path"), PLUGIN_PATH)
        if not TAG.fullmatch(str(src.get("ref"))):
            errors.append(f"{label} marketplace source.ref of {p['name']}: {src.get('ref')!r} is not a Dify release tag (x.y.z)")
        refs.add(src.get("ref"))
if len(refs) > 1:
    errors.append(f"marketplace refs differ between Claude Code and Codex: {sorted(map(str, refs))}")

# The plugin ships a copy of the repository's difyctl skill; it must match.
upstream = ROOT.parent.parent / "skills" / "difyctl"
if upstream.is_dir():
    def tree(base):
        return {str(f.relative_to(base)): f.read_bytes() for f in sorted(base.rglob("*")) if f.is_file()}
    if tree(upstream) != tree(ROOT / "skills" / "difyctl"):
        errors.append("skills/difyctl differs from the repository's skills/difyctl: run sh scripts/sync-difyctl-skill.sh")

# The difyctl the plugin installs: one checked build for every platform it supports.
sys.path.insert(0, str(ROOT / "scripts"))
import difyctl_setup  # noqa: E402
if set(difyctl_setup.HASHES) != {"darwin-arm64", "darwin-x64", "linux-arm64", "linux-x64", "windows-x64"}:
    errors.append(f"difyctl_setup.HASHES: platforms {sorted(difyctl_setup.HASHES)}")
for target, digest in difyctl_setup.HASHES.items():
    if len(digest) != 64 or digest.strip("0123456789abcdef"):
        errors.append(f"difyctl_setup.HASHES[{target}]: not a SHA-256")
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
print(f"OK: {claude['name']} {claude['version']}, manifests agree, Dify tag {', '.join(sorted(map(str, refs)))}, difyctl {difyctl_setup.PIN}")
