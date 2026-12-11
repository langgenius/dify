# Proposal

## Why

Plugin tool and trigger credentials return masked secret values (the first and last characters around asterisks). A form that cannot tell whether a secret changed resubmits those masked values, and the server keeps a stored secret only when it receives the legacy hidden placeholder. Generated contracts also type credential values as unknown, so clients cannot express "keep", "replace", or "clear" for a secret.

## What Changes

- Responses that carry stored plugin credentials also report, for each secret field, whether a value is stored and a short hint of at most its last four characters.
- Requests that change stored plugin credentials can send non-secret values plus a separate secret patch: an absent secret keeps the stored value, a new value replaces it, and an empty patch entry clears it. Clearing a required secret is rejected with a documented error.
- Requests that use stored credentials without saving them (verification and dynamic option lookups) accept the same patch and merge it with the stored values.
- Credential form schemas returned for these providers, for datasource authorization, and for end-user connections only describe options on select fields and scopes on selector fields. This is a response shape change only; datasource and end-user connection secrets keep their current behavior.
- Requests without a secret patch keep the current behavior, including the hidden placeholder and masked values, until the Console migrates.

Scope: workspace tool credentials and tool OAuth clients, trigger subscription credentials and editable properties, trigger subscription drafts, trigger OAuth clients, and dynamic option lookups for stored trigger subscriptions. Model provider, datasource, MCP, external knowledge, API extension, and workflow environment variable credentials are out of scope.

## Capabilities

### Modified Capabilities

- `openspec/specs/credential-management/spec.md`
- `openspec/specs/trigger-subscriptions/spec.md`

## Impact

The change is additive: existing Console callers keep working. Response bodies gain secret state fields. A later change removes the hidden placeholder and masked secret values once all callers send secret patches.
