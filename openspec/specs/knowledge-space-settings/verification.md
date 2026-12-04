# Verification: Knowledge Space Settings

Paths are relative to the repository root. `settings/…`, `components/…` and `routes.spec.ts` abbreviate files under `web/features/new-rag/` (`settings/__tests__/…`, `components/__tests__/…`, `__tests__/routes.spec.ts`); `kfs/…` abbreviates `api/tests/unit_tests/services/knowledge_fs/…`. Levels: `unit` (Vitest, jsdom), `browser` (Vitest browser mode, mocked API), `api-unit` (pytest), `e2e` (full stack). No full-stack E2E scenario exists for this capability today.

| Requirement | Scenario | Automated today | Level | Gap |
|---|---|---|---|---|
| Gate settings by permission | Permission required by each section | none | — | No single test pins the whole matrix; the viewer, access-only and delete-only rows cover individual combinations |
| Gate settings by permission | Viewer opens Settings | `settings/form.spec.tsx` › "fully locks the page for a view-only user" | unit | — |
| Gate settings by permission | Member who may only configure access | `settings/form.spec.tsx` › "lets an access-config-only user update members and external access" | unit | — |
| Gate settings by permission | Editor tries to change access through the API | none | — | `kfs/test_control_plane_service.py` exercises authorized callers only; a forbidden editor is not asserted |
| Gate settings by permission | Settings cannot be loaded | `settings/page.spec.tsx` › "shows the query error state and retries the failed server graph" | unit | — |
| Edit basic information | Empty name | `settings/form.spec.tsx` › "keeps save disabled and shows an inline error when the name is empty" | unit | — |
| Edit basic information | Name at the length limit | `settings/form.spec.tsx` › "uses the 40-character knowledge name limit from the design contract" | unit | Counter threshold (within 10% of the limit) is not asserted |
| Edit basic information | Description of 2,001 characters | `settings/form.spec.tsx` › "accepts 2000 description characters and blocks 2001 with a field error" | unit | — |
| Edit basic information | Only the description changes | `settings/form.spec.tsx` › "does not submit an unchanged emoji icon when saving a description" | unit | — |
| Control visibility and members | Selected members with nobody selected | `settings/form.spec.tsx` › "requires a non-owner member for partial access and disables save" | unit | — |
| Control visibility and members | A member is added beside an existing editor | none | — | Role preservation when members are replaced has no dedicated test found |
| Accept only workspace members | A non-member account is submitted | none | — | Workspace-membership validation of `replace_members` has no dedicated test found (`kfs/test_workspace_members.py` covers the membership port only) |
| Accept only workspace members | Too many members in one request | none | — | The 1,000-member bound is a payload limit with no dedicated test found |
| Revoke access when it is narrowed | A member is removed | `kfs/test_control_plane_service.py` › `test_member_revoke_atomically_enqueues_exact_grants_once` | api-unit | The removed member's list and "not found" experience is not asserted end to end |
| Revoke access when it is narrowed | A member's role is lowered | `kfs/test_control_plane_service.py` › `test_member_role_downgrade_atomically_revokes_existing_write_grants_once` | api-unit | The refused write of the open session is not exercised end to end |
| Revoke access when it is narrowed | Visibility is narrowed to the owner and widened again | `kfs/test_product_service.py` › `test_only_me_rejects_retained_member_grants` | api-unit | Widening again and regaining access is not asserted |
| Control external access channels | What each channel admits | none | — | Channel scope is enforced by the backend service; no test in this repository exercises all three channels |
| Control external access channels | API access is turned off | `settings/form.spec.tsx` › "disables API access directly and preserves unrelated channels" | unit | Revocation: `kfs/test_control_plane_service.py` › `test_visibility_and_external_access_narrowing_revoke_only_newly_affected_grants`; refusal of a real Service API call is not covered here |
| Control external access channels | Partially enabled API access | `settings/form.spec.tsx` › "shows a partially enabled API channel as on and disables both channels directly" | unit | — |
| Control external access channels | Personal agents are turned off | `settings/form.spec.tsx` › "blocks personal agents for this knowledge base without touching the other channels" | unit | Server: `kfs/test_control_plane_service.py` › `test_personal_agents_default_to_allowed_and_toggle_without_touching_channel_grants` |
| Control external access channels | Saving a channel change fails | `settings/form.spec.tsx` › "keeps the API access edit and shows an error toast after failure" | unit | — |
| Configure the models | Rerank model is missing | `settings/form.spec.tsx` › "requires a rerank model for a legacy knowledge base and saves it as enabled" | unit | — |
| Configure retrieval defaults | Retrieval depth choices | none | — | The three depth options are not asserted as a set |
| Configure retrieval defaults | Top K outside the range | `settings/form.spec.tsx` › "clamps retrieval values and shows their supported ranges" | unit | UI limit (10) and API limit (100) differ; no test pins the API bound |
| Configure retrieval defaults | Score threshold | `settings/form.spec.tsx` › "clamps the score threshold to the standard field range" | unit | Disabled input while switched off is not asserted |
| Configure retrieval defaults | Retrieval settings are rejected | `settings/form.spec.tsx` › "shows an error toast for a failed retrieval settings update without submitting basic info" | unit | — |
| Confirm embedding model changes that re-index documents | Embedding model changed with documents present | `settings/form.spec.tsx` › "keeps a confirmed embedding model as a draft until the unified Save" | unit | Cancelling the confirmation is not asserted separately |
| Confirm embedding model changes that re-index documents | Confirmed change is only staged | `settings/form.spec.tsx` › "keeps a confirmed embedding model as a draft until the unified Save" | unit | Persisting warning beside the field is not asserted |
| Confirm embedding model changes that re-index documents | Embedding model changed in an empty knowledge base | none | — | No test asserts that the confirmation is skipped when the document count is 0 |
| Re-index in the background and report the save on activation | Re-index fails | `settings/form.spec.tsx` › "shows an error toast when a durable profile migration fails" | unit | That retrieval keeps using the previous index is a backend-service guarantee, untested in this repository |
| Re-index in the background and report the save on activation | Save is pending during the rebuild | `settings/form.spec.tsx` › "waits for an active profile migration before reporting the settings as saved" | unit | Lock: "locks every section until the whole save finishes" |
| Apply other model and retrieval changes without re-indexing | Reasoning model is changed | `settings/form.spec.tsx` › "changes the reasoning model without confirmation and saves its normalized provider only on Save" | unit | — |
| Save all edits together | Several sections edited | `settings/form.spec.tsx` › "keeps every setting in draft and saves each changed resource once from the bottom action" | unit | — |
| Save all edits together | Order of a save | `settings/form.spec.tsx` › "saves embedding first, waits for activation and uses the fresh revision for the remaining retrieval draft" | unit | Order of basic information, members and access channels is not asserted |
| Save all edits together | Controls while saving | `settings/form.spec.tsx` › "locks every section until the whole save finishes" | unit | — |
| Save all edits together | A later step fails | `settings/form.spec.tsx` › "retries only the unsaved resource after a partial save and keeps the desired draft" | unit | — |
| Save all edits together | Nothing has changed | `settings/form.spec.tsx` › "accepts a background refresh without conflict after every edit is restored to its saved value" | unit | Disabled state of both buttons after restoring is implied, not asserted on its own |
| Cancel or abandon unsaved edits | Cancel discards every draft | `settings/form.spec.tsx` › "cancels basic, member, access, model and retrieval drafts together without writing" | unit | — |
| Cancel or abandon unsaved edits | Cancel cannot reach the server | `settings/form.spec.tsx` › "retains drafts when Cancel cannot refresh the saved data and discards them after a successful retry" | unit | — |
| Cancel or abandon unsaved edits | Leaving the page with drafts | `settings/form.spec.tsx` › "does not protect unsaved changes from browser unload" | unit | — |
| Protect against concurrent settings changes | Another member saved first | `settings/form.spec.tsx` › "requires an explicit reload on revision conflict before saving against the latest settings" | unit | Two real sessions are not exercised |
| Protect against concurrent settings changes | Reloading after a conflict | `settings/form.spec.tsx` › "blocks a stale draft after the server baseline changes and restores the latest value" | unit | — |
| Protect against concurrent settings changes | Background refresh without a real change | `settings/form.spec.tsx` › "accepts a background refresh without conflict after every edit is restored to its saved value" | unit | — |
| Report model readiness | Capabilities reported | none | — | The readiness payload is produced by the backend service; its capability list is not asserted here |
| Report model readiness | Complete configuration before the first document | `settings/form.spec.tsx` › "keeps API access available without showing an idle pending-validation status" | unit | Banner on model-dependent pages for this state is not asserted |
| Report model readiness | A replacement model fails validation | `settings/form.spec.tsx` › "keeps active-profile controls enabled when a replacement candidate fails validation" | unit | That queries keep working is asserted only through the reported capabilities |
| Show model readiness to members | Models were never configured | `components/knowledge-model-readiness-banner.browser.spec.tsx` › "shows configuration guidance when no model profile can serve the capability" | browser | — |
| Show model readiness to members | Model validation failed | `settings/form.spec.tsx` › "shows a recovery alert when initial model validation fails" | unit | — |
| Show model readiness to members | Readiness cannot be loaded | `components/knowledge-model-readiness-banner.browser.spec.tsx` › "removes a transient error after the user retries successfully" | browser | — |
| Guard model-dependent actions | Actions that are guarded | none | — | The guard hook has no direct test; callers are covered in sibling capabilities (documents, sources, retrieval) |
| Guard model-dependent actions | Upload with missing models | none | — | The guard hook has no direct test; callers are covered in sibling capabilities (documents, sources, retrieval) |
| Guard model-dependent actions | Explicit re-index before the index is available | none | — | The re-index exception of the guard is untested |
| Guard model-dependent actions | Readiness check fails | none | — | Error path of the guard (toast, action not started) is untested |
| Return the member after model configuration | Returning after configuration | `settings/page.spec.tsx` › "returns to a validated source page when its blocked capability becomes available" | unit | — |
| Return the member after model configuration | An edit is still pending | none | — | Staying on Settings while a draft is pending is not asserted |
| Return the member after model configuration | Tampered return address | `routes.spec.ts` › "adds only a validated same-knowledge return path and capability" | unit | — |
| Offer deletion from the Danger zone | Member who may only delete | `settings/form.spec.tsx` › "shows the destructive action to a delete-only user" | unit | — |
| Offer deletion from the Danger zone | Deleting during a save | none | — | Disabled Delete during a pending save is not asserted |

## E2E candidates

1. **Unified save across sections.** Given I own a knowledge base; when I change its name, turn Workflow access off, set Top K to 5 and choose Save changes; then one success message appears, and after a reload Settings, the card in the Agent list and the workspace header all show the new values.
2. **Embedding change re-indexes after confirmation.** Given a knowledge base with one indexed document; when I select another embedding model; then a confirmation warns that all documents are re-indexed; and when I confirm and save; then the form stays locked until the save completes, and afterwards a retrieval test for a phrase from the document still returns it.
3. **Concurrent edit is not overwritten.** Given two editors have Settings of the same knowledge base open; when the first saves Top K 3 and the second then saves Top K 8; then the second sees "These settings changed elsewhere…" and, after Reload latest settings, sees Top K 3.
4. **Removing a member revokes access.** Given a knowledge base shared with member B; when the owner removes B and saves; then B no longer finds it in the Agent list and gets "Agent Knowledge Base not found" on its address.
5. **Model guard round trip.** Given a knowledge base whose rerank model is no longer configured; when I start an upload on the Documents page; then a dialog names the rerank model and offers Configure; and when I choose a rerank model in Settings and save; then I am returned to the Documents page.
6. **View-only member.** Given a knowledge base visible to all team members and a member without an explicit role; when that member opens Settings; then all controls are disabled, the view-only notice is shown and there is no Save changes button or Danger zone.
7. **API access switch blocks the Service API.** Given a knowledge base with API access on and a valid knowledge API key; when the owner turns API access off and saves; then a Service API request for that knowledge base with the key is refused, and it succeeds again after API access is turned back on.
8. **Partial save can be completed.** Given saving members fails once while saving the name succeeds; when I choose Save changes twice; then the name is saved by the first attempt, the member change by the second, and the name is not written a second time.
