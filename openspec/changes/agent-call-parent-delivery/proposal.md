# Agent Call Parent Tools and Delivery

## Why

A running Agent App or Workflow Agent needs to delegate work, respond to a child that needs input, and receive available results without starting unnecessary model requests.

## Scope

- Give both Parent runtimes scoped tools to start, query, wait, supplement, continue and stop Calls.
- Expose usable candidate Cards and resolve saved Agent mentions to exact configured target identities.
- Deliver actionable requests and terminals through the same durable Call history. Confirm results after a durable Parent checkpoint.
- Validate declared result shapes while preserving useful output and previous interaction history.

Child provider execution, worker scheduling, and file transfer are handled by their respective capabilities.
