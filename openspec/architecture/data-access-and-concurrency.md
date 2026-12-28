# Data access and concurrency

Use these rules when reading or changing shared state, coordinating concurrent work or
recovering from interruptions.

See [SQLAlchemy](../../docs/BACKEND_SQLALCHEMY.md),
[database schemas](../../docs/BACKEND_DATABASE_SCHEMA.md),
[consistency](../../docs/BACKEND_ARCHITECTURE.md#consistency) and
[background tasks](../../api/AGENTS.md#additional-backend-rules).

## Rules

<a name="dify-data-01"></a>

### DIFY-DATA-01 — Scope every read and write to the full ownership chain

**Rule.** Each operation on owned data MUST include the authorised owner and relevant parent
keys in the storage predicate. Carry these keys explicitly through background work. Match
permitted pairs together in batch queries. Resolve shared access through the grant and the
resource's actual owner.

**Why.** Independent lists of owners and records admit combinations nobody authorised. A check
performed after lookup can come too late for updates or aggregates.

**Evidence.** [6c233e05a9f] separated two query predicates after a host-language boolean
operator could discard the owner condition before it reached the database.

**Check.** Create two valid owner and record pairs. Swap the record keys and attempt reads,
updates and a batch count. Expect no matches and no changes under the wrong owners.

<a name="dify-data-02"></a>

### DIFY-DATA-02 — Give one caller ownership of each atomic transaction

**Rule.** The outer unit of work MUST open the transaction, pass its session to helpers and
commit or roll back the entire decision. Helpers may flush to obtain generated values. They MUST
NOT commit, roll back or open a second transaction for the same decision. Give independently
durable records their own explicit owner.

**Why.** An early commit makes a later rollback incomplete. A second session updating a row
locked by its caller can wait for a commit that the caller cannot reach until the helper
returns.

**Evidence.** [60656a60cf3] reused the caller's session on an error path to avoid waiting on
its own lock. [d8f3be4bcdb] isolated refusal logging to avoid committing unrelated writes.

**Check.** Fail after a helper stages a child record and before the parent operation completes.
Inspect both tables from a fresh session. Expect neither write to survive. If refusal logging is
required, verify the log independently.

<a name="dify-data-03"></a>

### DIFY-DATA-03 — Release database connections and write locks before slow work

**Rule.** A transaction owner MUST materialise the bounded input it needs, close cursors and
return the connection before remote calls, long computations or stream consumption. Save the
result in a short transaction that rechecks the relevant version and ownership.

**Why.** Flushing changes can leave a transaction open. Even a suspended read iterator can hold
a pooled connection until a remote peer responds, exhausting the pool under modest concurrency.

**Evidence.** [2b018fade21] ended transactions that previously stayed open across long external
calls.

**Check.** Block the remote peer after the first read. Measure active connection checkouts and
try an independent update. Verify that the wait holds no connection and a late result cannot
overwrite the edit.

<a name="dify-data-04"></a>

### DIFY-DATA-04 — Defer side effects until the outer transaction commits by default

**Rule.** Notifications, invalidations and dispatch MUST normally follow the outer commit.
Discard callbacks for rolled-back changes. Record failures of optional effects without
changing the committed result. For required delivery, store the intent with the write and
retry by delivery ID. If a claim must roll back on enqueue failure, limit in-transaction
dispatch to that claim and make redelivery safe.

**Why.** Early invalidation lets a reader refill the cache with stale data. A failed
notification after commit cannot undo a write, and replaying a deletion may find no source rows.

**Evidence.** [06b8640c4ae] deferred cleanup until a separate reader could observe the
committed deletion.

**Check.** Release a savepoint and roll back the outer transaction. Expect no dispatch. Then
commit a batch, fail the second delivery and verify recovery sends only outstanding work.

<a name="dify-data-05"></a>

### DIFY-DATA-05 — Make the write and its precondition atomic

**Rule.** A guarded write MUST use a constraint, a conditional mutation with an observed
outcome, or a lock held through commit. Consume a single-use value in one atomic operation.
When locking an aggregate, lock its root before its children and re-read state after waiting.
For overlapping batches, lock shared rows in a consistent order or partition work by the keys
actually written.

**Why.** Two callers can pass the same pre-check. Opposite lock orders can deadlock even when
each update is atomic. The order of values in an `IN` clause cannot guarantee lock order.

**Evidence.** [bb2945a1a3a] locked rows in key order before a bulk update. [e84bf35e2ac] routed
equal keys to the same worker. [266ac82d5b2] made all writers lock the grant first.

**Check.** Run two writers with reversed, overlapping inputs. Change a guarded value while one
waits. Check that both terminate, stale writes fail and every accepted update survives.

<a name="dify-data-06"></a>

### DIFY-DATA-06 — Arbitrate concurrent creation on the logical key

**Rule.** Concurrent creators MUST agree on one winner through a unique constraint or a
reservation for the complete logical key. Reserve a requested identity before preparing its
resources. Bound lock waits and re-read the result. Reuse it only if the request permits reuse
and the stored selection matches. Report contention as a retryable conflict and distinguish
unrelated failures. Verify every required setup step before declaring readiness.

**Why.** Two callers can both see absence. A generated identifier collision proves nothing about
the requested resource, and a partially created table may still lack a required index.

**Evidence.** [0c5f2507d0b] rechecked the scoped key in a fresh transaction after a failed
insert to distinguish a concurrent winner from another constraint failure. [ccaf0d64b5b]
reserved an identifier before setup. [859a417d0e3] preserved the first credential selection.

**Check.** Race two initialisers with identical selections. Verify one durable record, matching
returned identities and no orphaned children. Race different selections and verify the loser
reports a conflict without changing the winner. Repeat with an unrelated key collision and
expect a distinct error.

<a name="dify-data-07"></a>

### DIFY-DATA-07 — Resolve known keys directly and follow complete scans to their end

**Rule.** A lookup MUST query the requested keys in scoped batches and account for missing
matches. Resolve each key within its source and respect a pinned revision. A full scan MUST
follow valid continuation tokens even across empty pages. Bound the scan and report
incompleteness if a token repeats or the budget runs out.

**Why.** The first page can exclude a valid key. Inferring the active version from creation time
can select a newer, inactive revision.

**Evidence.** [cb35c6fa98f] replaced a maximum timestamp with an explicit revision reference.
[36f9bb69e6c] followed subsequent pages and detected repeated cursors. [5082a08ea66] resolved
session identifiers separately for each source.

**Check.** Place a pinned record beyond page one. Add a newer version and a matching key in
another source. Verify direct lookup and full traversal return the right revision and source.
Repeat a cursor and expect an explicit incomplete result.

<a name="dify-data-08"></a>

### DIFY-DATA-08 — Use a total order and count the same eligible set

**Rule.** Pagination MUST include a unique tie-breaker and apply the same ordering, direction
and null placement in the cursor predicate. Deduplicate parents before slicing a joined result.
Use the same visibility filters for totals and continuation. Omit unnecessary sorting from
counts.

**Why.** A timestamp alone can skip tied rows. Deduplicating after a page limit can displace
eligible records. A full page alone cannot establish that another page exists.

**Evidence.** [f5cae556ed9] made a collection's order deterministic by pairing creation time
with the record identifier.

**Check.** Insert tied rows in opposite orders with multiple matches per parent. Traverse small
pages. Compare the concatenated keys with one complete ordered query and verify the total and
final continuation flag.

<a name="dify-data-09"></a>

### DIFY-DATA-09 — Batch related reads and writes without changing the result

**Rule.** List processing MUST bound database round trips per batch. Load shared rows once per
distinct full key, including version. Preserve each reference's own fields, order and
multiplicity. Group writes by transaction boundary. Select only necessary columns and match
indexes to the actual filters and ordering.

**Why.** Per-row queries make latency grow with list size. A single join can still duplicate
contributions to a total or eliminate parents with no children.

**Evidence.** [c55bbbb69b7] reused reads for identical versioned references. [26b4798e880] moved
a flush outside an insertion loop.

**Check.** Compare two and sixteen alternating references to the same two versions in one batch.
Count statements through serialisation and inspect the query plan. Expect stable query counts
and correct per-reference values.

<a name="dify-data-10"></a>

### DIFY-DATA-10 — Preserve storage semantics across supported engines and versions

**Rule.** Storage operations MUST preserve the same matching, ordering, uniqueness and atomicity
guarantees on each supported backend. Isolate dialect differences in adapters and migrations.
Install prerequisites before use. For clustered stores, check that physical keys in a single
atomic operation share the required partition.

**Why.** A statement can compile yet select different rows under a different collation or null
policy. A command that runs locally may span partitions in production.

**Evidence.** [2e1cd3db287] installed an extension before creating tables whose defaults
depended on it.

**Check.** For each engine, apply migrations to an empty database on the oldest supported
version. Exercise nulls, case variants and concurrent writes. Compare returned records and
verify atomic operations with production key prefixes.

<a name="dify-data-11"></a>

### DIFY-DATA-11 — Select maintenance targets by exact type and guarantee progress

**Rule.** A sweep over mixed records MUST identify its target kind and scope before validating
fields specific to that kind. Skip unrelated records and report malformed targets. Advance by
the last candidate inspected, including when an entire page is excluded. Use a stable cursor
when processing removes rows.

**Why.** A valid summary record can lack every field needed for an individual operation.
Advancing by eligible rows alone can trap a sweep on a page of summaries.

**Evidence.** [ca966eed648] distinguished batch summaries from individual grants before checking
the format of their identifiers.

**Check.** Fill the first page with unrelated records. Follow it with valid and malformed
targets. Verify that the sweep advances, leaves unrelated records untouched and identifies each
invalid target.

<a name="dify-data-12"></a>

### DIFY-DATA-12 — Make background work safe to redeliver

**Rule.** A retryable task MUST carry a stable operation identity, reload its target and check
the authorising revision again before writing. Reuse the recorded result for a matching replay
and reject conflicting input under the same key. Make unfinished work recoverable. Register the
handler with the worker and propagate retryable failures within a bounded policy.

**Why.** Queue delivery can outlive the state that authorised the work. A worker that returns
normally after recording a failure may acknowledge unfinished work.

**Evidence.** [06b8640c4ae] discarded output when its source disappeared. [8857292ad7b]
propagated a failed operation to the worker's retry mechanism.

**Check.** Redeliver a command after a lost acknowledgement. Expect one durable effect. Then
delete the target during execution and verify no stale result survives.

<a name="dify-data-13"></a>

### DIFY-DATA-13 — Record one terminal outcome and reject late updates

**Rule.** An asynchronous operation MUST resolve dispatch failures, account for required workers
and record its final status and terminal event atomically when both are exposed. Make
finalisation conditional on the current attempt still being active. Reject further progress for
a completed attempt.

**Why.** A delayed start can overwrite completion. Competing finalisers can leave subscribers
seeing success while a later status read shows cancellation. An empty queue can still have work
in flight.

**Evidence.** [612ad161bcd] committed final status with the terminal event. [0c82953c625]
rejected later progress on the closed stream.

**Check.** Race completion against cancellation. Deliver a delayed start and progress update
afterwards. Verify a single terminal event, matching stored status and no further state changes.

<a name="dify-data-14"></a>

### DIFY-DATA-14 — Isolate mutable request state from shared objects

**Rule.** Process-wide templates and pooled clients MUST keep request-specific data isolated.
Create independent nested values before customising a template. Scope credentials, cookies,
timeouts and mutable caches to the request or job. Give separate operations distinct context
even on the same worker.

**Why.** A shallow copy shares nested objects. A pooled connection can outlive a request and a
client can replay its previous caller's cookies on a later request.

**Evidence.** [2d5c83d2b6f] copied nested defaults before modification. [afc63e57b86] confined
cookies to a single request and its redirects.

**Check.** Interleave requests from two owners on the same worker and repeat the first. Verify
that each request sees only its own headers and defaults and the shared template remains
unchanged.

<a name="dify-data-15"></a>

### DIFY-DATA-15 — Match cache identity and lifetime to the result

**Rule.** A cache MUST distinguish owners, versions and every input that changes the answer.
Invalidate affected variants after commit. Publish refreshed values only for the generation read
at the start. Keep temporary failures separate from confirmed results and limit negative caching
to the acceptable recovery delay.

**Why.** Shared local identifiers can collide across owners. A slow refresh can restore stale
data after invalidation. Caching a temporary outage as a normal result prolongs the outage.

**Evidence.** [522508df289] added the parent identifier to cache keys. [200f8b800f1] suppressed
refresh writes after the generation changed.

**Check.** Reuse a local key under two parents. Pause a refresh, commit a change and resume.
Verify isolation and freshness. Restore a failed dependency and measure time to recovery.

<a name="dify-data-16"></a>

### DIFY-DATA-16 — Design migrations for live data and interrupted upgrades

**Rule.** A migration MUST define how old and new writers coexist, reconcile changes made during
backfill and verify existing data before enforcing constraints. Make committed steps restartable
or document recovery. Repair previously applied revisions with a forward migration. Define how
to restore data that a downgrade cannot represent.

**Why.** Empty installations hide conversion errors. A process can stop after creating an index
but before recording the revision. Reusing an invalid index by name can conceal an incomplete
upgrade.

**Evidence.** [4eef080524b] checked existing index definitions and validity on retry.
[cbd78c00733] added a later cleanup for installations that skipped an earlier conversion.

**Check.** Upgrade populated data, interrupt after a committed step, then resume. Verify row
identities, references and constraints against a clean installation.

<a name="dify-data-17"></a>

### DIFY-DATA-17 — Prove shared data is unused before deleting it

**Rule.** Cleanup MUST verify ownership, retention and every live reference, including
restorable versions. Coordinate the final check with new references. Keep candidates when a scan
is incomplete. For external storage, retain a durable deletion key until removal or absence is
confirmed. An empty target selection MUST NOT expand to all records.

**Why.** An overlooked reference can leave another owner with a broken resource. Removing the
last pointer before storage confirms deletion makes failed cleanup difficult to recover.

**Evidence.** [0dfb87e5058] added a missing reference source to both usage reporting and orphan
cleanup.

**Check.** Remove one of two references and verify the other still works. Remove the last
reference, fail storage deletion and retry after the parent row is gone. Repeat after
successful removal. Verify that absence counts as completion and neighbouring objects survive.

<a name="dify-data-18"></a>

### DIFY-DATA-18 — Verify lease ownership at publication and release

**Rule.** Exclusive work MUST use a distinct lease token per attempt. Renew it for long
operations. Guard publication and release atomically against the current owner and expiry, using
a version check at the destination when necessary. Reconcile uncertain effects before retrying.
Preserve the original failure if release also fails.

**Why.** A stalled worker can resume after its lease expires and overwrite a successor's result
or release its lock. An earlier ownership check cannot protect a later write.

**Evidence.** [db17119a96a] renewed a lease during blocking work and preserved the original
error when release failed.

**Check.** Suspend a worker beyond expiry, let a replacement claim the work and resume the
first. Verify its late write and release both fail without disturbing the replacement.

<a name="dify-data-19"></a>

### DIFY-DATA-19 — Hold each concurrency slot for the lifetime of the work

**Rule.** Admission under a hard concurrency limit MUST reserve capacity atomically and release
each reservation exactly once. The submitter releases on rejected submission. When work
continues through a future or stream, transfer release responsibility to the completion or close
path, including cancellation and failure before the first read.

**Why.** Returning a stream can precede most of the work. Releasing on return defeats the limit.
Cleanup inside a lazy iterator can fail to run if the caller never starts it.

**Evidence.** [ffd2f61dd94] released capacity on future completion. [d05f1890497] handled
failures during stream setup and iteration.

**Check.** Set capacity to one and verify a second operation waits or fails during the first.
Repeat with a rejected submission, unread stream closure and midstream failure. After each case,
verify that one new operation can start and a second cannot.

<a name="dify-data-20"></a>

### DIFY-DATA-20 — Separate resumable state from signals specific to one attempt

**Rule.** A checkpoint MUST preserve completed work, pending items, buffered output and delivery
position. Stop admitting work and account for active workers before taking the snapshot. On
resume, restore runtime dependencies and scope timers, cancellation signals and cleanup to their
originating attempt.

**Why.** An empty queue can hide unfinished workers. A resumed operation can repeat output or
immediately cancel itself if it inherits a previous attempt's stop signal.

**Evidence.** [d72ee32ba1f] preserved output filtering state across a pause. [50d6c19ef43]
removed stale cancellation signals when resuming under a reused identifier.

**Check.** Pause midstream with a worker still active. Resume, then deliver the old timeout.
Compare the observed sequence and final result with an uninterrupted run. Verify current
cancellation still works.

<a name="dify-data-21"></a>

### DIFY-DATA-21 — Establish event delivery before starting the producer

**Rule.** For required events, the dispatcher MUST capture a replay cursor or await live
subscription acknowledgement before dispatch. Bound the wait. On reconnect, reconcile snapshot
and stream positions. Recover from an authoritative source or signal a gap if retention has
discarded required events.

**Why.** A fast producer can finish before the listener's first read. A caller may then wait
indefinitely for an event that already passed. A stream can also lose its earliest entries
before its expiry time.

**Evidence.** [9d8dacd0c87] captured the starting cursor before the listener began reading.

**Check.** Delay the first read until the producer finishes. Verify ordered delivery through the
terminal event. Trim required entries before reconnecting and expect recovery or an explicit
gap.

[6c233e05a9f]: https://github.com/langgenius/dify/commit/6c233e05a9f6c553d28a40a1c3da0e643cbffece '2025-07-12'
[60656a60cf3]: https://github.com/langgenius/dify/commit/60656a60cf397bb80e57051875f976589b476b71 '2026-09-07'
[d8f3be4bcdb]: https://github.com/langgenius/dify/commit/d8f3be4bcdb6e80e42b2c8a45a4bc07743a22d91 '2026-06-29'
[2b018fade21]: https://github.com/langgenius/dify/commit/2b018fade2177bb6bcf3f0edb113df5e8625a9eb '2023-09-21'
[06b8640c4ae]: https://github.com/langgenius/dify/commit/06b8640c4aedcff6737723b5799e8f9f0bb48f1d '2026-10-26'
[bb2945a1a3a]: https://github.com/langgenius/dify/commit/bb2945a1a3a56f5ba802173344f01bff593e6ce3 '2026-09-09'
[e84bf35e2ac]: https://github.com/langgenius/dify/commit/e84bf35e2acd1bb24036e8a7b617e0efc344be67 '2025-01-09'
[266ac82d5b2]: https://github.com/langgenius/dify/commit/266ac82d5b2233b5209424d63c60dd1b5f3760b5 '2026-12-17'
[0c5f2507d0b]: https://github.com/langgenius/dify/commit/0c5f2507d0bbc1c100c96fc536e0aa8d8597f0f3 '2026-09-28'
[ccaf0d64b5b]: https://github.com/langgenius/dify/commit/ccaf0d64b5b071b06dc509a1394d2f101bbe248f '2026-12-22'
[859a417d0e3]: https://github.com/langgenius/dify/commit/859a417d0e32fe00aa543886a6afbd39df24b42b '2026-12-22'
[cb35c6fa98f]: https://github.com/langgenius/dify/commit/cb35c6fa98f9c609210d38b0c9191055c4610ea2 '2026-06-29'
[36f9bb69e6c]: https://github.com/langgenius/dify/commit/36f9bb69e6c2ff629586d93ab463bd4da3d89af6 '2026-10-15'
[5082a08ea66]: https://github.com/langgenius/dify/commit/5082a08ea66a3b56cc9eb7fae1272e64ee91e1ef '2026-12-18'
[f5cae556ed9]: https://github.com/langgenius/dify/commit/f5cae556ed968ff2dc61ebdfc37c82f00b39c6c4 '2026-11-23'
[c55bbbb69b7]: https://github.com/langgenius/dify/commit/c55bbbb69b7670215de798a698dac04393b32e85 '2026-12-14'
[26b4798e880]: https://github.com/langgenius/dify/commit/26b4798e880ec4bf94849e4ec1adc4689ee71c0d '2026-08-03'
[2e1cd3db287]: https://github.com/langgenius/dify/commit/2e1cd3db2879e03b7917794aa92d6e5d761a8893 '2023-05-15'
[ca966eed648]: https://github.com/langgenius/dify/commit/ca966eed64850c6071376b21b4364894c6645a27 '2026-11-11'
[8857292ad7b]: https://github.com/langgenius/dify/commit/8857292ad7b66d558493c3179a2049fd35ddbf9e '2026-10-17'
[612ad161bcd]: https://github.com/langgenius/dify/commit/612ad161bcd02c9211fb558596b65f8dd1fac0f9 '2026-08-03'
[0c82953c625]: https://github.com/langgenius/dify/commit/0c82953c625acd661188f74996f838f73217d1f1 '2026-10-30'
[2d5c83d2b6f]: https://github.com/langgenius/dify/commit/2d5c83d2b6f1d6e348e14780b539bb2a20beb386 '2026-11-05'
[afc63e57b86]: https://github.com/langgenius/dify/commit/afc63e57b86423c91ce56cfee2959b186fab74b0 '2026-10-28'
[522508df289]: https://github.com/langgenius/dify/commit/522508df289f531b6dcd1f5b1f9ba98acc6b7fdd '2025-11-20'
[200f8b800f1]: https://github.com/langgenius/dify/commit/200f8b800f1849f1354e2931bd9cd4cbdb7866cc '2026-06-30'
[4eef080524b]: https://github.com/langgenius/dify/commit/4eef080524babe78d7dd2d14746ce6141ca5e526 '2026-10-29'
[cbd78c00733]: https://github.com/langgenius/dify/commit/cbd78c00733ae085bd5dfd061244f70711b70f7f '2026-08-20'
[0dfb87e5058]: https://github.com/langgenius/dify/commit/0dfb87e5058276ab515b626e0c72c3cfa075189f '2026-11-07'
[db17119a96a]: https://github.com/langgenius/dify/commit/db17119a96a32924f31ec0f712f14a70b04b5127 '2026-02-14'
[ffd2f61dd94]: https://github.com/langgenius/dify/commit/ffd2f61dd940d64974e457a6327cecb7bb602922 '2024-09-19'
[d05f1890497]: https://github.com/langgenius/dify/commit/d05f1890497e1c82816bcc81fce225ec5fef2ef2 '2024-12-11'
[d72ee32ba1f]: https://github.com/langgenius/dify/commit/d72ee32ba1fea9282c2d08176853bb6370e6ef05 '2026-07-09'
[50d6c19ef43]: https://github.com/langgenius/dify/commit/50d6c19ef43edb013464d9d1896a9c7a985e989f '2026-08-18'
[9d8dacd0c87]: https://github.com/langgenius/dify/commit/9d8dacd0c8749ad66b4b4bcaf5d2bb5322b30fbc '2026-08-21'
