# Design

## Context

A Workflow Agent node may start multiple native runs to satisfy its post-processing output contract. Session state and tool dispatch reservations have different lifetimes.

## Goals / Non-Goals

Retain the original dispatch limit and committed reservations, continue the latest history, and give the model safe feedback. Do not change Agent App conversation policy, HITL scheduling, or resource retirement.

## Decisions

### 1. Explicit reservation inheritance

The optional `initial_tool_call_limits` request field carries detached terminal summaries. Empty input is omitted from serialization, preserving previous request fingerprints. Validate digest keys and reservation invariants on admission and conflicting limits before native execution. Initialize each runner-local store from the summary and seal it regardless of new calls. Do not put quota in session state: independent runs restoring history must still start fresh.

### 2. Maintain node-local retry state

The API loop owns the latest session snapshot, the union of cumulative summaries, and safe diagnostics for the last rejected result. Requests keep their original upstream context and receive correction feedback; images already present in restored history are not reinserted. Preserve the initial request for display. Keep terminal routing and evaluation behavior unchanged.

## Risks / Trade-offs

Both API and agent backend must be upgraded together to support nonempty summaries. If a terminal event is unavailable, the node does not retry transport failures. Targeted API tests and native runner/transport tests verify the effective behavior without depending on model nondeterminism.
