# Close MCP receiver executors after a receiver failure

Status: proposed

Related issue: #47761. Complements #47762 without changing handshake ownership.

## Context and invariant

An MCP session owns one receiver executor. Closing the session must shut down
that executor even if waiting for the receiver raises. The original receiver
exception must continue to propagate; cleanup must not silently convert failure
into success.

## Decision

Keep the existing queue termination, bounded receiver wait, timeout cancellation,
and non-blocking shutdown. Move shutdown into a `finally` block around the wait.
This also applies to exception subclasses outside `Exception`.

The public protocol, retry policy, and successful session behavior are unchanged.
No schema, deployment setting, or new thread/service is introduced.

## Verification

Use real ClientSession instances, queues, receiver futures, and executors.
Cause the actual receiver loop to fail, then verify exception identity and that
the executor rejects new work after session exit. Always close test-owned
executors so a failing regression does not leave threads running.
