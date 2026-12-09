# Automate workspace skill imports

An integration can download a versioned skill package from a registry and
upload it to a Dify workspace. The package must be a ZIP containing a valid
`SKILL.md` and its supporting files. Import creates or overwrites a draft. Publication is
a separate operation.

## Authentication and permissions

Send an account bearer token in the `Authorization` header. A personal access
token (PAT) must include the target workspace in its workspace scope. The
OAuth account bearer uses the OpenAPI `workspace:read` and `workspace:write`
scope checks. Both credential types act with the account's current workspace
membership and permissions.

| Operations | Authorization in the workspace |
| --- | --- |
| List, describe, list versions, and export | Skill view permission |
| Create or overwrite a draft | Skill edit permission and editor, administrator, or owner role |
| Publish a draft | Skill publish permission and editor, administrator, or owner role |

Use your deployment's API origin in `DIFY_API_ORIGIN` (without a trailing
slash). Set `DIFY_WORKSPACE_ID` to the destination workspace ID and load
`DIFY_TOKEN` from your integration's secret store.

```bash
SKILLS_URL="${DIFY_API_ORIGIN}/openapi/v1/workspaces/${DIFY_WORKSPACE_ID}/skills"
```

## Create a draft from a ZIP

Upload the package as the `archive` multipart field. Dify returns HTTP `201`
with the new skill `id` and `draft_hash`. Save the `id` to address the same skill
on future imports. A create request for a skill name that already exists returns
HTTP `409` (`skill_name_conflict`).

```bash
curl --fail-with-body --silent --show-error "${SKILLS_URL}/imports" \
  --header "Authorization: Bearer ${DIFY_TOKEN}" \
  --form 'archive=@my-skill.zip;type=application/zip'
```

## Update an existing draft

Read `GET ${SKILLS_URL}/${SKILL_ID}` for the current `draft_hash`. Compare the
current draft with the state your integration expects before overwriting it. To
review the current files, download `GET ${SKILLS_URL}/${SKILL_ID}/archive`.

Set `SKILL_ID` to the existing skill `id` and `DRAFT_HASH` to the hash from the
draft you checked. Multipart non-file fields are JSON values, so the quotes
around these strings are sent in the request. A successful overwrite returns
HTTP `200` and the new `draft_hash`.

```bash
curl --fail-with-body --silent --show-error "${SKILLS_URL}/imports" \
  --header "Authorization: Bearer ${DIFY_TOKEN}" \
  --form 'archive=@my-skill.zip;type=application/zip' \
  --form-string "skill_id=\"${SKILL_ID}\"" \
  --form-string "draft_hash=\"${DRAFT_HASH}\""
```

On HTTP `409` (`draft_changed`), read the current draft and reconcile the
changes before retrying. Keep `draft_hash` opaque. Its timestamp has
one-second precision, so edits within the same second can share a hash.

## Publish the reviewed draft

Publication uses the current draft at request time. The version name and note
are optional. The response contains the new version's `id` and
`version_number`. Use `GET ${SKILLS_URL}/${SKILL_ID}/versions` to inspect
published versions. Supply `version_id` to the archive endpoint to export a
particular published version.

```bash
curl --fail-with-body --silent --show-error "${SKILLS_URL}/${SKILL_ID}:publish" \
  --header "Authorization: Bearer ${DIFY_TOKEN}" \
  --header 'Content-Type: application/json' \
  --data '{"version_name":"v1.2.0"}'
```

The source registry's version and its mapping to Dify skill and version IDs
belong in the external integration's records.

See the [OpenAPI reference](../api/openapi/markdown/openapi-openapi.md) for
request and response fields.
