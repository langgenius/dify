# Coverage gaps: Knowledge Documents

Scenarios of this capability that no test in this repository fully verifies. A scenario that is
not listed here is referenced by at least one test (`spec: knowledge-documents/<scenario>`);
`scripts/check_openspec_coverage.py` fails when this list and the tests disagree, and
`--report` prints the full scenario-to-test table.

- `untested`: no automated test. The note says what is missing.
- `upstream`: verified only by tests in the knowledge-fs repository, which this check cannot see.
- `partial`: a test references the scenario but does not assert the part named in the note.

| Scenario | Status | Note |
|---|---|---|
| Read-only member opens the Documents page | partial | No test against a real role/permission assignment |
| Mixed selection | partial | Server-side rejection: `test_staged_upload_service.py` › `test_stage_rejects_an_unsupported_filename_with_the_real_file_service`, `test_stage_rejects_empty_and_maps_file_service_errors` (api-unit) |
| Nothing valid was selected | partial | The disabled "Start processing" button is not asserted directly |
| Which files are accepted | partial | The extension list is not asserted one extension at a time |
| Same file selected twice | untested | De-duplication of a repeated selection is untested |
| Sandbox workspace selects two files | partial | Limit is enforced in the web client only; no server-side test |
| Member cancels the form | partial | 24-hour expiry: `test_staged_upload_service.py` › `test_claim_expires_elapsed_upload_and_hides_wrong_owner_or_file` |
| Member confirms the upload | partial | No full-stack run through processing |
| Confirmation is repeated for an already accepted file | untested | No automated test |
| Member removes a file or leaves the page | partial | Discarding on leaving the page is not asserted |
| Processing notice | untested | The token notice and the file count are untested |
| Staged file is never confirmed | untested | No automated test |
| Malware detected in one of three files | partial | No test with a real scanner |
| File cannot be scanned | partial | Encrypted / too-large / unsupported wording covered only through the parameterised message table in the same file |
| Scan is still running | partial | The "Scanning for malware…" text is not asserted |
| Uploaded document | partial | Row columns are asserted together in one rendering test |
| No match | partial | The exact empty-result sentence is asserted only indirectly |
| Loading the next page fails | partial | URL restore: "restores document search and status filters from the URL"; debounce: "debounces server searches while keeping the input responsive" |
| Status filter options | partial | The complete option list is not asserted |
| More than 100 documents selected | partial | Server-side list limit is declared in the request contract; no dedicated api-unit test found |
| Another member changed a selected document | partial | Asserts the row action; the bulk conflict path (document stays selected) has no dedicated test |
| Unchanged or blank name | untested | Save-disabled rule is untested |
| Selection contains a document that cannot be downloaded | partial | 500 MB cap: `api/tests/unit_tests/services/knowledge_fs/test_download_service.py` › `test_build_zip_rejects_oversized_batch_before_storage_reads` (api-unit) |
| Member lacks download permission | untested | Web menu state for a member without the permission is not asserted |
| Disable and re-enable | partial | Skipping disabled documents during a source sync is backend behaviour with no test in this repository |
| Document is queued, processing or failed | partial | The row-menu state is not asserted separately |
| Member cancels the prompt | partial | Covers the confirm path; the cancel path is not asserted |
| Passage edit is overwritten | untested | Only the warning text is tested here; the overwrite itself is backend behaviour and needs a full-stack test |
| Rebuild fails or is interrupted | partial | Asserts the displayed status only; keeping the revision searchable is backend behaviour and needs a full-stack test |
| No tasks | partial | The empty sentence itself is not asserted |
| Panel description and task states | partial | Each state label is not asserted individually |
| States update while work is active | partial | The 5-second bound is not measured |
| Failed task with a known stage | partial | The stage sentence and the support reference are not asserted separately |
| Member cannot write | partial | Hidden recovery links for read-only members are not asserted |
