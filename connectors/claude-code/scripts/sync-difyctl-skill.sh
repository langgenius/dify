#!/bin/sh
# sync-difyctl-skill.sh: copy the repository's difyctl skill into this plugin.
#
# The difyctl skill lives in skills/difyctl at the root of langgenius/dify.
# Claude Code and Codex fetch only connectors/claude-code (a sparse checkout),
# so the plugin ships its own copy. Run this after any change to skills/difyctl;
# scripts/check_manifests.py fails while the copy differs.
#
# usage: sh scripts/sync-difyctl-skill.sh
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
SOURCE="$ROOT/../../skills/difyctl"
[ -f "$SOURCE/SKILL.md" ] || { echo "not found: $SOURCE (run inside a langgenius/dify checkout)" >&2; exit 1; }

rm -rf "$ROOT/skills/difyctl"
cp -R "$SOURCE" "$ROOT/skills/difyctl"
echo "synced skills/difyctl from $(cd "$SOURCE" && pwd)"
