# Proposal

## Why

SaaS customers operating Dify applications need a reliable, GDPR-compliant way to permanently hard-delete live application logs that match explicit filter criteria—both programmatically through the Service API (for automated data-subject erasure and scheduled retention jobs) and interactively through the Console UI.

Today, Dify supports asynchronous filtered log export and per-conversation end-user deletion, but lacks an application-scoped asynchronous hard-deletion workflow with explicit safety guardrails, shared-resource protection, and durable compliance audit records.

## What Changes

- Introduce per-application asynchronous hard deletion of live logs across all six user-facing application modes: completion, chat, legacy agent chat, chatflow, workflow, and new Agent.
- Add an explicit per-application toggle (disabled by default) controlling whether Service API log deletion is allowed; on Cloud deployments, enabling the toggle and invoking Service API log deletion both require an active paid plan.
- Require explicit, non-defaulted filter parameters on the Service API (no implicit defaults for omitted fields, strict rejection of undeclared fields, mandatory UTC time bounds, end-user selection by external session identifier, and rejection of non-terminal workflow execution statuses at admission).
- Provide preview counting, asynchronous task creation, status/progress inspection, cancellation, and durable audit history backed by a shared application core serving both Service API and Console surfaces.
- Enforce GDPR-grade permanent hard deletion of log-owned records and exclusively owned stored files while preserving shared resources (shared files still referenced elsewhere, shared workflow runs, application-level annotations, external host workflow runs for new Agents, and archived workflow bundles).

### Out of Scope

- Deleting archived workflow run bundles (already handled by the dedicated archive deletion workflow).
- Deleting logs for non-user-facing internal modes (`rag-pipeline`, `channel`).
- Deleting data already exported to third-party external tracing platforms (such as Langfuse or LangSmith) or deleting `end_users` directory records themselves.
- Deleting application-level annotations themselves when conversations are deleted (only back-references are cleared while per-message annotation hit history logs are hard-deleted).

## Capabilities

### New Capabilities

- `openspec/specs/app-log-deletion/spec.md`

### Modified Capabilities

None.

## Impact

- **Additive and opt-in by default**: Existing Service API keys and Resource Access Tokens cannot delete logs until a privileged workspace member explicitly enables the per-application Service API log-deletion toggle (and, on Cloud, holds an active paid plan).
- **Permanent data removal**: Once logs are hard-deleted, affected application statistics computed directly from live log tables will reflect the reduced log set, and deleted logs cannot be restored.
- **Database schema**: Adds a per-application boolean toggle column (default `false`) and a durable log-deletion task/audit table via backward-compatible migrations.
- **Rollout**: Delivered incrementally—starting with the data model, toggle, durable task engine, per-mode hard deleters, and Service API endpoints, followed by Console API endpoints and the Console web UI.
