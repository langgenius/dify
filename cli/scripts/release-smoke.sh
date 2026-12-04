#!/usr/bin/env bash
# scripts/release-smoke.sh <bin> — run a built binary on this runner and check that
# `install skills` writes exactly the skill tree in skills/difyctl.

set -euo pipefail

_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "${_dir}/lib/common.sh"

bin="${1:?usage: release-smoke.sh <bin>}"
skill_dir="$(cd "$(cli::root)/.." && pwd)/skills/difyctl"
out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT

"$bin" version
"$bin" install skills "$out"
diff -r "${out}/difyctl" "$skill_dir"

# Self-upgrade: a copy reinstalls its own version from a loopback release host
# serving this build's binary and checksums file, then still runs.
naming() { node "${_dir}/release-naming.mjs" "$@"; }
version="$("$bin" version | node -pe "JSON.parse(require('fs').readFileSync(0, 'utf8')).client.version")"
release_dir="${out}/release/releases/download/${version}"
mkdir -p "$release_dir"
cp "$bin" "$(dirname "$bin")/$(naming checksums "$version")" "$release_dir/"
mkdir -p "${out}/bin"
copy="${out}/bin/difyctl"
cp "$bin" "$copy"
port="${DIFYCTL_SMOKE_PORT:-18765}"
python3 -m http.server --bind 127.0.0.1 --directory "${out}/release" "$port" >/dev/null 2>&1 &
server=$!
trap 'kill "$server" 2>/dev/null; rm -rf "$out"' EXIT
for _ in $(seq 50); do
    curl -fs "http://127.0.0.1:${port}/" >/dev/null && break
    sleep 0.1
done
DIFYCTL_RELEASE_BASE="http://127.0.0.1:${port}" "$copy" upgrade --version "$version"
"$copy" version
