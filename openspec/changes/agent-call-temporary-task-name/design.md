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

Apply the nullable column migration after `a3093tr1207` before starting the new API and workers. Upgrade the runtime last, since older API versions reject unknown fields. Existing rows require no backfill. Revert readers and writers before downgrading the column, which discards saved names.

The repository and transport tests exercise the scenarios on both parent scopes and the shared projections. Run the two product entry points on dev to verify the transport envelopes and published Workflow visibility.
