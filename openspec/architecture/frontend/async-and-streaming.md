# Asynchronous work and streaming

Use these rules when requests overlap, a remote task outlives its view or events can be
replayed. See [data fetching and streaming](../../../.agents/skills/frontend-data-fetching/SKILL.md).
For the service boundary, see [safe retries](../external-services-and-contracts.md#dify-ext-14)
and [stream decoding](../external-services-and-contracts.md#dify-ext-13).

## Rules

<a name="dify-fe-async-01"></a>

### DIFY-FE-ASYNC-01 — Apply a result only to the operation that requested it

**Rule.** An asynchronous callback MUST still belong to the current resource and operation
before it can change the view. This includes errors, pending indicators and cleanup that
can affect the next operation.

**Why.** An identifier can recur after the user switches away and back. Checking the
identifier alone lets an older response replace the new result or clear its pending state.

**Evidence.** [e891bf8ba95] ignored run results from an earlier agent binding. [daacbc190c5]
restricted stream reconnection to the currently selected external agent node.

**Check.** Start a request for A, switch to B, then start a new request for A. Resolve the
first request while the new one is pending. Repeat with a rejection. Neither outcome
should change the new request's data, error or pending state. Verify that the new response
still updates the view.

<a name="dify-fe-async-02"></a>

### DIFY-FE-ASYNC-02 — Poll only while an observer needs further progress

**Rule.** A polling loop MUST stop when its last observer leaves or its completion condition
holds. Where a derived result can lag behind a task, track that result's freshness
separately. A failed read alone cannot establish that the task finished.

**Why.** An unconditional interval keeps fetching finished work. Stopping every refresh
on the first terminal task response can leave a dependent chart permanently out of date.

**Evidence.** [d6382f10e74] tied indexing polls to batch status. [30d7fbbf4cc] kept visible
metrics refreshing until their snapshot caught up with the finished task.

**Check.** Return a finished task on the first read and a stale snapshot. Advance time.
Only the snapshot should refresh until it catches up. Repeat with a pending task, leave
during a read and deliver its response. Verify that no further poll is scheduled.

<a name="dify-fe-async-03"></a>

### DIFY-FE-ASYNC-03 — Distinguish request progress from the remote outcome

**Rule.** The view MUST distinguish local transfer, acknowledgement of a command and the
remote task's terminal outcome. Report completion or cancellation only when the operation's
contract establishes it. Preserve the final result if it races with a stop request.

**Why.** A client can stop waiting while a service is still processing the request. A
service can also acknowledge a stop after the task has already produced a result.

**Evidence.** [bf38ee59228] removed a fixed client cutoff that aborted slow document uploads.
[a8287351f94] surfaced cancellation only after the external agent run confirmed it.
[cbacad7eef6] refreshed a run after a stop receipt and kept its output when success won
the race.

**Check.** Finish sending a file but delay acceptance. Verify that completion is still
unconfirmed. For a running task, request a stop and acknowledge it before the task finishes.
Return success and its output, then reverse the order of the last two responses. Both
orders should leave the same successful result.

<a name="dify-fe-async-04"></a>

### DIFY-FE-ASYNC-04 — End a stream once and detach it from the departing view

**Rule.** A stream consumer MUST distinguish completion, failure, cancellation and loss of
its owner. Settle local progress once and ignore further events from that subscription.
If the task can outlive its view, detaching the view alone must not stop the task.

**Why.** An error frame and a connection close can report one failure twice. Buffered
events can revive a running indicator after failure or update a different view.

**Evidence.** [f962c9e47af] settled running nodes on workflow failure. [e24cb4457f6] detached
the editor from a run on departure. [514a0f05e8e] suppressed late frames and synthetic
failures after a local stop.

**Check.** Deliver a failure frame followed by a disconnect. Expect one failure and no
running markers. Repeat with a local cancellation and with navigation away from a background
task, then deliver a buffered frame and an error. Neither should reach the replacement view.
Verify that navigation sent no stop request.

<a name="dify-fe-async-05"></a>

### DIFY-FE-ASYNC-05 — Match streamed updates to individual executions

**Rule.** A result MUST update the execution that produced it across parallel calls,
repeated rounds and reconnections. Replaying an event for an existing execution must
preserve its identity and previously received details.

**Why.** The same tool or node can run more than once. Matching on its name or the last
visible row can attach output to the wrong input. Appending every replay duplicates work
in the trace.

**Evidence.** [aa0924a4a77] matched parallel tool results to their originating calls,
including after stream resumption. [7647b9dd047] kept separate execution rounds and
updated existing trace entries on replay.

**Check.** Start the same operation twice with distinct inputs and finish in reverse order.
Reconnect and replay the second result. Verify two rows with the correct inputs, outputs
and final states. A third invocation should add a third row.

<a name="dify-fe-async-06"></a>

### DIFY-FE-ASYNC-06 — Resume a partial write at the first unfinished step

**Rule.** When steps can commit independently, the client MUST retain confirmed results
and retry only unfinished work. If a response was lost, reconcile the effect or use the
service's replay guarantee before issuing another write.

**Why.** Creating a record and selecting it can fail independently. Restarting from creation
can duplicate a record even when the user saw a single failure.

**Evidence.** [96f7e3fee55] kept a saved connection available when saving its selection
failed. [cbacad7eef6] reused the request and idempotency key for an uncertain addition
and used a fresh key after a confirmed revision conflict changed the request.

**Check.** Create A, fail to save its selection and retry. Count one creation and two
selection attempts for A. In a separate run, lose the creation response after the service
commits. Recover and verify that only one record exists and the intended record is selected.

[e891bf8ba95]: https://github.com/langgenius/dify/commit/e891bf8ba9520269efa0dc6a9a2377066aeb93b1 '2026-12-03'
[daacbc190c5]: https://github.com/langgenius/dify/commit/daacbc190c5b71a70c41933828524ab871b0190c '2026-12-03'
[d6382f10e74]: https://github.com/langgenius/dify/commit/d6382f10e742fb1e216ce50a4c93fdb376712fff '2026-11-25'
[30d7fbbf4cc]: https://github.com/langgenius/dify/commit/30d7fbbf4cca48d33b97772f00bd93a01478bcba '2026-11-25'
[bf38ee59228]: https://github.com/langgenius/dify/commit/bf38ee59228878e6fce4af01851e4a46426b6486 '2026-10-28'
[a8287351f94]: https://github.com/langgenius/dify/commit/a8287351f94541aa7dac428e9b501bed0112d298 '2026-12-03'
[cbacad7eef6]: https://github.com/langgenius/dify/commit/cbacad7eef6caa861dda6292dd8825c17563e0f8 '2026-12-28'
[f962c9e47af]: https://github.com/langgenius/dify/commit/f962c9e47af7f0b768197356014eec3d28759d7e '2026-07-17'
[e24cb4457f6]: https://github.com/langgenius/dify/commit/e24cb4457f6066cfbb40747a99b222b9d5df7a73 '2026-12-23'
[514a0f05e8e]: https://github.com/langgenius/dify/commit/514a0f05e8e92bc683c2a0bd689ce1c2a128c448 '2026-12-25'
[aa0924a4a77]: https://github.com/langgenius/dify/commit/aa0924a4a77e646b2d649f1f9d95397b34c63a8b '2026-10-18'
[7647b9dd047]: https://github.com/langgenius/dify/commit/7647b9dd047c80a410533ec8e218a14fd2309376 '2026-12-04'
[96f7e3fee55]: https://github.com/langgenius/dify/commit/96f7e3fee55d10ae72aec9377bb3834f98e7bc77 '2026-11-30'
