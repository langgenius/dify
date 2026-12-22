# New Agent shared editing

The shared resource is the normal `AgentConfigDraft`; Build drafts, conversations,
runtime workspaces, Preview sessions and selected versions remain account or tab
state. This implementation has no client leader and no public draft version.

Editors join the shared draft once the composer has loaded and they have edit
permission. The Workflow setting `ENABLE_COLLABORATION_MODE` does not gate Agent
editing. The server rechecks workspace membership and Agent edit access.

## Persistence and ordering

`AgentConfigDraft.collaboration_snapshot` stores a Loro document alongside its
materialized `config_snapshot`. The server locks the parent Agent before reading,
merging, validating and saving. The same lock orders ordinary draft commands,
Build checkout/application and publication. A successful `agent_sync` acknowledgement
means the transaction committed and every update dependency was integrated.
Malformed or dependency-incomplete updates roll back.

The `config` map contains canonical JSON-pointer leaf registers. Prompt text uses
`LoroText`. Model selection, direct feature settings and arrays use atomic
registers so structural changes cannot leave mixed object/null shapes. Concurrent
changes to distinct fields merge; concurrent changes to the same atomic register
resolve with Loro's deterministic last-writer rule. In particular, independent
changes within the same tools, skills, files or environment list are not merged
item by item.

Once the shared document is activated, a stale HTTP composer replacement receives
`agent_shared_draft_required` instead of overwriting merged edits. Existing server
commands (assets, restoration and Build application) reconcile their changes into
the same history. Session-factory listeners broadcast their canonical checkpoints
only after commit; rollback discards queued notifications. Socket.IO uses the
existing console authentication and cross-worker Redis manager.

## Client synchronization

The editor writes only locally changed fields. Prompt inputs retain the CRDT
frontier of the text they displayed, so a queued Lexical callback cannot delete a
remote insertion received meanwhile. Sending uses cumulative operations relative
to server-confirmed history; lost acknowledgements and rejected intermediate
states can be retried without replaying a stale whole draft.

The publish bar shows pending edits as syncing, or as unsynced when delivery
is interrupted. Once the last edit is acknowledged, the bar uses the server's
draft save time. A collaborator's newer checkpoint updates this time too.

IndexedDB retains unacknowledged CRDT history per authenticated workspace, account,
Agent and tab. Restoration occurs after an authorized join. Multiple offline tabs
have separate records; acknowledgement removes only captured, unchanged records
in a transaction. Other tabs' newer writes survive. Cached operations never change
the server through HTTP replacement. A new authenticated identity cannot upload
the previous identity's in-memory document. Local storage failure blocks the sync
barrier; pending edits remain visible. Browser unload warns about pending edits.

## Publication and Build

Publish first waits for the initiating tab's pending edits to be acknowledged.
The server validates a detached draft, then rechecks it under the Agent lock.
If the draft changes during validation, publication returns a version conflict
and preserves the newer edits. Changes after commit remain unpublished.
Publication notifications refresh
publication metadata without replacing private Build or Preview state. Causal
checkpoint metadata prevents an old published event from marking newer local
edits as published.

Build checkout stores a server-only fingerprint of shared configuration and Home.
Apply checks that fingerprint before creating a checkpoint and again under the
Agent lock before writing the result. A conflict returns
`agent_build_draft_conflict` (409), retains the Build result and
conversation, and explains copying needed changes before discarding and rebuilding
from the latest draft. There is no force-overwrite path. An existing private Build
can continue running or be discarded while collaboration is disconnected; applying
it to the shared draft still requires the synchronization barrier.
Existing Preview conversations retain their own workspace and Home when another
editor applies Build; new Preview conversations use the new shared Home. Future
runs still resolve configuration from the current shared draft.

## Awareness

Redis stores per-socket presence, active region and Prompt selection separately
from the draft. Every operation rechecks authentication, tenant and Agent edit
permission. Revocation evicts the socket from the room. Explicit leave/disconnect
removes only that tab. Heartbeats prune dead tabs after 45 seconds. The header
counts each connected tab, even for the same account. Each section shows
one avatar per other account active there, excluding all of the viewer's
tabs. Both groups show up to three avatars. Larger groups show two avatars and a
`+N` count that opens the full list for that group. A tab shares its
section, caret and selection only while it has focus. Switching away
keeps its header avatar online. Returning restores the current location.
Prompt selections use Unicode positions on the wire, locally anchored to
CRDT text so subsequent edits move both ends.
Each tab highlights other accounts' selections in their cursor colors, with
the caret at the moving end. Moving to another field or closing the tab
clears both. Collapsing a selection leaves the caret.
Awareness never changes draft dirtiness or publication.

## Local review and verification

Apply migration `a14c92d86e51` after `0e655babba65` before using this worktree's API.
The migration adds nullable collaboration metadata and preserves existing
materialized drafts.

Focused tests cover two clients, reordered edits, repeated queued typing, lost
acknowledgements, reconnection, cached recovery, identity changes, online/region
avatars, actual Chromium caret geometry, Unicode selection, publication barriers,
server command broadcasts, rollback and Build conflicts. Native IndexedDB tests
cover multiple tabs and compare-and-delete acknowledgements. A PostgreSQL
multi-thread merge/publication test is included in the CI container suite; local
collection does not constitute execution of that test.

After updating to `844e4d38321`, 334 focused backend tests, 510 Agent editor
unit tests and 13 Chromium tests passed. Web TypeScript, TSSlint, Ruff, focused
Pyrefly and import boundaries passed. Vite+ reported two existing truncated-text
warnings. Two Web clients using Loro 1.20.0 concurrently edited a snapshot
created by the Loro 1.17.1 Python binding. The server retained Chinese text, emoji and a configuration edit
in both delivery orders.

Useful focused commands from the repository root

```sh
DEBUG=false uv run --project api pytest api/tests/unit_tests/repositories/agent/test_agent_collaboration_repository.py api/tests/unit_tests/repositories/agent/test_agent_presence_repository.py api/tests/unit_tests/controllers/console/socketio/test_agent_collaboration.py
cd web
../node_modules/.bin/vp test run --project unit features/agent-v2/agent-editor --maxWorkers=2
../node_modules/.bin/vp test run --project browser features/agent-v2/agent-editor --maxWorkers=2
../node_modules/.bin/tsrs --runExternalCode --noEmit
```

Live multi-account acceptance against a complete running stack and sustained
multi-worker load remain unverified. CRDT history has no compaction policy in this
change. The browser cache depends on IndexedDB availability and browser storage
retention; acknowledged shared drafts are persisted in the server database.
