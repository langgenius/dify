# Design

## Configuration and prompt ownership

Use the existing Agent Soul and immutable configuration snapshots. Both target kinds use the Agent identity already shared by the roster and External Agent assets. Keep the existing Agent prompt token syntax. Composer compares the submitted and saved reference occurrences to recognize a deliberate new reference while leaving a pre-existing unresolved mention alone.

Only newly added targets require a write-time availability check. This preserves older references across target changes and lets the dedicated resolver report richer status later. Builder compares exact Agent tokens and preserves the current delegation settings when applying ordinary edits. It validates the current configuration inside the write transaction.

## Concurrent writes and replay

The existing Agent or inline-binding owner lock serializes additions, full saves, and removal. A narrow add matches its saved operation receipt before checking the revision or revalidating the target. The receipt records the original result while the response also reads the latest draft. Workspace, configuration scope, and editor identity bind every receipt. Draft and receipt changes share a database transaction. BYOA asset creation retains its separate transaction and existing recovery key.

The additive revision and receipt tables require no historical config backfill. Older snapshots use the normal default values when loaded. A managed draft requires revision-bearing clients for Composer changes.
