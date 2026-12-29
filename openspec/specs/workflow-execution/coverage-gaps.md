# Coverage gaps: workflow-execution

These assertions still need linked tests. Partial entries identify what the existing tests leave unchecked.

| Scenario | Status | Note |
| --- | --- | --- |
| Published surfaces isolate active versions and gate historical version pinning | untested | Compare Web App version overrides with Service API draft rejection and plan-specific historical version access. |
| Start input validation drops undeclared fields, applies defaults, and rejects invalid types, schemas, or foreign files | untested | Check ignored fields, defaults, scope initialization and rejection of missing, malformed or cross-workspace inputs. |
| Variables bind to their owning scope, stay isolated across containers, and resolve consistently when absent | untested | Exercise missing selectors across consumers, container isolation and the permitted loop and conversation writes. |
| Stateless workflow run merges reached End-node outputs | untested | Run parallel End nodes in both response modes, exclude a skipped branch and verify the last finisher wins duplicate keys. |
| Chatflow preserves multi-turn history and tracks branch dialogue count | untested | Check branch-specific memory, dialogue counts after follow-up and regeneration, and rejection of another caller's conversation. |
| Conversation variables survive downstream failures and roll back intra-node errors | untested | Check committed writes after downstream failure, skipped null sources and rollback of a failed multi-item assignment. |
| Conditional and parallel Answer streaming buffers until branch resolution and preserves order | untested | Buffer output until the branch resolves, discard skipped answers and check iteration order despite parallel completion. |
| Input moderation, annotation match, and output moderation govern Chatflow replies | untested | Verify input blocking and annotation replies bypass the graph and direct output moderation replaces streamed content and stops the run. |
| Downstream join waits for parallel branches and Variable Aggregator picks the first executed branch | untested | Check skipped joins, waiting for both parallel branches, null selection and failures on invalid branch inputs. |
| Iteration handles empty arrays, parallel output ordering, and error-handling modes | untested | Check zero child runs for empty inputs and verify ordering, scheduling and status under each error mode. |
| Loop persists loop variables across rounds, clears inner outputs, and exits on break condition or Loop Break | untested | Check that round outputs clear while the counter persists until the break condition or Loop Break ends the loop. |
| Exhausted retries trigger failure-branch routing or default values and yield partial-succeeded runs | untested | Exhaust the retry, inspect the exception and compare failure routing with fallback outputs and partial success. |
| Runs exceeding step, nesting-depth, or node-output bounds are terminated or failed | untested | Verify the run stops at the step cap and the failing node reports depth or output-size violations. |
| Stopping a paused run invalidates waiting forms and prevents resumption | untested | Stop a paused run, check subscriber notification and checkpoint removal, and reject late form submission. |
| Parallel Human Input branches pause together, replay waiting state on reconnect, and resume incrementally | untested | Replay waiting forms, resume one branch at a time and reject duplicate submissions without repeating streamed text. |
