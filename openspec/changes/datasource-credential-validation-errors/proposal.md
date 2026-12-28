# Proposal

## Why

Credential validation errors for installed datasource plugins currently collapse into a generic parameter error. The Console needs to tell users when to check their credentials, wait before retrying, or retry after validation becomes available.

## What Changes

- Give API-key credential creation and updates distinct outcomes for a provider-reported validation failure, a typed rate limit, and a validation attempt without reliable confirmation.
- Show a localized primary explanation for each outcome. Allow a safe provider message for a known validation failure and surface the server request identifier when available.
- Keep this change within provider validation for installed datasource plugins. Legacy bearer bindings, OAuth, other plugin categories, and local duplicate-name and missing-credential handling are outside the scope of the change.

## Capabilities

### Modified Capabilities

- `openspec/specs/credential-management/spec.md`

## Impact

Console clients that read the generic parameter error for provider validation will receive the documented outcome instead. Successful creation and credential updates continue to require provider confirmation. A name-only update keeps the existing credential values without calling the provider.
