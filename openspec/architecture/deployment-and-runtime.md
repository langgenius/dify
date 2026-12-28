# Deployment and runtime

Use these rules when configuring a service, admitting work or managing resources across processes.

See [deployment configuration](../../docker/README.md#configure-dify) and
[worker queues and webhooks](../../docker/README.md#configure-worker-queues-and-webhooks).

## Rules

<a name="dify-ops-01"></a>

### DIFY-OPS-01 — Give each setting one default and verify the value in use

**Rule.** Each setting MUST have one authoritative default and a defined order of overrides.
Distinguish an omitted value from an explicit zero, empty string or false where supported.
For a limit or timeout, document the unit, the reason for the value, what happens at the
boundary and the cost of raising it. Identify estimates that still need measurement.

**Why.** A later assignment can silently undo an operator's change. A timeout in seconds
passed to a consumer expecting milliseconds can make every request fail.

**Evidence.** [9f973bb703a] removed a duplicate setting that hid edits to the first value.
[158dc1f82f4] consolidated defaults and defined the order for merging overrides.

**Check.** Start with defaults, then supply different overrides at two levels. Inspect what
each process enforces. Repeat after an upgrade and exercise values at and just beyond a limit.

<a name="dify-ops-02"></a>

### DIFY-OPS-02 — Require a successful probe before starting dependent work

**Rule.** A dependent step MUST wait for a successful operation through the configured
endpoint with the access it will use. Check the expected reply within a bounded wait. Keep
recovery available while the service is unready. A one-off setup command must signal failure
if it exhausts its attempts.

**Why.** A service can accept connections while rejecting commands. An error reply can even
leave a probe with a successful exit status.

**Evidence.** [b42b333a72a] added authentication to a readiness probe. [d937cc491df] then
required the expected reply before declaring success.

**Check.** Keep the port open and return an authentication error. Verify that dependent work
stays blocked, the probe reports failure and recovery remains available. Restore access and
retry.

<a name="dify-ops-03"></a>

### DIFY-OPS-03 — Initialise each persistent volume before its first writer starts

**Rule.** Each writer MUST use the intended persistent path. Run repeatable setup for each
volume, record completion on that volume only after success and wait for setup before
allowing writes. Grant readers access to the same data.

**Why.** A marker on an existing volume can hide an uninitialised replacement. Data written
outside a mount disappears when the process moves to a fresh container.

**Evidence.** [8bd8dee7675] placed the data directory and its marker on persistent storage.
[18ff0c9ef17] checked setup separately for each mounted volume.

**Check.** Replace one of two volumes and interrupt its setup. Check that writes stay blocked.
Restart, write a record and read it from another process after replacing the writer.

<a name="dify-ops-04"></a>

### DIFY-OPS-04 — Match every queue to a capable worker and reserve capacity for recovery

**Rule.** Every enabled dispatch path MUST reach a worker that handles the message type.
Resolve queue names consistently across publishers and workers. If cancellation or recovery
must progress during saturation, reserve execution capacity for it or use a dedicated pool.

**Why.** Two queues can compete for the same last worker. A cancellation request can end up
waiting behind the operation it must stop.

**Evidence.** [8baa864c35d] restored a missing queue subscription. [f8087aee46c] checked worker
subscriptions against configured queues and separated control work.

**Check.** Override the queue names, exercise each dispatch step and fill the ordinary pool
with blocked tasks. Verify that a recovery request still completes within its deadline.

<a name="dify-ops-05"></a>

### DIFY-OPS-05 — Stop admission before draining work and releasing resources

**Rule.** The owner MUST close admission before taking a snapshot of work to drain. Refuse a
racing request or include it in that set. Give draining a deadline and report unfinished work.
Keep dependencies alive until their last user stops, then release them. For a child process,
drain captured outputs concurrently through stream closure before reporting completion.

**Why.** A request missed by the shutdown snapshot can lose its result when storage closes. A
process can exit with unread bytes still in both pipes.

**Evidence.** [55f95dbc368] coordinated the stop flag, task registration and drain snapshot.
[9a55d4eb93c] waited for output streams to close after the child exited.

**Check.** Pause admission, start shutdown and resume admission. Expect a refusal before
persistence or a tracked task. Deliver final output after process exit. Check that all bytes
arrive before completion and resources close exactly once.

<a name="dify-ops-06"></a>

### DIFY-OPS-06 — Reserve capacity when admitting work and reuse the reservation on retry

**Rule.** A capacity estimate MUST be rechecked at admission unless capacity is already
reserved for this operation. Atomically reserve the actual increase. Bind retries to the
same request and quantity. Reconcile an uncertain outcome before releasing or reserving
again. Allow authorised actions that free capacity even when new work is blocked.

**Why.** Two callers can both see the last free slot. A lost reply can also make one caller
appear to need a second slot.

**Evidence.** [b1b977e284c] gave reservation requests and settlements distinct identities.
[005f019a802] allowed an operation to be stopped after its start exhausted the allowance.

**Check.** Race two callers for one slot, lose the winner's reply and retry. Require one
allocation and one refusal. Confirm that the winner can still release its slot.

<a name="dify-ops-07"></a>

### DIFY-OPS-07 — Count reported work once across retries, aggregation and cancellation

**Rule.** Metering MUST identify each execution and give aggregation one owner. Keep the
latest authoritative cumulative reading per execution. Apply each incremental report once. Sum
compatible units across distinct executions, including any chargeable repeat. Preserve the
last reading on early exit. Distinguish a missing report from a measured zero.

**Why.** Counting both a parent's total and its children's readings inflates usage.
Waiting for normal completion discards work already performed by an interrupted operation.

**Evidence.** [eed38c8b2a8] removed manual increments after automatic aggregation took over.
[682819150e1] recorded the last received reading before cancellation cleanup.

**Check.** Report cumulative values of two and five for one execution. Interrupt a second
execution after two units. Replay the reports. The total must stay at seven. A new execution
consuming one more unit must bring it to eight.

<a name="dify-ops-08"></a>

### DIFY-OPS-08 — Isolate telemetry by invocation and keep logging free of lookups

**Rule.** Capture approved context at submission. Each invocation MUST restore the parent
context on exit and honour the recording policy, including on errors. Exclude private content
from exports by default. Log filters and formatters must read only prepared values and work
without authentication, database access or a live request.

**Why.** A warning issued while a library holds a lock can deadlock if a log filter calls
back into that library. Reused workers can send one caller's events to another destination.

**Evidence.** [452dff5c37b] captured identity before logging to avoid a lookup under a lock.
[458c96d5baf] kept queued events tied to their originating configuration.

**Check.** Run nested calls with different recording policies on a reused worker. Fail the
inner call and flush later. Check destinations, redaction, restored context and zero lookups.

<a name="dify-ops-09"></a>

### DIFY-OPS-09 — Bound memory before allocation and throughout expansion

**Rule.** A reader MUST check declared sizes before allocating and count actual bytes as
they arrive. Share a budget across concurrent buffers and nested expansions. Limit samples
at the source. Process full inputs in bounded batches or spill to temporary storage with
cleanup on completion, error and cancellation.

**Why.** A tiny first chunk can cause a large allocation. Limiting each compressed file
individually leaves the combined expanded size unbounded.

**Evidence.** [4b23482dd30] moved a size check ahead of buffer allocation. [2fc0a671250]
accounted for the expanded sizes of a parent and its children together.

**Check.** Supply an oversized declaration with a one-byte body, then a small declaration
with excess data. Measure peak allocation and verify rejection and cleanup in both cases.

[9f973bb703a]: https://github.com/langgenius/dify/commit/9f973bb703ac945b9ac6922d6786a74ae45ead57 '2024-07-02'
[158dc1f82f4]: https://github.com/langgenius/dify/commit/158dc1f82f42d6e8e124e6a8538c1b295f5485bd '2026-11-16'
[b42b333a72a]: https://github.com/langgenius/dify/commit/b42b333a72a4ad20ac6b9a9a01bfc42b727ffbb1 '2024-11-20'
[d937cc491df]: https://github.com/langgenius/dify/commit/d937cc491dfa96b82b7f104be6d2d009b670fecd '2025-08-30'
[8bd8dee7675]: https://github.com/langgenius/dify/commit/8bd8dee7675561668c4c7455ac4f47a8993ca154 '2026-02-04'
[18ff0c9ef17]: https://github.com/langgenius/dify/commit/18ff0c9ef17fdcbceec181d1f59a4d2a74cf57d9 '2026-11-06'
[8baa864c35d]: https://github.com/langgenius/dify/commit/8baa864c35df88d1cf2360d00d545fc1a7aa0101 '2026-04-16'
[f8087aee46c]: https://github.com/langgenius/dify/commit/f8087aee46c92b972f299eaaac5b62ee5b7314bc '2026-12-12'
[55f95dbc368]: https://github.com/langgenius/dify/commit/55f95dbc3680abc17f8487c33ee8f21be0bec44e '2026-05-14'
[9a55d4eb93c]: https://github.com/langgenius/dify/commit/9a55d4eb93cb57f06b158515acae509e031e7f59 '2026-12-16'
[b1b977e284c]: https://github.com/langgenius/dify/commit/b1b977e284c2ac4536cfd0a1fff9ca16a3df7ef7 '2026-04-27'
[005f019a802]: https://github.com/langgenius/dify/commit/005f019a802b9966872cb5879d909c7f65630e50 '2026-09-28'
[eed38c8b2a8]: https://github.com/langgenius/dify/commit/eed38c8b2a89835b6b34d34963995781b36adde0 '2025-11-25'
[682819150e1]: https://github.com/langgenius/dify/commit/682819150e13ddb4ee08985876f516c5c5e88e3b '2026-11-13'
[452dff5c37b]: https://github.com/langgenius/dify/commit/452dff5c37ba158e04ffb2aef1302a9396c94a6e '2026-07-23'
[458c96d5baf]: https://github.com/langgenius/dify/commit/458c96d5baf31ad8e812ceae6bba95f532da25ca '2026-08-27'
[4b23482dd30]: https://github.com/langgenius/dify/commit/4b23482dd30b3f7bbc366714caea424c3b920bc3 '2026-11-03'
[2fc0a671250]: https://github.com/langgenius/dify/commit/2fc0a6712505dd160af6e7d6ea7f19e607d2f122 '2026-10-27'
