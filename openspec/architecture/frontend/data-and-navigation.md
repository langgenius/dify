# Data and navigation

Use these rules when a view reads, selects or changes records across requests, routes and
session boundaries. See [data fetching](../../../.agents/skills/frontend-data-fetching/SKILL.md),
[component data](../../../.agents/skills/how-to-write-component/references/data.md),
[cache updates after writes](../../../web/service/console/README.md#cache-updates-after-writes)
and [loading states](../../../web/docs/loading.md).
[DIFY-DATA-01](../data-access-and-concurrency.md#dify-data-01) and
[DIFY-DATA-08](../data-access-and-concurrency.md#dify-data-08) cover ownership, ordering
and counts at the data source; [DIFY-SEC-01](../security-and-authorization.md#dify-sec-01),
[DIFY-SEC-04](../security-and-authorization.md#dify-sec-04) and
[DIFY-SEC-11](../security-and-authorization.md#dify-sec-11) cover server-side
authorisation, grant revocation and URL encoding.

## Rules

<a name="dify-fe-data-01"></a>

### DIFY-FE-DATA-01 — Show an empty result only when the read confirms it

**Rule.** A view MUST distinguish an empty result from a pending or failed read. During a
refresh, previous rows may remain visible only within the same resource and access scope.
Keep a failed refresh distinguishable from a successful update.

**Why.** Treating a read failure as an empty list invites users to recreate existing records.
Retaining the last list across a resource switch can expose another resource's rows.

**Evidence.** [cfbeaf5dbdb] surfaced provider load failures. [99205ff9993] did the same for
data sources and API extensions. [b110a7dd748] limited reuse of previous results to the
same entity.

**Check.** Delay the first read, reject it, then retry with a successful empty response.
Only the last step should show the empty state. Populate the list and change a filter, then
switch resources while the next read is pending. No row from the first resource may appear
under the second.

<a name="dify-fe-data-02"></a>

### DIFY-FE-DATA-02 — Prevent an earlier read from undoing a confirmed write

**Rule.** Once a write succeeds, a read started before the write MUST NOT replace the
confirmed result with older data, including a first read of an empty cache. When an
observed in-flight read is superseded by a post-write refresh, callers awaiting that shared
read must receive the replacement result; independent one-off reads allowed to finish under
background invalidation must not overwrite the current view with stale data.

**Why.** A first load can still be in flight when a write triggers a refresh. Reusing that
request can mark the old snapshot as fresh and make a saved item disappear, while
indiscriminately cancelling independent one-off reads during background invalidation breaks
actions such as file downloads.

**Evidence.** [a8aa445900c] restarted reads that predated a write. [8621a05f304] made
callers awaiting the superseded load receive the replacement result.

**Check.** Hold an observed first list response without item A. Create A, confirm the write
and return a refreshed list containing A. Release the old response last and check the
waiting caller of the shared read, the visible list and a second cache reader; all three
should see A. Separately, run an independent one-off read (not explicitly targeted for
cancellation by the write policy) across a background invalidation and verify it completes
without being cancelled or replacing the current view with older data.

<a name="dify-fe-data-03"></a>

### DIFY-FE-DATA-03 — Search and locate records across the full result set

**Rule.** Collection-wide search, ordering and position lookup MUST use the same filtered
set across pages. Verify a saved position against the target identity. Stop automatic
traversal on failure or lack of progress.

**Why.** Searching only loaded rows hides later matches. Inserts can shift a bookmark onto
an unrelated row. Retrying an unchanged cursor on every render can flood the service.

**Evidence.** [e8b9a3c7fae] extended document search beyond the loaded page. [7bcfd26e1cd]
stopped repeated requests for a failed page. [cbacad7eef6] checked the message at a
bookmarked position and handled stale positions.

**Check.** From page one, search for a unique name on page three. Verify the match, then
clear the search and check the original order. Bookmark that row, insert a row ahead of it
and reopen the bookmark. Confirm the intended record opens. Repeat with a failed page and
a repeated cursor. Requests should stop without selecting a neighbour.

<a name="dify-fe-data-04"></a>

### DIFY-FE-DATA-04 — Update records by stable identity without overwriting unmodified fields

**Rule.** An edit—whether to a single record or a batch spanning pages—MUST target records
by stable identity so only values explicitly changed by that operation change. Use a partial
update where the endpoint supports it; where an endpoint requires full replacement, preserve
every unmodified field and never build a replacement payload from a partial summary or
unloaded page.

**Why.** List rows and visible pages omit full entity details and off-page selections.
Sending a partial payload to a full-replacement endpoint—or building a full replacement from
incomplete view data—silently erases fields the user never saw or intended to change.

**Evidence.** [665fcad6551] passed the full selection into document metadata editing.
[5f61ca5e6f5] marked updates to documents outside the loaded page as partial while
preserving existing values on loaded records.

**Check.** Give both A on page one and B on page two an existing shared field plus extra
fields outside the edit. Select A and B, leave C unselected, reorder the list and edit the
existing shared field from page two. Reload all three records. Only the edited field on A
and B should change, while A's and B's extra fields and C remain intact.

<a name="dify-fe-data-05"></a>

### DIFY-FE-DATA-05 — Restore explicit navigation state before applying preferences

**Rule.** When a route represents a selection or filter, navigation MUST honour its explicit
values ahead of remembered preferences. Back and Forward must restore the state represented
by each history entry.

**Why.** Applying the last local choice after reading a link silently changes its destination.
Reinitialising filters on return makes the user find the same result again.

**Evidence.** [5a7a9552105] gave a linked conversation precedence over local storage.
[7106ba8a5a9] preserved Studio list filters across navigation.

**Check.** Remember A, open a valid link to B and verify B. Open a detail from a filtered list.
Use Back and Forward, then reload the list URL in a fresh browser context. Check the target
and every filter encoded in the corresponding entry.

<a name="dify-fe-data-06"></a>

### DIFY-FE-DATA-06 — Resolve each destination against its deployment base once

**Rule.** App routes and directly requested app assets MUST resolve under their deployment
base exactly once. Preserve the logical path, query and fragment even when a route segment
has the same name as the base.

**Why.** A router can supply the base for navigation while the browser resolves a worker URL
independently. Removing a matching first segment can also erase part of a valid route.

**Evidence.** [3960b571029] resolved the PDF worker under the configured base. [500dccc4e79]
checked links, programmatic navigation and redirects where the route matched the base.

**Check.** Mount at `/docs`. Follow a link and a redirect to the logical route
`/docs/42?view=all#notes`. Verify the browser reaches `/docs/docs/42?view=all#notes`
(first `/docs` is the deployment base, second `/docs` is the route segment) and requests
the app's `worker.js` at `/docs/worker.js`. Repeat at the root deployment.

<a name="dify-fe-data-07"></a>

### DIFY-FE-DATA-07 — Isolate or discard client state across account and workspace boundaries

**Rule.** Signing out, changing accounts or switching workspaces MUST clear or isolate every
class of session- or tenant-scoped client state—cached reads, in-memory stores, mounted view
drafts and in-flight callbacks—so nothing from the previous session can render, submit or
update under the next. Preserve only anonymous or explicitly deferred state defined to
survive that boundary.

**Why.** Client caches, component drafts and stores outlive a soft navigation. Isolating
cache keys alone still lets mounted forms, local stores or late callbacks leak another
account's draft or permissions into the new session.

**Evidence.** [4808976d0c2] reset frontend session, permission and workspace state on logout.
[65f87a36120] scoped Web App query keys and invalidation to their session context.
[4d592eb066b] kept explicitly deferred conversations intact across sign-out.

**Check.** Under account or workspace A, enter an unsaved draft and leave a read in flight.
Switch to B (or sign out and sign in as B), then deliver A's delayed response. Even with
isolated cache keys, verify B neither displays nor submits A's draft and A's callback cannot
update B. Separately verify explicitly preserved anonymous history remains available.

<a name="dify-fe-data-08"></a>

### DIFY-FE-DATA-08 — Roll back optimistic writes selectively and recover cleanly from failures

**Rule.** An optimistic update MUST cancel matching in-flight reads before writing and guard
concurrent writes so a confirmed refusal restores only the fields it changed without
reverting a newer pending intent, and restores the last confirmed state if all overlapping
writes fail. When a read fails, end its loading state and ensure retrying issues a fresh
request instead of replaying a cached error. When a write's outcome is unknown after a lost
response, reconcile server state or rely on replay guarantees under
[DIFY-FE-ASYNC-06](async-and-streaming.md#dify-fe-async-06) and
[DIFY-EXT-14](../external-services-and-contracts.md#dify-ext-14) rather than blindly issuing
a duplicate write.

**Why.** Rolling back a whole cached object wipes unrelated fields updated in the meantime,
retrying an error boundary without resetting the failed query replays the same failure, and
re-sending an unconfirmed write can duplicate a record the service already committed.

**Evidence.** [510f991fcf3] added sequence-guarded optimistic updates with field-scoped
rollback. [2efe55a38f0] ended loading states on failure while keeping active forms intact.
[d10296bcae6] connected query error reset to the error boundary so retry refetches.

**Check.** Trigger two rapid optimistic updates on the same record while an unrelated field
changes: reject only the first and verify the newer intent and unrelated field survive;
reject both and verify the record returns to the last confirmed value while preserving the
unrelated field. Fail an initial query, click Retry and confirm a new request runs and ends
loading. Lose a write response after commit and verify recovery reconciles without creating
a duplicate.

<a name="dify-fe-data-09"></a>

### DIFY-FE-DATA-09 — Gate views, queries and entry points on authoritative policy

**Rule.** Access gating, feature entry points and restricted queries MUST wait for
authoritative permissions, workspace policies and edition capabilities rather than acting
on bootstrap defaults. Enforce the same policy consistently across every entry point so
unauthorised users cannot trigger restricted actions or premature queries, and distinguish a
permission denial from an empty or unavailable list. Whether an unavailable control is
hidden, disabled or read-only follows the capability specification.

**Why.** Deciding from initial defaults fires unauthorised queries or exposes restricted
actions prematurely. Checking a policy on only one primary button leaves secondary links,
menus or imports open to conflicting behaviour.

**Evidence.** [98260284b29] enforced the workspace plugin policy across all install actions.
[92629068d2f] restricted Enterprise-only deployment queries by edition. [3ba0e701383]
surfaced permission denials distinctly in the roster.

**Check.** Delay the permissions and capabilities response while mounting a gated view and
verify restricted queries do not fire before authority arrives. Deny one policy and inspect
every entry point—toolbar, menu, link and detail view—confirming unauthorised users cannot
execute the restricted action from any path (whether hidden, disabled or read-only as
specified) and that denied views report lack of permission rather than an empty set.

[cfbeaf5dbdb]: https://github.com/langgenius/dify/commit/cfbeaf5dbdb63c5975678db34f27853cbd1d6040 '2026-12-24'
[99205ff9993]: https://github.com/langgenius/dify/commit/99205ff999314aa844fcc77cc0ab641d74fe3b30 '2026-12-24'
[b110a7dd748]: https://github.com/langgenius/dify/commit/b110a7dd748456bd397dd27358dadd12431d2266 '2026-12-08'
[a8aa445900c]: https://github.com/langgenius/dify/commit/a8aa445900c1d7ceda7b23627809d525584f63e7 '2026-11-26'
[8621a05f304]: https://github.com/langgenius/dify/commit/8621a05f3043f7968dda039caef9df55a2141326 '2026-12-14'
[e8b9a3c7fae]: https://github.com/langgenius/dify/commit/e8b9a3c7faec6b1d9dccbe416753e4831b5e8165 '2026-10-27'
[7bcfd26e1cd]: https://github.com/langgenius/dify/commit/7bcfd26e1cd124600e38592d6b335750a0af42f2 '2026-11-25'
[cbacad7eef6]: https://github.com/langgenius/dify/commit/cbacad7eef6caa861dda6292dd8825c17563e0f8 '2026-12-28'
[665fcad6551]: https://github.com/langgenius/dify/commit/665fcad6551dfa0f95709692b05db927b98071bf '2025-07-27'
[5f61ca5e6f5]: https://github.com/langgenius/dify/commit/5f61ca5e6f5c93cd3e231f11bcf3d7b20ad4589a '2025-11-21'
[5a7a9552105]: https://github.com/langgenius/dify/commit/5a7a955210575a18baeef37eb32a9bbe35db73a0 '2026-04-28'
[7106ba8a5a9]: https://github.com/langgenius/dify/commit/7106ba8a5a9059dada64faf17c2fad58beb6db3f '2026-10-21'
[3960b571029]: https://github.com/langgenius/dify/commit/3960b5710292c584102b918b982481c252b3be6f '2026-09-26'
[500dccc4e79]: https://github.com/langgenius/dify/commit/500dccc4e79a37f36049ca2b1af0fa2948d8eb41 '2026-12-25'
[4808976d0c2]: https://github.com/langgenius/dify/commit/4808976d0c22e95067ddb2cff176b4d30513a1d0 '2026-09-28'
[65f87a36120]: https://github.com/langgenius/dify/commit/65f87a3612070f3ce12a399ab0c5b2423495633b '2026-12-01'
[4d592eb066b]: https://github.com/langgenius/dify/commit/4d592eb066ba122f6649be13d3e2d80a76687436 '2026-11-30'
[510f991fcf3]: https://github.com/langgenius/dify/commit/510f991fcf3ff92b91af9876f06d3a4e993f2706 '2026-12-02'
[2efe55a38f0]: https://github.com/langgenius/dify/commit/2efe55a38f09042919dcd9e7b7e4e87d8df8ff13 '2026-12-23'
[d10296bcae6]: https://github.com/langgenius/dify/commit/d10296bcae6ca62a91dbe7b270504d19e0ef3bfa '2026-12-02'
[98260284b29]: https://github.com/langgenius/dify/commit/98260284b299d0aecbd4140dd1be1267aa2bc709 '2026-12-24'
[92629068d2f]: https://github.com/langgenius/dify/commit/92629068d2f6873990b59d3e617fc22be988268c '2026-12-03'
[3ba0e701383]: https://github.com/langgenius/dify/commit/3ba0e701383a66e2e35f04b9651547cf27a1f003 '2026-12-04'
