# Coverage gaps: workflow-debugging-and-inspection

These assertions still need linked tests. Partial entries identify what the existing tests leave unchecked.

| Scenario | Status | Note |
| --- | --- | --- |
| Non-editing workspace member can inspect node outputs and latest runs but cannot run debug steps without RBAC | untested | Verify non-editors can inspect outputs and latest runs but cannot debug nodes or read draft variables. |
| EE - Per-app RBAC separates layout-view variable inspection from test-and-run execution | untested | Compare layout-only access to inspection, execution and preflight with a maintainer's access. |
| Targeted node and container debug runs ignore unconfigured tools outside their scope | untested | Compare full-draft and targeted runs with an unrelated unconfigured tool and check OAuth refresh and reconnection cases. |
| Single-node debug merges nested overrides with stored draft variables and blocks environment overrides | untested | Merge nested overrides without changing environment values and reject container or missing-input requests. |
| Container debug run computes child outputs live and preserves active Chatflow preview conversations | untested | Check live child outputs, outer draft variables, preview continuity and latest-run lookup after container debugging. |
| Debug runs isolate draft variables per editor and offload oversized outputs without losing runtime fidelity | untested | Check editor isolation, failed siblings, file ownership and signed downloads, then pass full offloaded content to a downstream node. |
| Resetting draft variables restores defaults or prior outputs, removes sourceless entries, and rejects secrets | untested | Restore defaults and previous outputs, remove orphaned entries and reject secret resets or stale-type edits. |
| Manual conversation draft-variable edits stay isolated from ongoing Chatflow preview conversations | untested | Compare manual edits with values in ongoing and restarted previews and verify old agent workspaces retire. |
| Node Output Inspector serves frozen-graph outputs, check results, signed file previews, and live updates | untested | Inspect frozen outputs, live events, truncation, signed file previews and missing or failed checks before and after completion. |
