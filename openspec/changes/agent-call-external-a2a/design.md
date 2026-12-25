## Ownership and dispatch

The Parent's durable Call owns the permit and delegation epoch. A Call-owned BYOA Invocation uses the same identifier, a dedicated origin and the verified complete scope. It emits no legacy retry or Workflow wake commands. The actual send fixes the admitted connection revision before network effects. Subsequent operations resolve that revision and the stored Task/context through the trusted Invocation. A lost receipt keeps its original association and cannot authorize another send.

New Calls start a fresh context. Explicit continuation reuses the stable epoch only when the preceding Call owns a matching accepted and authoritatively finished Task under the same actor, surface, conversation or node execution, and connection revision. The next request carries the verified context and obtains its own Task.

## Activity and cancellation

A short bounded initial stream preserves the known Task prefix. Later observations use the same Task. An actionable question or authorization issue targets the matching Call and crosses a result boundary separate from terminal consumption. The worker claims a supplement sequence before sending it to the active Task. Transport acknowledgement alone cannot declare that the provider has resumed. Missing capability or unsupported authorization ends local waiting and records a stop intent before attempting remote cancellation. The provider's state and cancellation acknowledgement are retained independently.

The bridge projects sanitized provider observations only. Unbound wire file references have no Call authority. BYOA management, the existing node retry policy, and legacy asset Monitoring keep their established rules. New Invocation linkage is available for later authorized Call Log integration.
