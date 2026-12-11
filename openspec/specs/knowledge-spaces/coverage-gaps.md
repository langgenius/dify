# Coverage gaps: Knowledge Spaces

Scenarios of this capability that no test in this repository fully verifies. A scenario that is
not listed here is referenced by at least one test (`spec: knowledge-spaces/<scenario>`);
`scripts/check_openspec_coverage.py` fails when this list and the tests disagree, and
`--report` prints the full scenario-to-test table.

- `untested`: no automated test. The note says what is missing.
- `upstream`: verified only by tests in the knowledge-fs repository, which this check cannot see.
- `partial`: a test references the scenario but does not assert the part named in the note.

| Scenario | Status | Note |
|---|---|---|
| Open the Agent view from a shared link | untested | No test renders the Knowledge page with `view=agent` and asserts which list is shown |
| Agent Knowledge Base is not available for the workspace | untested | 404/503 unavailable state of the list is untested |
| Guide stays dismissed | partial | Covers focus and reopening; persistence across reload is not asserted |
| A private knowledge base is hidden from other members | partial | Asserted on the service, not through the list UI |
| More knowledge bases than one page | partial | Page size of 30 and newest-first order are not asserted as such |
| Card contents | partial | "No description" fallback is not asserted |
| A viewer sees no destructive actions | partial | Covers the editor case; a card with no edit/delete permission is not asserted to hide the menu |
| Filters are restored from the address | partial | Writing: "syncs tag and search filters to the URL and collection request" |
| Filters without a match are not the first-run empty state | untested | Tag/creator filter with zero results is not asserted |
| Filter values above the limits | partial | Client cap on creators only; API rejection of over-limit creators, tags or search text has no dedicated test found |
| Search across too many knowledge bases | partial | UI message for this rejection is untested |
| Member allowed to create in an empty workspace | partial | "Recommended" mark is not asserted |
| Member not allowed to connect external knowledge | untested | Hidden **Connect a source** for a creator without the external-knowledge permission is untested |
| Read-only member in an empty workspace | untested | `list/new-knowledge-list.empty.browser.spec.tsx` only covers members who may create |
| Name of 41 characters | partial | API limit: `kfs/test_product_application_service.py` › `test_space_payloads_share_the_40_character_name_limit` |
| Selected members become viewers with the creation | untested | UI: `create/page.spec.tsx` › "requires another member and creates partial access in the same request, retaining it on retry" |
| Members that cannot be accepted | partial | The 1,000-member bound is a payload limit with no dedicated test found |
| Sharing is refused by the API | untested | HTTP status mapping (403) not asserted at controller level |
| A selected model is unavailable | partial | Covers missing selections; the per-reason wording for an unavailable model is not asserted |
| Retrieval settings of a new knowledge base | untested | No test pins Fast depth, rerank on, threshold off and Top K 10 for a new knowledge base |
| Landing page per start mode | partial | Sources landing: "creates a private empty knowledge space, invalidates the list, and navigates"; source-mode landing is not a dedicated case |
| The response to a successful creation is lost | partial | Server side: `create/workflow.spec.ts` › "uses the persisted setup state returned by an idempotent replay" |
| Fields are locked after submission | partial | Locked state of each individual field is not asserted |
| A member without the create permission calls the API | untested | Workspace-role admission on the controller (normal member → 403) has no dedicated test found |
| Access channels of a new knowledge base | partial | Covers the personal-agents default; API and Workflow access on by default: `kfs/test_control_space_commands.py` › `test_create_provision_intent_persists_default_access_revision_and_outbox_atomically` |
| Actions granted by each role | partial | Covers permission-key translation; the owner/editor/viewer action matrix is not pinned by one test |
| Role-based access control removes the edit permission | partial | Intersection of an editor role with read-only RBAC keys is not asserted end to end; fail-closed case: `test_rbac_transport_failure_filters_every_control_space` |
| Sections of the workspace | partial | Browser title format is not asserted |
| Access was removed while the page was open | untested | 403/404 "not found" page over cached data is not asserted |
| First source is being indexed | partial | Without a source name: "keeps the generic first-indexing title when the task has no source" |
| Figures and chart | partial | Covers ratio figures; presence of every figure and of the three chart outcomes is not asserted together |
| Time range | partial | Restore: "restores the selected overview range from the URL" |
| Filtering the history | partial | Page size of 20 is not asserted |
| A task is running | partial | The 2-second interval value is not asserted |
| Confirmation states the consequences | untested | Wording of the consequences in the confirmation dialog is not asserted |
| The typed name differs in case | partial | Case-difference input is not an explicit test datum |
| A member without delete permission calls the API | untested | Asserts authorization precedes the command; an editor's 403 is not a dedicated case |
| Deletion is confirmed from Settings | partial | List entry: `list/new-knowledge-list.actions.browser.spec.tsx` › "deletes after the exact name is confirmed and refreshes the collection" |
| Listing after deletion was confirmed | partial | Revocation of API keys scoped only to the deleted knowledge base: `kfs/test_control_space_commands.py` › `test_deletion_invalidates_token_cache_after_commit` |
| API key scoped only to the deleted knowledge base | partial | A refused Service API call with the key is not exercised |
| Dismissing while the deletion is pending | partial | List entry: `list/delete-knowledge-space.browser.spec.tsx` › "retains focus while pending and leaves a failed deletion retryable" |
| Deletion fails | partial | List entry: `list/delete-knowledge-space.browser.spec.tsx` › "retains focus while pending and leaves a failed deletion retryable" |
