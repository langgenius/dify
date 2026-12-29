# Agent Trace Collection coverage gaps

| Scenario | Status | Note |
| --- | --- | --- |
| First frozen destination governs the entire run | partial | Check export after a provider switch and a change to content capture. |
| Disabled app freezes as not collected | partial | Assert that no spans reach storage or the provider after the app enables tracing mid-run. |
| Missing start snapshot fails closed instead of falling back | partial | Deliver a terminal without a start snapshot and check that no provider is contacted. |
| Oversized batch or per-run limit overflow is rejected | partial | Exercise the request body limit separately from the aggregate limits. |
| Secret keys are redacted even when content capture is enabled | untested | Check nested credential values in both the stored batch and the exported trace. |
| Content capture disabled strips prompts, outputs, events, and raw errors | partial | Check the exported inputs, outputs and events as well as the stored batch. |
| Invalid span tree fails export without retrying | partial | Assert that invalid trees schedule no provider retry. |
| Usage-only message flush does not trigger premature terminal recovery | partial | Check the persisted run stays in the collecting state before timeout. |
| Timed-out message without a persisted terminal fails closed | partial | Verify both stop-request deadlines with and without a pending required invocation. |
| Timed-out delegated call preserves the root and completed siblings on export and retry | untested | Link `test_expired_optional_child_does_not_hide_root_or_completed_sibling_on_retry` when the delegated call tests land on this branch. |
| Status query uses frozen destination metadata and reports unknown query visibility | untested | Query a completed run after changing the app config and check frozen capabilities and null query visibility. |
| Manual retry checks run eligibility and duplicate acknowledgement | partial | Verify rejection after a required invocation times out and scheduling to the frozen destination on an eligible retry. |
| Missing business terminal prevents manual retry | untested | Request retry after terminal recovery times out and check that no export is scheduled. |
| Reconciliation reschedules pending work and purges expired runs | untested | Check that reconciliation schedules due runs and deletes expired runs, invocations and batches together. |
