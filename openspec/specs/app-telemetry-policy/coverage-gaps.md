# Coverage gaps: App telemetry policy

| Scenario | Status | Note |
| --- | --- | --- |
| Built-in credential redaction preserves usage counters and input immutability | untested | Exercise nested JSON, header pairs, allowlisted counters and immutability with built-in redaction enabled. |
| Path-targeted mutation hashes or masks identifiers without altering other fields | untested | Verify wildcard selection, deterministic hashing, masking and preservation of unrelated values. |
| Unsafe custom regular expressions are rejected | untested | Reject overlong patterns and unsafe nested quantifiers before saving a policy. |
| Policy management respects workspace boundaries | untested | Check access to policy reads, edits and previews from another workspace. |
| Concurrent policy update is rejected as a conflict | untested | Race two updates based on the same version and check that the winning policy survives. |
| Disabled or absent App policy bypasses custom evaluation | untested | Compare disabled and absent policies with ordinary persistence and trace delivery. |
| Dry-run previews both persistence and trace outcomes without side effects | untested | Check decision fields, rule IDs, transformed samples and the absence of saved data after preview. |
| Policy edits do not change a paused run | untested | Edit policy during a pause and compare the resumed run with a newly started run. |
| Early pre-persist rejection writes no run logs yet returns full workflow output | untested | Observe every run, node, log and offload backend during rejected blocking and streaming requests. |
| Human Input and Agent pauses preserve resumability under early rejection | untested | Pause and resume rejected runs, then verify removal of temporary control state. |
| Late pre-persist decision filters nodes and hides rejected runs from app logs | untested | Compare late decisions with and without matching node data and check storage after cleanup. |
| Mutated fields are redacted before object-storage offload without altering live node output | untested | Check the database and oversized offloaded payload alongside live output and downstream inputs. |
| First-turn inputs remain protected on both conversation and message readback | untested | Read conversation and message inputs after the first turn and verify continuity and the absent run link. |
| A protected query cannot reappear in a conversation title | untested | Check both initial and updated titles, stored messages and the live reply with a sensitive query prefix. |
| Reload and continue after dropping the first turn | untested | Reload after a dropped initial turn and check the next turn's memory and count. |
| A dropped reply cannot become a branch parent | untested | Try both transient and saved parents and verify history on the resulting branch. |
| EE - Enterprise receives a snapshot when persistence and provider export are rejected | untested | Reject provider delivery and persistence together and check enterprise delivery, metrics and storage reads. |
| Accepted trace rules respect disabled content capture | untested | Verify an accepting policy cannot restore content disabled at the provider. |
| No sink remains after filtering | untested | Count emitted events and missing-run lookups with all destinations filtered out. |
| An accepted provider still receives an unpersisted run | untested | Verify snapshot delivery with no persisted run and an accepted provider. |
| A node output admits a trace and identifiers are masked for export | untested | Check the root and node masks independently of the stored and assembled payloads. |
| Terminal recovery cannot reverse a collector rejection | untested | Exercise reconciliation, redelivery and manual retry after a collector rejection and policy change. |
| Recovery and retry preserve the original mutation | untested | Recover a missing accepted terminal, retry export after a policy change and compare hashes. |
| A policy evaluation error respects the configured failure mode | untested | Inject an evaluation failure under each mode and verify delivery, logging and caller results. |
