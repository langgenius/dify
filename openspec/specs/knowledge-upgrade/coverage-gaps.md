# Coverage gaps: Knowledge Upgrade

Scenarios of this capability that no test in this repository fully verifies. A scenario that is
not listed here is referenced by at least one test (`spec: knowledge-upgrade/<scenario>`);
`scripts/check_openspec_coverage.py` fails when this list and the tests disagree, and
`--report` prints the full scenario-to-test table.

- `untested`: no automated test. The note says what is missing.
- `upstream`: verified only by tests in the knowledge-fs repository, which this check cannot see.
- `partial`: a test references the scenario but does not assert the part named in the note.

| Scenario | Status | Note |
|---|---|---|
| Agent Knowledge Base is not enabled | untested | Menu hiding for a disabled deployment is not asserted in the UI |
| External knowledge base | untested | Menu hiding for an external card is not asserted in the UI |
| Member who cannot edit the knowledge base | untested | Positive case only; a view-only member is not asserted |
| An upgrade is already running | untested | UI: `ops-menu` › "does not offer another upgrade when the dataset summary reports completion" covers a "may not upgrade" summary |
| After a failed upgrade | untested | No automated test |
| After a completed upgrade | untested | No automated test |
| Member cancels | untested | Content: `upgrade/knowledge-upgrade-dialog.browser.spec.tsx` › "offers upgrade details and documentation before requiring an explicit confirmation" |
| Closing while the start request is pending | untested | Non-dismissible dialog during a pending start is not asserted |
| The Classic embedding model was removed | partial | Recommendation order: `svc` › `test_upgrade_model_recommendations_preserve_legacy_priority_and_show_unavailable_defaults` |
| A model becomes unavailable between opening and starting | partial | Server: `app-svc` › `test_start_rejects_unavailable_models_before_snapshot_or_enqueue` |
| A rejected selection is changed | partial | Clearing the error after a new selection is not asserted on its own |
| The start request is retried after a network error | partial | Server replay returning the same upgrade is asserted only indirectly (`svc` › `test_create_reuses_an_active_dataset_job`) |
| Key reused for a different request | untested | Reuse for another knowledge base is not a dedicated case |
| Missing idempotency key | untested | No controller test found for the missing or short `Idempotency-Key` header |
| A viewer starts an upgrade through the API | untested | Covers no access; a read-only member blocked by role admission has no dedicated test found |
| Second start with the same models | untested | No automated test |
| Two members start with different models | untested | Covers key reuse; a different key with different models during an active upgrade is not a dedicated case |
| Preconditions of a start | untested | Covers the disabled deployment; external, inactive-maintainer and unconvertible-retrieval refusals have no dedicated test found |
| Unsupported document source | untested | Covers source identity validation; the unsupported-type conflict at start has no dedicated test found |
| Maintainer has left the workspace | untested | "Dataset maintainer is not an active account" conflict is untested |
| State that is frozen at the start | untested | No automated test |
| The Classic Knowledge Base is edited during the upgrade | untested | No automated test |
| Apps after a successful upgrade | untested | That the app still answers from the Classic Knowledge Base is not exercised |
| Classic document deleted during the upgrade | untested | Covers renewal on retry; the 7-day period is not asserted |
| Notion pages and crawled web pages | untested | The 200-pages-per-source bound is not asserted as such |
| Disabled document | untested | Restoring order: `test_reconciler_restores_availability_before_metadata_and_preserves_later_user_edits` |
| Original file is gone | untested | No automated test |
| A hand-over is still outstanding | untested | No automated test |
| Custom and built-in metadata | untested | No automated test |
| Long name and description | untested | Truncation to 40 and 2,000 characters is untested |
| Upgrade started by another member | untested | Ownership by the maintainer rather than the starter is not asserted |
| Retrieval defaults | untested | Converted retrieval defaults (Fast, Top K fallback 4, 1–100 clamp) are not asserted |
| Classic Knowledge Base shared with selected members | untested | No automated test |
| Channels follow Classic usage | untested | No automated test |
| Classic Knowledge Base with API access disabled and no linked apps | untested | The all-off combination is not a separate case |
| Tags and app links | untested | No automated test |
| Before access has been carried over | untested | Owner-only visibility before the access step is not asserted |
| Card of a running upgrade | partial | The 2-second interval value and the non-openable state are not asserted |
| Upgrade fails while the list is open | partial | Failure toast text is not asserted |
| Upgrade completes while the list is open | partial | 5-second highlight is not asserted |
| Notification and highlight | untested | Success message text, 5-second highlight and list refresh are not asserted |
| Reload during an upgrade | partial | Duplicate hiding: "hides a knowledge space behind its active upgrade card"; bound: "batches legacy dataset lookups and bounds failed-job recovery" |
| Another member without access to the Classic Knowledge Base | untested | No automated test |
| Upgrades cannot be loaded beside existing knowledge bases | partial | Inline retry beside loaded cards is not a dedicated case |
| Failure without a reported reason | untested | The default failure message is not asserted |
| Retry is not permitted | partial | Server: `svc` › `test_retry_rejects_when_another_dataset_job_is_active` |
| Retry after a failed document | untested | UI retry click is covered only through card state, not a full retry cycle |
| Retrying a succeeded upgrade through the API | untested | "Successful upgrades cannot be retried" conflict is untested |
| Retrying while another upgrade is active | untested | No automated test |
| Retrying while Agent Knowledge Base is disabled | untested | No automated test |
| Worker is lost mid-upgrade | untested | Recovery sweep: `svc` › `test_recovery_sweep_only_releases_stale_nonterminal_jobs` |
| Stalled upgrade is found | untested | The 60-second schedule is not asserted |
| Time limit of a step | untested | No automated test |
| Provisioning never becomes ready | untested | No automated test |
| Restoring is interrupted | untested | No automated test |
| Member edits a document before states are applied | untested | No automated test |
| Upgrade requested through the wrong knowledge base | untested | Covers retry; reading status through the wrong knowledge base is not a dedicated case |
| Member without access lists upgrades | untested | Feature-disabled start/retry: `test_start_is_unavailable_when_knowledge_fs_is_disabled`, `test_retry_is_unavailable_when_knowledge_fs_is_disabled` |
