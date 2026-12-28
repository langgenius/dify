# Placement and wiring

Use real IDs for existing nodes and fresh aliases for new nodes. The first creation is at the
chosen point; subsequent nodes normally continue right. `move` uses pixel offsets `dx,dy` from the
chosen point or a `target` node. Positive values mean right/down. Moving coordinates preserves scope.

Aliases last for one generation. For a missing link endpoint, supply a requested creation using
that alias, or emit `bind_alias` with `id` equal to the missing alias and `target` equal to the
known canvas ID. Never guess the endpoint or emit the same link again.

For `link` and `unlink`, `id` is the source, `target` is the destination and `handle` is the
source branch (default `source`). Skip existing links. To insert C between A and B, unlink A→B,
link A→C and C→B, preserving the original handle and B's bindings unless the data path changes.

Define containers first. Set `parent` on children. Child coordinates are local to the parent;
omit them for automatic placement. Link `alias.start` to the first child. For an existing container
use its actual entry ID. External paths connect to and from the container. Never wire a child
directly to a root step. An internal link with explicit `parent` can nest an isolated root target.
Inspect external references and preserve the branch handle. Never delete and recreate to fix scope.

Use `inspect_node` and `find_references` before a structural change. `validate_workflow` checks
the current private draft. The original canvas file does not reflect subsequent edits.
Use `apply_edits` for changes that must succeed together. For example, unlink obsolete edges,
replace affected bindings, use `move_to_container` with `id` and `parent` for the isolated step,
then link it within the destination. The editor validates the resulting group.

Disconnect with `unlink`. Delete nodes only on explicit request. Deletion removes incident edges
and a container's children. Remove branch-only terminal nodes when removing the whole branch.
Keep shared descendants, Start, entries and unrelated steps. Repair obsolete references and
reconnect the surviving path when requested.

Use `find_references` to locate consumers. A new edge alone leaves the old output reference in
place. Reconnect and replace surviving references before finishing. If `final_result` reports
a missing binding, append the correction without repeating the deletion. If an Answer would change from a generated summary
to raw records, clarify which content to show unless the author already specified it.
