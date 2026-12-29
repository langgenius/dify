# Coverage gaps: workflow-authoring

These assertions still need linked tests. Partial entries identify what the existing tests leave unchecked.

| Scenario | Status | Note |
| --- | --- | --- |
| Read-only workspace member can view comments and presence but cannot access drafts without RBAC | untested | Check that non-editors can read comments and presence but cannot read drafts, save, publish or post comments. |
| EE - Per-app RBAC separates layout viewing, editing, and release management | untested | Open the canvas without seeding a draft and check edit and release permissions separately. |
| EE - Layout viewers can synchronize a draft directly | untested | Sync a valid graph and features with layout-view permission alone, then verify a dedicated variable update fails. |
| EE - Workspace membership permits listing and creating canvas comments | untested | List and post comments without per-app grants and verify both operations hide cross-workspace apps. |
| First open initializes mode-specific starter graphs without duplicating concurrent creations | untested | Open each app mode concurrently and verify one starter draft, the expected nodes and conflict recovery. |
| Saved draft canvas edits survive reload and control draft runs | partial | Reject stale revisions and compare which concurrent feature and variable edits survive collaborative and ordinary saves. |
| Clearing a canvas to an empty graph requires explicit confirmation | untested | Compare automatic and confirmed saves of an empty graph over existing nodes. |
| Invalid topology, cross-container connections, and mode-incompatible nodes are rejected | untested | Exercise cycles, mixed trigger and Start nodes, cross-container edges, mode mismatches and duplicate End outputs. |
| Incompatible authentication and excessive Cloud branch depth block publication | untested | Check end-user authentication and branch depth failures before version creation. |
| Referencing an exclusively branched node without an aggregator warns without blocking publication | untested | Publish with a branch-dependent reference and check that the warning accompanies a successful release. |
| EE - Publishing or converting an evaluation workflow enforces edition, plan, mode, and node rules | untested | Check evaluation eligibility by edition, plan and graph, including repeated conversion and preservation of the active version on failure. |
| Incomplete tool credentials allow draft saves but block publication | untested | Verify the draft saves and publication fails for incomplete tool credentials across editions. |
| EE - An inactive model or invalid load-balancing credential blocks publication | untested | Reject an inactive model or one disallowed load-balancing entry before version creation. |
| Mode-specific features validate per app type and legacy image settings normalize | untested | Check normalized legacy uploads and the feature set retained for each app mode. |
| Updating environment variables preserves masked secrets and rejects duplicate names or invalid placeholders | untested | Rename a masked secret, add an LLM variable and check deletion, name collisions and invalid placeholders. |
| Conversation variables enforce Chatflow mode, description length limits, and selector updates | untested | Check the 255-character boundary, selector updates on rename and rejection in Workflow mode. |
| First publication creates an immutable numbered snapshot | partial | Check version #1, snapshot immutability and the title and release-note length limits. |
| Published executions remain isolated from draft edits until republished | partial | Verify the version number advances when the updated result goes live. |
| Active and tool-bound versions are protected from deletion while older versions restore cleanly to draft | untested | Check protected versions, author filtering, number reuse and restoration of old secrets without changing the live version. |
| Convert a Completion or Basic Chat app into a new Workflow or Chatflow draft | partial | Inspect the converted graph, publication state and original app, and cover Chatflow conversion and unsupported modes. |
| Comments validate mentions, enforce strict creator-only edits and deletes, and resolve idempotently | untested | Check mention recipients, malformed IDs, creator-only changes, repeated resolution and replies after resolution. |
| Visible tab assumes leadership for collaborative graph saves while Cloud Sandbox is denied | untested | Transfer leadership to the visible tab, preserve concurrent settings and reject Cloud Sandbox joins. |
| Natural-language generation validates instructions and tools and preserves variables when refining a draft | untested | Check blank and oversized prompts, unavailable tools, stale revisions and preservation of draft settings during refinement. |
