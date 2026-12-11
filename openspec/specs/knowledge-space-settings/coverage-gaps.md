# Coverage gaps: Knowledge Space Settings

Scenarios of this capability that no test in this repository fully verifies. A scenario that is
not listed here is referenced by at least one test (`spec: knowledge-space-settings/<scenario>`);
`scripts/check_openspec_coverage.py` fails when this list and the tests disagree, and
`--report` prints the full scenario-to-test table.

- `untested`: no automated test. The note says what is missing.
- `upstream`: verified only by tests in the knowledge-fs repository, which this check cannot see.
- `partial`: a test references the scenario but does not assert the part named in the note.

| Scenario | Status | Note |
|---|---|---|
| Permission required by each section | untested | No single test pins the whole matrix; the viewer, access-only and delete-only rows cover individual combinations |
| Editor tries to change access through the API | untested | `kfs/test_control_plane_service.py` exercises authorized callers only; a forbidden editor is not asserted |
| Name at the length limit | partial | Counter threshold (within 10% of the limit) is not asserted |
| A member is added beside an existing editor | untested | Role preservation when members are replaced has no dedicated test found |
| A non-member account is submitted | untested | Workspace-membership validation of `replace_members` has no dedicated test found (`kfs/test_workspace_members.py` covers the membership port only) |
| Too many members in one request | untested | The 1,000-member bound is a payload limit with no dedicated test found |
| A member is removed | partial | The removed member's list and "not found" experience is not asserted end to end |
| A member's role is lowered | partial | The refused write of the open session is not exercised end to end |
| Visibility is narrowed to the owner and widened again | partial | Widening again and regaining access is not asserted |
| What each channel admits | untested | Channel scope is enforced by the backend service; no test in this repository exercises all three channels |
| API access is turned off | partial | Revocation: `kfs/test_control_plane_service.py` › `test_visibility_and_external_access_narrowing_revoke_only_newly_affected_grants`; refusal of a real Service API call is not covered here |
| Personal agents are turned off | partial | Server: `kfs/test_control_plane_service.py` › `test_personal_agents_default_to_allowed_and_toggle_without_touching_channel_grants` |
| Retrieval depth choices | untested | The three depth options are not asserted as a set |
| Top K outside the range | partial | UI limit (10) and API limit (100) differ; no test pins the API bound |
| Score threshold | partial | Disabled input while switched off is not asserted |
| Embedding model changed with documents present | partial | Cancelling the confirmation is not asserted separately |
| Confirmed change is only staged | partial | Persisting warning beside the field is not asserted |
| Embedding model changed in an empty knowledge base | untested | No test asserts that the confirmation is skipped when the document count is 0 |
| Re-index fails | partial | That retrieval keeps using the previous index is a backend-service guarantee, untested in this repository |
| Save is pending during the rebuild | partial | Lock: "locks every section until the whole save finishes" |
| Order of a save | partial | Order of basic information, members and access channels is not asserted |
| Nothing has changed | partial | Disabled state of both buttons after restoring is implied, not asserted on its own |
| Another member saved first | partial | Two real sessions are not exercised |
| Capabilities reported | untested | The readiness payload is produced by the backend service; its capability list is not asserted here |
| Complete configuration before the first document | partial | Banner on model-dependent pages for this state is not asserted |
| A replacement model fails validation | partial | That queries keep working is asserted only through the reported capabilities |
| Actions that are guarded | untested | The guard hook has no direct test; callers are covered in sibling capabilities (documents, sources, retrieval) |
| Upload with missing models | untested | The guard hook has no direct test; callers are covered in sibling capabilities (documents, sources, retrieval) |
| Explicit re-index before the index is available | untested | The re-index exception of the guard is untested |
| Readiness check fails | untested | Error path of the guard (toast, action not started) is untested |
| An edit is still pending | untested | Staying on Settings while a draft is pending is not asserted |
| Deleting during a save | untested | Disabled Delete during a pending save is not asserted |
