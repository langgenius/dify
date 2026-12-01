#!/usr/bin/env bash
set -euo pipefail

template_name="${1:?expected E2B template name}"
shift
commit="$(git rev-parse HEAD)"
# Both publishing workflows hold the same concurrency group until tagging completes.
payload="$(jq -n --arg target "$template_name:default" --args \
  '{target: $target, tags: ($ARGS.positional | unique)}' -- "$commit" "$@")"

response="$(curl --fail-with-body --silent --show-error \
  --header "X-API-Key: ${E2B_API_KEY:?}" --json "$payload" \
  "https://api.${E2B_DOMAIN:-e2b.app}/templates/tags")"

jq -er --argjson request "$payload" '
  select(.buildID and (($request.tags - .tags) | length == 0))
  | "Assigned tags \(.tags | join(", ")) to E2B build \(.buildID)"
' <<< "$response"
