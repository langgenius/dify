# Workspace Skill editing and versions coverage gaps

These scenarios have no linked tests yet. Each note identifies what the corresponding test must verify.

| Scenario                                              | Status   | Note                                                                                                        |
| ----------------------------------------------------- | -------- | ----------------------------------------------------------------------------------------------------------- |
| Import a Skill archive into the editor                | untested | Compare the imported file tree and initial history with the source archive.                                 |
| Leave the workspace unchanged after a rejected import | untested | Inspect workspace membership and the existing draft after each refusal.                                     |
| Save incomplete metadata without publishing it        | untested | Save an incomplete description, attempt publication and resolve the existing binding.                       |
| Restore and publish an earlier Skill                  | untested | Check the restored draft, runtime content before and after republishing, and the Agent's unchanged binding. |
| Export saved edits before publication                 | untested | Compare archive contents and version count with and without a previous publication.                         |
| Copy an edited Skill without its consumers            | untested | Compare both sets of consumers, tags and files after duplication.                                           |
| Confirm a referenced Skill by display name            | untested | Compare references and bindings after failed and successful confirmation.                                   |
