# Coverage gaps: Knowledge Sources

Scenarios of this capability that no test in this repository fully verifies. A scenario that is
not listed here is referenced by at least one test (`spec: knowledge-sources/<scenario>`);
`scripts/check_openspec_coverage.py` fails when this list and the tests disagree, and
`--report` prints the full scenario-to-test table.

- `untested`: no automated test. The note says what is missing.
- `upstream`: verified only by tests in the knowledge-fs repository, which this check cannot see.
- `partial`: a test references the scenario but does not assert the part named in the note.

| Scenario | Status | Note |
|---|---|---|
| Abandoned preview | partial | Status, sort and columns: "renders real source statuses and filters by status and search text"; "places the newest source first until the user selects a name sort"; `sources/provider-details.browser.spec.tsx` › "shows provider and source type as separate row details" |
| What the page and each row show | partial | The page description sentence is not asserted |
| Read-only member views sources | partial | No test with a real role assignment |
| Provider catalog unavailable | partial | Identity matching: "does not select a lookalike provider by fuzzy display name" |
| Recognised providers | partial | Not every recognised provider has a dedicated test |
| Connection refresh fails | partial | Secret clearing: "clears sensitive input but retains non-sensitive input after a connection error" |
| Connection needs attention | partial | The expired state has no dedicated test |
| Site refuses the crawler | partial | The specific 403 wording is not asserted |
| Member cancels the setup | partial | Invalidating on change: "invalidates a successful preview when its root URL changes" |
| Valid root URL | partial | The scheme rule and the 2,048-character limit are not asserted separately |
| Crawl is running | partial | The pages-found progress text is not asserted separately |
| Nothing selected | partial | The website-specific message is not asserted |
| Folder larger than the limit | partial | Website limit: `create/crawl-selection-form.browser.spec.tsx` › "never submits more page IDs than the async import contract accepts" |
| Preview changes after selection | partial | Off-domain rule: "selects only valid same-domain pages"; GitHub tree: `create/connected-source-workflow.spec.tsx` › "selects only loaded GitHub pages through repository and folder checkboxes" |
| Website pages that cannot be selected | partial | The "Skipped" labels are not asserted separately |
| Custom interval above the maximum | partial | Default policy: `setup/source-draft.spec.ts` › "defaults every source type to a daily sync policy" |
| Manual only | partial | That a manual-only source is never synced by schedule is backend behaviour, untested here |
| Custom interval range | partial | The 1-hour lower bound is not asserted |
| First source of a new knowledge base does not appear in time | partial | Happy path: `create/connected-source-workflow.spec.tsx` › "starts the selected Notion import and completes setup without waiting for indexing"; `api/tests/unit_tests/services/knowledge_fs/test_source_import_commit_service.py` › `test_commit_crawl_preview_selection_makes_source_visible_and_dispatches_reconciler` (api-unit) |
| Source is accepted | partial | Imported items appearing as documents with the source's name needs a full-stack test |
| Sync already running | partial | Absence of "Sync now" while syncing is not asserted directly |
| Sync request is rejected | partial | Connection-failure wording is not asserted |
| Changed item fails to process | untested | Backend behaviour; needs a full-stack test |
| Disabled document | untested | Backend behaviour; the web only asserts `web/features/new-rag/documents/__tests__/page.spec.tsx` › "does not derive document availability from disabled or unresolved sources" |
| Unchanged item | untested | Backend behaviour; needs a full-stack test with a controllable source |
| Changed item | untested | Backend behaviour; needs a full-stack test with a controllable source |
| New item in the selection | untested | Backend behaviour; needs a full-stack test with a controllable source |
| Item gone from the provider or the selection | untested | Backend behaviour; needs a full-stack test with a controllable source |
| Page changed at the source | untested | Backend behaviour; needs a full-stack test with a controllable source |
| Page unchanged at the source | untested | Backend behaviour; needs a full-stack test |
| Selection reduced | partial | Asserts the submitted selection only; removal of deselected documents is backend behaviour, untested here |
| Source changed elsewhere | partial | A real concurrent-edit refusal is not exercised; snapshot stability: `sources/edit-metadata.browser.spec.tsx` › "keeps the opening edit snapshot when the source refreshes in the background" |
| Disable and enable | partial | Whether a disabled source is skipped by scheduled sync is not verified |
| Source is still initializing | partial | Hidden Edit/Disable entries are not asserted directly; running sync: `sources/sync-lifecycle.browser.spec.tsx` › "keeps a disabled source disabled while its sync is active" |
| Source with documents is removed | partial | That documents survive the removal needs a full-stack test |
| Removal fails | untested | Untested |
| Partial import | partial | Successful items of a partial import becoming documents is backend behaviour |
| Failure kinds are told apart | partial | Not every listed kind is asserted individually |
