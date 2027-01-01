# Draft variables across workflow editors coverage gaps

These scenarios have no linked tests yet. Each note identifies what the corresponding test must verify.

| Scenario                                                     | Status   | Note                                                                                                                                |
| ------------------------------------------------------------ | -------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| Refuse a non-editor before revealing pipeline existence      | untested | Check equivalent refusals and retained records for each role with both owner identifiers.                                           |
| Resolve only a supported owner in the active workspace       | untested | Compare a supported local owner with a local unsupported app and an out-of-workspace owner.                                         |
| EE - Separate pipeline and app permissions                   | untested | Exercise layout view, app edit and knowledge base edit separately and repeat after granting knowledge base edit.                    |
| EE - Resolve the knowledge base of a missing pipeline        | untested | Compare failed knowledge base resolution with denied permission on a known pipeline.                                                |
| Reject a known variable through the wrong pipeline or member | untested | Run all four operations against mismatched owners and members and reread the original value in its correct scope.                   |
| Hide reserved groups throughout a snippet                    | untested | Compare filtered summaries, both group lists and all direct operations using known hidden identifiers.                              |
| Page through twenty-five variables                           | untested | Verify order, page sizes, omitted values and first-page-only counts at the default and boundary sizes.                              |
| Refuse a reserved group as a canvas node                     | untested | Compare the rejected node requests with the real node list and the dedicated system listing.                                        |
| Keep summaries readable when full content is missing         | untested | Check the two failed value reads and successful summary lookup for the same identifier.                                             |
| Inspect a saved node value without a draft workflow          | untested | Check which operations require the draft, including the app conversation listing, and confirm the failed reset preserves the value. |
| Initialize only the missing Chatflow value                   | untested | Confirm missing defaults appear once on repeated reads and another editor starts with their own defaults.                           |
| Compare numeric and secret values across editors             | untested | Compare the inspector types, masks, values and edit flags across all three owners.                                                  |
| Rename a numeric output and save zero                        | untested | Check the edited flag, selector and value after each operation and confirm invalid text leaves the final value intact.              |
| Clear an editable text or boolean output                     | untested | Compare explicit empty text and false with an omitted value after reopening the snippet.                                            |
| Use an upload in a snippet or knowledge pipeline             | untested | Check successful local selection followed by a foreign upload and a malformed description for each owner.                           |
| Delete the output while another edit is pending              | untested | Check the pending edit result and subsequent node listing following deletion.                                                       |
| Reset outputs that cannot be replayed                        | untested | Check both unchanged outputs and verify that a direct edit of the read-only output is rejected.                                     |
| Distinguish a removed node from lost execution output        | untested | Check both reset results and inspect the subsequent variable list for retained and removed entries.                                 |
| Clear one node and then one owner                            | untested | Inspect both members’ collections and the separate snippet after every deletion scope.                                              |
| Delete a large value during a file cleanup failure           | untested | Check the successful deletion, subsequent missing-variable result and recorded cleanup failure.                                     |
| Replace definitions with a shorter list                      | untested | Compare complete replacement in both modes with patch semantics for omitted entries.                                                |
| Patch an environment list by identifier                      | untested | Verify identifier matching, update position, append order and untouched fields in a mixed patch.                                    |
| Reject inconsistent environment changes together             | untested | Exercise each invalid batch alongside a valid change and confirm that no partial edits survive.                                     |
