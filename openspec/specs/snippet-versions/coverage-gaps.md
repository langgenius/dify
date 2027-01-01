# Snippet versions coverage gaps

These scenarios have no linked tests yet. Each note identifies what the corresponding test must verify.

| Scenario                                     | Status   | Note                                                                                    |
| -------------------------------------------- | -------- | --------------------------------------------------------------------------------------- |
| Publish a revised snippet                    | untested | Compare the current and historical graphs after publishing and editing the draft again. |
| Refuse publication without a draft           | untested | Check history and the current version after a missing-draft error.                      |
| Restore an earlier graph                     | untested | Check restoration with and without a pre-existing draft.                                |
| Keep edits when a referenced file is missing | untested | Compare the saved graph and file references after the failed restore.                   |
| Remove only a historical version             | untested | Attempt all three deletions and inspect the remaining versions.                         |
