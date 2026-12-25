# Design

## Context

One Parent may delegate to multiple temporary children. The Parent knows the purpose of each assignment at creation time. The readers already have a stable Call ID and an authorized log projection for each assignment.

## Goals / Non-Goals

Keep the label consistent across live updates, historical reads and later continuations. Keep child input, target identity, access checks and UI formatting independent of the label.

## Decisions

### 1. Normalize at admission

The runtime offers an optional string on `call_agent` and forwards it only for temporary starts. The API independently removes NULs and outer whitespace, applies log redaction and limits the result to 64 Unicode code points. A blank result is absent. Only usable new names contribute to the request fingerprint, preserving old retries and detecting conflicting new names.

### 2. Keep a snapshot on each Call

The continuation transaction already verifies the previous Call and locks its context. Copy its stored name, including a missing name, regardless of any new label. This avoids traversing the chain for every log row. The existing Thinking and Console readers share one optional field and omit it when unset.

## Risks / Trade-offs

The consolidated Agent Call migration `bcb16993f42e` creates the nullable name column with the table. Apply it after `f4073687493a`, then upgrade through `2c85aed4013a` before starting the API and workers. Upgrade the runtime last, since older APIs reject unknown fields.

Databases already at `bcb16993f42e` should also upgrade to `2c85aed4013a`. On PostgreSQL this revision reuses a matching valid tool file index or creates it concurrently after the schema transaction commits. For an intermediate revision of this PR, finish the previous chain with commit `e737f732429` before switching. The separate Agent dev branch retains its own migration history. Downgrading the consolidated revision drops the Agent Call tables and their data.

## Verification

- **DIFY-SEC-01 and DIFY-SEC-10**. The inner transport tests check the same sanitized label on disk and in the live and historical projections, including a credential that spans the truncation boundary. Verify access revocation and published Workflow visibility through the product entry points on dev.
- **DIFY-DATA-01 and DIFY-DATA-05**. The temporary configuration tests exercise both Parent scopes and verify that a new run cannot rename the original context when claiming a continuation.
- **DIFY-DATA-10**. The migration tests check PostgreSQL and MySQL DDL, unnamed Calls, saved names and preservation of existing runtime records through upgrade and downgrade.
