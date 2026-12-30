# Coverage gaps for Knowledge Pipeline

These scenarios have no linked test in this repository. The notes describe what to verify when linking existing checks or adding coverage.

| Scenario                                                                   | Status   | Note                                                                                        |
| -------------------------------------------------------------------------- | -------- | ------------------------------------------------------------------------------------------- |
| An empty pipeline starts private and unpublished                           | untested | Verify the initial visibility, binding, name and absence of a publication.                  |
| The public template catalog falls back to English                          | untested | Request the same missing locale in both catalogs.                                           |
| A template creates an independent editable copy                            | untested | Compare both knowledge bases, their icons and their draft identities.                       |
| An unavailable custom cover cannot be attached                             | untested | Verify that an explicitly selected foreign cover prevents creation.                         |
| A dataset operator can confirm a template without direct import rights     | untested | Compare template confirmation, dependency checks and direct import for the same operator.   |
| EE - Creation requires the workspace knowledge base grant                  | untested | Check both entry points under the same workspace policy.                                    |
| A direct import creates a draft from the Knowledge Index configuration     | untested | Compare graph, variables and knowledge base settings to a direct import.                    |
| A linked economy pipeline uses its keyword settings                        | untested | Verify raw document resolution and economy settings.                                        |
| Empty and oversized sources are refused                                    | untested | Check the byte boundary with valid multibyte text at and above the limit.                   |
| A link must produce readable DSL                                           | untested | Compare the draft before and after each link failure.                                       |
| Malformed pipeline documents cannot overwrite an existing draft            | untested | Exercise document, workflow and index validation against an existing target.                |
| Workspace references survive only in their original workspace              | untested | Compare retrieval node references after the two imports.                                    |
| An unpublished overwrite preserves existing index choices on direct import | untested | Compare draft settings and knowledge base settings after a direct overwrite.                |
| A published overwrite changes only the draft workflow                      | untested | Exercise both import paths and read the active graph and documents separately.              |
| A published chunk structure cannot be replaced by import                   | untested | Ensure confirmation cannot bypass the published structure check.                            |
| EE - Overwrite requires both edit and DSL permissions                      | untested | Remove each permission separately both before import and before confirmation.               |
| Version compatibility determines the import outcome                        | untested | Compare reported versions and warning status for each case.                                 |
| An invalid version is rejected                                             | untested | Check the difference between a malformed version and a newer valid version.                 |
| A pending link holds the original document                                 | untested | Change the remote name and graph between import and confirmation.                           |
| Pending status defers full workflow and dependency validation              | untested | Verify pending status followed by failure for each invalid section.                         |
| Only the initiator can use an unexpired confirmation                       | untested | Compare foreign, unknown and expired identifiers and check the original owner's access.     |
| A pending overwrite cannot follow a changed binding                        | untested | Vary target existence, access and binding between the two requests.                         |
| Confirming an unpublished overwrite applies imported index settings        | untested | Verify the confirmed overwrite of an unpublished target separately from direct import.      |
| A definite write failure permits a retry                                   | untested | Check resource counts after failure, retry and replay.                                      |
| An overlapping or uncertain confirmation cannot create a duplicate         | untested | Repeat confirmation during processing and after losing the original save acknowledgement.   |
| A failed private access setup can be recovered                             | untested | Check visibility and resource counts after cleanup and a second confirmation.               |
| A dependency check reports only missing plugins                            | untested | Check both import paths before and after installation.                                      |
| Empty or failed overwrites preserve the previous declaration               | untested | Check before and after the ten-minute window without a new declaration.                     |
| The default export redacts private values                                  | untested | Inspect the exported YAML for draft changes and absent credential values.                   |
| Including secrets leaves knowledge base references workspace-bound         | untested | Check a sensitive export and a cross-workspace import together.                             |
| A plugin without a distributable declaration blocks export                 | untested | Exercise export with a plugin available only for local debugging.                           |
| Knowledge base visibility controls the editor                              | untested | Check read and run operations under the same private knowledge base.                        |
| Missing draft and missing publication are distinct                         | untested | Check both errors and confirm neither attempt creates documents.                            |
| A stale save cannot undo variable changes                                  | untested | Use unchanged graph content and different variable values to trigger the conflict.          |
| An omitted variable list differs from an empty list                        | untested | Compare both variable groups across the two saves.                                          |
| A draft test streams a preview without importing documents                 | untested | Compare successful and failed previews with the prior document list.                        |
| Node testing and variable inspection update the last run                   | untested | Compare execution identities before and after the inspection.                               |
| Loop and iteration tests follow the draft                                  | untested | Change the inner operation after publication for both container types.                      |
| Publication applies the draft and index settings together                  | untested | Compare the draft, active version, index settings and filter after publication.             |
| Invalid model settings prevent publication                                 | untested | Check both model errors against an existing publication.                                    |
| A published high-quality index cannot be downgraded                        | untested | Attempt each incompatible change independently.                                             |
| Concurrent edits abort publication                                         | untested | Interleave publication with a draft edit and a knowledge base settings edit.                |
| Restoring an older version changes the draft only                          | untested | Compare both graphs and document and run identities before and after restore.               |
| Restoring can recreate a missing draft                                     | untested | Read the restored draft and active version separately.                                      |
| Only a publication from this pipeline can be restored                      | untested | Verify the draft after each invalid restore source.                                         |
| Version labels and deletion stay local to history                          | untested | Check the filtered list and the protection of the active version.                           |
| Input fields are split by selected source                                  | untested | Include a reference inside mixed text and verify no field appears in both steps.            |
| A published source uses its own parameters                                 | untested | Use different draft and published values with multiple references in a single string.       |
| An authorized online document can be previewed                             | untested | Check the content and document count before starting processing.                            |
| An unavailable credential prevents content access                          | untested | Revoke a grant after selection and check preview and full import.                           |
| A drive folder expands to its files                                        | untested | Check nested and paginated file identities with a cyclic folder reference.                  |
| A broken continuation stops drive selection                                | untested | Simulate both a missing and a repeated continuation.                                        |
| Published preview ignores replacement intent                               | untested | Include an original document in a preview and check its indexing state.                     |
| A published batch creates a document per item                              | untested | Check initial document identities and indexed results after processing.                     |
| Invalid input cannot create a partial batch                                | untested | Compare document counts for each validation failure and a batch at the allowed limit.       |
| A rejected file fails independently                                        | untested | Check indexing outcomes individually in a mixed batch.                                      |
| Replacement needs one eligible source                                      | untested | Exercise all three refusals before a successful replacement.                                |
| A valid replacement reuses the existing document                           | untested | Track the original document from waiting through completion and compare its chunks.         |
| A failed document retries with its recorded inputs                         | untested | Republish between failure and retry and verify that siblings are unaffected.                |
| A failed document cannot retry through another pipeline                    | untested | Check absent and mismatched execution details.                                              |
| Run details stay within the selected pipeline                              | untested | Use an accessible second pipeline to check run isolation.                                   |
| An owner can stop an active draft test                                     | untested | Verify the terminal run state separately from acknowledgement and check existing documents. |
| Stopping an import does not delete its document                            | untested | Read the document after acknowledgement independently of the final run status.              |
| A different account cannot stop the task                                   | untested | Vary owner and pipeline independently with a valid task identifier.                         |
| A template uses the active workflow                                        | untested | Compare the shared template with both versions and inspect sensitive inputs.                |
| An older template can be downloaded without exposing credentials           | untested | Compare the displayed graph with the downloaded DSL.                                        |
| Publication requires an eligible stable snapshot                           | untested | Check feature availability, absent publication and concurrent republication.                |
| Workspace templates have local names and ownership                         | untested | Compare duplicate-name handling with foreign-template lookup.                               |
| EE - Template release requires a valid license and release permission      | untested | Test license validity and release authorization independently.                              |
