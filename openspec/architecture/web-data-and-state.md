# Web data and state

Apply these rules to client requests, cached results, user edits, navigation and live updates.

## Rules

<a name="dify-web-01"></a>

### DIFY-WEB-01 — Route requests through the client that owns the contract

**Rule.** For operations covered by a generated client, web callers MUST use its request types
and query and mutation definitions. Avoid local copies of transport types and casts that bypass
validation. Skip requests until all required inputs exist. Convert display values to the
operation's declared input without mutating the draft.

**Why.** A copied type can keep compiling after a wire change. A fabricated identifier can send
a request for the wrong target and populate a valid cache entry.

**Evidence.** [a8c51cd13d0] removed casts around client results. [51a028ca684] replaced
placeholder parameters with skipped queries.

**Check.** Mount a view without its required identifier and attempt a refresh. Expect no
request. Supply the identifier and verify the outgoing payload and parsed response through the
real client.

<a name="dify-web-02"></a>

### DIFY-WEB-02 — Submit each indivisible user decision as one operation

**Rule.** An all-or-nothing action MUST use a single atomic server operation. Skip redundant
writes and guard repeat activation through completion. If the contract permits partial success,
track each part by target and input revision. Resolve uncertain results before retrying and
resend only failed parts.

**Why.** A browser can stop halfway through sequential writes. Retrying the whole sequence may
then apply completed steps twice.

**Evidence.** [d80a16f715c] combined changes to a whole group in one request. [0d791839e61]
skipped a switch when the selected target was already active.

**Check.** Reject one member of an atomic update and verify every record remains unchanged. Then
lose the response to a successful update. Verify recovery checks the outcome before any repeat
write.

<a name="dify-web-03"></a>

### DIFY-WEB-03 — Establish the full target set before offering a bulk action

**Rule.** A bulk action covering an entire group MUST resolve all eligible members on the server
or from a complete client result. If a page limit prevents this, disclose the incomplete result
and withhold the action. Track explicit selections by stable identifier across pages. Preserve
members outside the editable scope on replacement.

**Why.** A visible page can omit both selected and locked records. Equally sized sets can
contain entirely different members.

**Evidence.** [665fcad6551] passed selected identifiers separately from the rows visible on the
current page.

**Check.** Select items on two pages and inspect the submitted identifiers from a third page.
Verify both selections survive. Truncate the result and verify the whole-group action is
unavailable.

<a name="dify-web-04"></a>

### DIFY-WEB-04 — Derive the view from one authoritative query result

**Rule.** Components MUST derive server-backed values directly from the owning query. Store
local choices and unsaved edits separately. Distinguish missing inputs, pending reads, failures
and confirmed empty results. Revalidate selections against authoritative data and use the same
effective values for display, validation and submission.

**Why.** A synchronised copy can briefly restore stale data after a refresh. Treating loading as
absence can erase a valid selection or reapply a default over an explicit clear.

**Evidence.** [ccbf7b061a5] derived a list from its query cache and preserved edits when delayed
results arrived.

**Check.** Select a record, start a refresh and clear an optional field. Fail the refresh, then
retry successfully. Verify the selection survives uncertainty and the submitted value preserves
the clear.

<a name="dify-web-05"></a>

### DIFY-WEB-05 — Poll only while observed work can progress independently

**Rule.** Polling MUST follow the accepted operation's identity and authoritative status. Stop
when work settles or requires intervention, access is revoked or the last observer leaves.
Distinguish a failed status read from failed work. Bound recovery from transient read errors and
refresh dependent results on completion.

**Why.** A stale running state can generate traffic indefinitely. A job can also finish between
polls, so requiring an observed running state can miss completion entirely.

**Evidence.** [d6382f10e74] tied polling to outstanding items. [30d7fbbf4cc] reconciled
dependent results with completed work.

**Check.** Complete a job before the first poll. Verify one completion notification and no
further status reads. Repeat with an outstanding read, remove the last observer and verify its
late response schedules nothing.

<a name="dify-web-06"></a>

### DIFY-WEB-06 — Define cache updates alongside each write operation

**Rule.** A write MUST declare which cached results it updates, evicts or refreshes. Compose
local callbacks with that policy. Prevent reads begun before the write from replacing confirmed
changes. Roll back only the failed operation's optimistic edits. Verify required refreshes
succeeded before enabling actions that depend on fresh data.

**Why.** A successful write can appear lost if invalidation joins an older read or a caller
replaces the shared callback.

**Evidence.** [17cb5171621] preserved shared callbacks when callers supplied their own.
[a8aa445900c] restarted reads that predated a write.

**Check.** Hold a list response. Register a local success callback and delete one item. Release
the stale response. Verify the callback runs once, the item stays absent and unrelated caches
remain intact.

<a name="dify-web-07"></a>

### DIFY-WEB-07 — Give each actionable failure one visible owner

**Rule.** A failed operation MUST have one place responsible for explaining it and offering
recovery. Preserve the validated reason across layers, provide a safe fallback and treat
intentional cancellation silently. Distinguish a failed write from a failed refresh after a
confirmed write. Retry only the failed stage.

**Why.** Duplicate notifications obscure the next action. Suppressing global reporting without
local handling can make a failed read look like an empty collection.

**Evidence.** [a5d95213de6] coordinated shared and local reporting. [2695025ecff] added visible
error states to previously silent reads.

**Check.** Save in a dialog, acknowledge the write and fail its refresh. Verify one message
distinguishes the saved change from the failed refresh, then retry. Expect a read and no second
write.

<a name="dify-web-08"></a>

### DIFY-WEB-08 — Search and sort the collection before paging the results

**Rule.** For a remotely paginated collection, the server MUST apply search, filters and global
order before pagination. Reset the cursor when criteria change. Keep the input mounted, cancel
pending searches on clear and prevent actions on stale matches. Stop automatic paging after a
repeated cursor or exhausted retries.

**Why.** Filtering loaded rows hides matches on unvisited pages. A delayed reply can repopulate
a cleared search and make Enter activate an obsolete result.

**Evidence.** [e8b9a3c7fae] moved search to the server. [7bcfd26e1cd] stopped automatic requests
after a page failed.

**Check.** Place the only match beyond the first page. Find it without downloading intervening
pages, then clear a second search before its reply. Verify focus stays in the field and the late
match stays inactive.

<a name="dify-web-09"></a>

### DIFY-WEB-09 — Encode shareable view state in the URL

**Rule.** Shareable tabs, filters and page positions MUST use a common URL parser and
serialiser. Valid explicit values take precedence over saved preferences. Validate incoming
values, reset incompatible cursors on filter changes and settle pending URL updates before
navigation. Keep sensitive data and unsaved edits out of links.

**Why.** A recipient's stored defaults can silently change the linked view. A delayed filter
update can also overwrite the next history entry.

**Evidence.** [5a7a9552105] gave a linked selection precedence over local storage. [7106ba8a5a9]
preserved list filters through detail navigation.

**Check.** Open a shared link in a browser with conflicting preferences. Change a filter and
immediately open an item. Go back and verify the latest filter and a compatible page position.

<a name="dify-web-10"></a>

### DIFY-WEB-10 — Count the same items that the corresponding list exposes

**Rule.** A displayed total and its underlying list MUST use the same unit, eligibility
criteria, filters and time bounds. Define identity before combining sources. Deduplicate before
applying a display limit. Label partial totals and distinguish missing measurements from zero.

**Why.** Group headers, duplicate entries or hidden filters can inflate a count while leaving
users unable to locate the items it promises.

**Evidence.** [0257f20b487] excluded directories from a file count that previously included
every entry in the hierarchy.

**Check.** Build a result with nested groups, duplicate identifiers and one excluded item.
Compare the total with the distinct eligible identifiers across all pages. Repeat after changing
the filter and refreshing.

<a name="dify-web-11"></a>

### DIFY-WEB-11 — Bind drafts to a specific record and confirmed revision

**Rule.** An editor MUST preserve unsaved changes through refreshes and reconcile untouched
fields against the current record. Apply edits only to a compatible revision or request conflict
resolution. Keep the editor open until the save succeeds and the cache used on reopening
reflects the change. Keep any later edits pending.

**Why.** A refresh can erase an edit mid-keystroke. Attaching a new revision to an old full
replacement can silently overwrite another writer's changes.

**Evidence.** [72faca25921] kept forms mounted during refresh. [7cd11ab7ab6] retained failed
drafts and based independent field saves on confirmed values.

**Check.** Edit one field while another writer changes a sibling. Refresh, fail the save and
retry. Reopen and verify both edits survive. Repeat with competing changes to the same field and
expect explicit resolution.

<a name="dify-web-12"></a>

### DIFY-WEB-12 — Separate transfer progress from server completion

**Rule.** Long-running operations MUST follow the service's completion and timeout contract.
Keep an upload pending until the service acknowledges it. Offer cancellation and distinguish
stopping the local wait, requesting cancellation and receiving confirmation. Elapsed time alone
cannot establish failure or make a repeat write safe.

**Why.** All bytes can reach the server while processing continues. An arbitrary browser timer
can report a failure even as the server commits the change.

**Evidence.** [bf38ee59228] removed a premature upload cutoff. [a6ea1b0f9bd] scoped cancellation
to the active transfer.

**Check.** Delay acknowledgement after sending the final byte. Verify the UI still shows pending
work. Cancel before dispatch and again after dispatch. Only the first case guarantees that the
request never reached the service.

<a name="dify-web-13"></a>

### DIFY-WEB-13 — Handle unavailable and denied browser capabilities

**Rule.** Before relying on an optional browser API, callers MUST check availability and handle
rejection. Preserve the operation's guarantees in any fallback. If equivalent behaviour is
unavailable, explain the limitation and offer a deliberate alternative. Start gesture-dependent
operations during user activation and report success only after confirmation.

**Why.** A capability may exist in development yet be absent in another deployment or denied
inside an embedded frame. A premature success message can leave users pasting an earlier value.

**Evidence.** [71fa14f7915] added a fallback for an unavailable clipboard API. [1848a09d8e3]
removed an environment-specific dependency from identifier generation.

**Check.** Test a missing clipboard API and a rejected write separately. Check the resulting
clipboard value or failure feedback, restored selection and absence of an unsolicited download.

<a name="dify-web-14"></a>

### DIFY-WEB-14 — Bind asynchronous results to their owner and request

**Rule.** Cache keys MUST distinguish every input that changes the result. Include session and
resource scope without exposing credentials. Share pending work only among compatible consumers.
Check the owner and request sequence before applying a result, showing an error or clearing a
loading flag. Cleanup must respect remaining consumers.

**Why.** Two requests for the same identifier can finish in reverse order. Comparing only the
current identifier accepts stale results after switching away and back.

**Evidence.** [e891bf8ba95] rejected replies for a replaced binding. [e316d5b5a85] isolated
pending work to the server request that started it.

**Check.** Switch from A to B and back to A. Complete the first A request last, once
successfully and once with an error. Verify only the latest request controls the view.

<a name="dify-web-15"></a>

### DIFY-WEB-15 — Prefetch only safe reads the destination can reuse

**Rule.** Speculative reads MUST have no observable side effects and satisfy the destination's
access checks. Share its parameters, cache key and freshness policy. Wait for deliberate pointer
or keyboard intent, coalesce concurrent requests and keep optional prefetches off the critical
rendering path.

**Why.** A passing pointer can mark unseen items as read. A mismatched key can make navigation
pay for the same data twice.

**Evidence.** [d43e498df5e] used the destination's query options and remembered filters when
prefetching from navigation.

**Check.** Cross a list quickly, then focus and hover one link. Open it while the request is
pending and again with a fresh result. Expect one network read and no visit recorded before
activation.

<a name="dify-web-16"></a>

### DIFY-WEB-16 — Distinguish stream completion, failure and cancellation

**Rule.** A stream consumer MUST settle each attempt once according to the protocol. Distinguish
successful completion, transport interruption, invalid input, explicit failure and intentional
cancellation. On terminal failure, settle outstanding progress, preserve completed steps and
report the error once. Ignore later events for that attempt.

**Why.** A connection can close after delivering only part of a result. Treating every closure
as success presents incomplete data as final.

**Evidence.** [f962c9e47af] settled active progress after a failure. [dbe10799e38] suppressed
error notifications for deliberate cancellation.

**Check.** Send a partial result, a failure with no message, a late success and then end the
stream. Expect one failure and no active progress. Cancel a fresh attempt and verify quiet
termination.

<a name="dify-web-17"></a>

### DIFY-WEB-17 — Match parallel and replayed events to individual executions

**Rule.** Each invocation MUST have a stable identity across live updates, reconnect snapshots
and stored history. Use that identity for displayed rows, updates and pending actions. Merge a
replay into its existing entry, preserving newer terminal outcomes and unrelated results.

**Why.** Two invocations of the same operation can complete in reverse order. Appending to the
latest row attributes one result to the other. Replaying a start can reopen completed work.

**Evidence.** [aa0924a4a77] matched parallel results to their originating calls. [7647b9dd047]
reconciled repeated events by execution identifier.

**Check.** Start the same operation twice, complete the second, reconnect and replay both
starts. Fail the first. Verify two rows, the correct result on each and no remaining pending
actions.

<a name="dify-web-18"></a>

### DIFY-WEB-18 — Apply the destination base path once and preserve URL components

**Rule.** URL builders MUST distinguish routes expanded by a router from addresses resolved
directly by the browser. Apply the destination's base path exactly once. Change only the
intended component, preserving unrelated parameters, repeated values and fragments. Decode each
nested URL layer once. Resolve duplicate keys according to the field contract.

**Why.** A route that works at the origin root can silently direct a browser outside a
deployment under a subdirectory. Rebuilding a query as a map can discard repeated values.

**Evidence.** [5985055aef7] removed a redundant router prefix. [3960b571029] supplied a missing
prefix for a browser-loaded worker.

**Check.** Exercise routed navigation and a direct browser request at the root and under a
prefix. Verify final paths and round-trip a link containing repeated parameters and a fragment.

<a name="dify-web-19"></a>

### DIFY-WEB-19 — Preserve reference identity when copying or restoring graphs

**Rule.** A copy MUST allocate fresh identifiers before rewriting internal references and edges.
Map each original reference once using its schema, preserve external references and literal
values, and derive parentage from the destination. Restoring the same graph MUST retain its
identifiers. Commit a rename and its reference updates together.

**Why.** A copy can look correct while still reading the original node. Repeated substitutions
can redirect references when a new identifier matches another source identifier.

**Evidence.** [f9966c2ee4c] remapped internal references on insertion. [6b88a6e0c44] extended
the mapping to version-specific reference fields.

**Check.** Copy linked nodes containing an external reference and an identical-looking literal.
Save and reload. Verify internal links resolve within the copy, both other values survive and
the source remains unchanged.

[a8c51cd13d0]: https://github.com/langgenius/dify/commit/a8c51cd13d05a446e00e6d6291e0fe8e6c464851 '2026-11-25'
[51a028ca684]: https://github.com/langgenius/dify/commit/51a028ca684a8eac633574d260cedef776fb68ba '2026-11-25'
[d80a16f715c]: https://github.com/langgenius/dify/commit/d80a16f715c91d0dbeee21fa2c280fcd2a8c726b '2026-11-27'
[0d791839e61]: https://github.com/langgenius/dify/commit/0d791839e619ace81c3e601bb4d03e155ec5fc45 '2023-08-02'
[665fcad6551]: https://github.com/langgenius/dify/commit/665fcad6551dfa0f95709692b05db927b98071bf '2025-07-27'
[ccbf7b061a5]: https://github.com/langgenius/dify/commit/ccbf7b061a57fc7d84266ab9052f387f41445010 '2026-11-25'
[d6382f10e74]: https://github.com/langgenius/dify/commit/d6382f10e742fb1e216ce50a4c93fdb376712fff '2026-11-25'
[30d7fbbf4cc]: https://github.com/langgenius/dify/commit/30d7fbbf4cca48d33b97772f00bd93a01478bcba '2026-11-25'
[17cb5171621]: https://github.com/langgenius/dify/commit/17cb5171621b33f52de1bec686841ce6d4f1185a '2026-11-26'
[a8aa445900c]: https://github.com/langgenius/dify/commit/a8aa445900c1d7ceda7b23627809d525584f63e7 '2026-11-26'
[a5d95213de6]: https://github.com/langgenius/dify/commit/a5d95213de6aa434cbcfd0dd5c3b48c43bd861ca '2026-11-26'
[2695025ecff]: https://github.com/langgenius/dify/commit/2695025ecffff8d78b5cfb7d354159eec0faa78a '2026-11-26'
[e8b9a3c7fae]: https://github.com/langgenius/dify/commit/e8b9a3c7faec6b1d9dccbe416753e4831b5e8165 '2026-10-27'
[7bcfd26e1cd]: https://github.com/langgenius/dify/commit/7bcfd26e1cd124600e38592d6b335750a0af42f2 '2026-11-25'
[5a7a9552105]: https://github.com/langgenius/dify/commit/5a7a955210575a18baeef37eb32a9bbe35db73a0 '2026-04-28'
[7106ba8a5a9]: https://github.com/langgenius/dify/commit/7106ba8a5a9059dada64faf17c2fad58beb6db3f '2026-10-21'
[0257f20b487]: https://github.com/langgenius/dify/commit/0257f20b487d01faa7891e3cc3ba13f1bdbe8565 '2026-11-03'
[72faca25921]: https://github.com/langgenius/dify/commit/72faca25921d20ebbbbd3bfb6899d3320b4fc6fc '2026-06-12'
[7cd11ab7ab6]: https://github.com/langgenius/dify/commit/7cd11ab7ab602c59a1ae999dc30351655eaaaa5f '2026-10-26'
[bf38ee59228]: https://github.com/langgenius/dify/commit/bf38ee59228878e6fce4af01851e4a46426b6486 '2026-10-28'
[a6ea1b0f9bd]: https://github.com/langgenius/dify/commit/a6ea1b0f9bd4e2a81376b56fed607cd63e886aeb '2026-11-22'
[71fa14f7915]: https://github.com/langgenius/dify/commit/71fa14f7915ce39bb2f8b51d6aac993b602a1c8a '2025-01-22'
[1848a09d8e3]: https://github.com/langgenius/dify/commit/1848a09d8e3edfd69709f4a18ee4aac9d45eb687 '2026-11-19'
[e891bf8ba95]: https://github.com/langgenius/dify/commit/e891bf8ba9520269efa0dc6a9a2377066aeb93b1 '2026-12-03'
[e316d5b5a85]: https://github.com/langgenius/dify/commit/e316d5b5a85c75c3d88712932262f5acb7779b57 '2026-11-17'
[d43e498df5e]: https://github.com/langgenius/dify/commit/d43e498df5e0941570beb12969d40dcadd5ec4cc '2026-12-02'
[f962c9e47af]: https://github.com/langgenius/dify/commit/f962c9e47af7f0b768197356014eec3d28759d7e '2026-07-17'
[dbe10799e38]: https://github.com/langgenius/dify/commit/dbe10799e38615f2f17d5a83b6d37cdcd51970f3 '2023-07-13'
[aa0924a4a77]: https://github.com/langgenius/dify/commit/aa0924a4a77e646b2d649f1f9d95397b34c63a8b '2026-10-18'
[7647b9dd047]: https://github.com/langgenius/dify/commit/7647b9dd047c80a410533ec8e218a14fd2309376 '2026-12-04'
[5985055aef7]: https://github.com/langgenius/dify/commit/5985055aef7be28e783e0accc6be3259fbcf3a62 '2025-07-19'
[3960b571029]: https://github.com/langgenius/dify/commit/3960b5710292c584102b918b982481c252b3be6f '2026-09-26'
[f9966c2ee4c]: https://github.com/langgenius/dify/commit/f9966c2ee4c7c4a4bc3680155085f9cf521a3ed3 '2026-07-31'
[6b88a6e0c44]: https://github.com/langgenius/dify/commit/6b88a6e0c44429b11760e1a1b1520ac96384a729 '2026-09-14'
