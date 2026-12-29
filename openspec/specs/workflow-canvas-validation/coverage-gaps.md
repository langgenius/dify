# Coverage gaps: Workflow Canvas Validation

This baseline documents existing behavior. `untested` means that no test has yet been linked to the complete scenario. Existing tests of individual checks may overlap. The last column identifies the assertions to verify before linking a test.

| Scenario                                                          | Status   | Note                                                                                        |
| ----------------------------------------------------------------- | -------- | ------------------------------------------------------------------------------------------- |
| Choose an endpoint                                                | untested | Exercise the direction and container restrictions together.                                 |
| Refuse a back edge or a boundary crossing                         | untested | Assert unchanged edges for both refusals.                                                   |
| Distinguish branch handles                                        | untested | Compare duplicate, parallel and read-only gestures.                                         |
| Start selection remains incomplete                                | untested | Check warning count and publication together.                                               |
| Check reachability by resource                                    | untested | Compare apps, snippets and pipelines with the same disconnected nodes.                      |
| A disconnected island contains a configured output                | untested | Check both warnings before and after connecting the island.                                 |
| Container membership only satisfies connectivity                  | untested | Assert the isolated child retains its configuration error.                                  |
| Distinguish missing entry from missing output                     | untested | Compare Start-only app modes.                                                               |
| Revalidate the current graph before publishing                    | untested | Check fresh dependencies, first failure order and Call Agent revalidation after draft sync. |
| An unpublished Call Agent target blocks publication only          | untested | Verify the same finding blocks publication while leaving the test run available.            |
| Repair the last blocking issue                                    | untested | Check both actions with only a test connection missing.                                     |
| Dataset refresh fails after a clean checklist                     | untested | Confirm no publish attempt after lookup failure.                                            |
| Determine the applicable depth limit                              | untested | Compare plan lookup failure with the configured local limit.                                |
| A join lies on paths of different lengths                         | untested | Combine join depth with a changed plan limit.                                               |
| Add a User Input field                                            | untested | Cover duplicate labels and type-specific restrictions.                                      |
| Save a conversation variable                                      | untested | Exercise object keys and description boundaries.                                            |
| Submit run inputs                                                 | untested | Check overrides, pending uploads and overlapping runs.                                      |
| Preserve explicit false and zero                                  | untested | Combine typed values with an empty file list.                                               |
| Reject a conflicting environment rename                           | untested | Assert the saved name survives a normalized collision.                                      |
| Validate response content                                         | untested | Contrast Answer and End row requirements.                                                   |
| A producer loses a referenced output                              | untested | Check issue count during incremental repair.                                                |
| Outputs collide across branches                                   | untested | Verify trimming and case sensitivity on three branches.                                     |
| Check configured operations                                       | untested | Verify every operation row including zero and false.                                        |
| Change a binary request to a text request                         | untested | Check the issue clears on mode change.                                                      |
| Distinguish missing groups from empty groups                      | untested | Exercise all three aggregation states.                                                      |
| Validate comparison operands                                      | untested | Contrast nested and direct Boolean comparisons.                                             |
| Check a loop boundary                                             | untested | Cover both endpoints and malformed counts.                                                  |
| Distinguish a branch definition from a connection                 | untested | Remove ELSE metadata independently of the edge.                                             |
| Configure structured output                                       | untested | Check import, visual and schema editor failures.                                            |
| Supply model inputs                                               | untested | Verify vision across all three node types.                                                  |
| Model selection becomes incompatible                              | untested | Change the environment mode after selecting a model.                                        |
| Memory query differs by resource                                  | untested | Compare explicit and omitted queries by editor.                                             |
| Configure a knowledge space query                                 | untested | Check automatic filtering with each query source.                                           |
| Validate pipeline endpoints                                       | untested | Exercise authorization, embedding status and reranking.                                     |
| An attachment supplies the entire query                           | untested | Clear the sole attachment and check the resulting error.                                    |
| Change the classic retrieval mix                                  | untested | Contrast external-only and mixed datasets.                                                  |
| Select an authorization source                                    | untested | Cover workspace, direct and reused credentials.                                             |
| Check required tool values                                        | untested | Compare missing inputs, empty selectors and wrapped setting values.                         |
| Empty multiple selections differ between tool inputs and settings | untested | Exercise both fields through the catalog and checklist together.                            |
| Reject indirect authorization                                     | untested | Verify a chain with an authorized root.                                                     |
| Trigger on another branch conflicts with end-user authorization   | untested | Check path independence with a test connection.                                             |
| Check a native Agent V2 job                                       | untested | Cover reserved markers, routes and inline dependencies.                                     |
| Resolve an external job                                           | untested | Distinguish missing details from unsupported modes.                                         |
| Check external output defaults                                    | untested | Include nested fields and file-containing defaults.                                         |
| An inline binding is incomplete                                   | untested | Compare Roster and inline snapshot requirements.                                            |
| An external Agent is disabled after editing                       | untested | Assert selection and publication refusal after refresh.                                     |
| Define webhook inputs                                             | untested | Combine type restrictions with reserved keys.                                               |
| Check subscribed event parameters                                 | untested | Contrast legacy fallback and wrapped constants.                                             |
| Normalize a header before collision detection                     | untested | Verify the conflicting change is discarded.                                                 |
| A syntactically plausible schedule has no next occurrence         | untested | Isolate failure to compute a future time.                                                   |
| Check messaging delivery                                          | untested | Combine feature state, placeholders and debug channels.                                     |
| Validate recipient identity                                       | untested | Cover each recipient kind and canonical form.                                               |
| Reject repeated addresses or request links                        | untested | Verify sequential repairs expose the second failure.                                        |
| Contact lookup fails                                              | untested | Compare contacts with direct email delivery.                                                |
| A node becomes invalid during a single run setup                  | untested | Assert both panel closure and error feedback.                                               |
