# Coverage gaps for Classic Knowledge Sources

These scenarios have no linked test in this repository. The notes describe what to verify when linking existing checks or adding coverage.

| Scenario                                                                 | Status   | Note                                                                                           |
| ------------------------------------------------------------------------ | -------- | ---------------------------------------------------------------------------------------------- |
| An administrator starts external authorization                           | untested | Compare the connections before and after requesting the link.                                  |
| A regular member cannot manage integrations                              | untested | Check each management action independently of document access.                                 |
| An internal integration needs a configured credential                    | untested | Exercise both outcomes without an external consent redirect.                                   |
| Denied consent returns to the console without a binding                  | untested | Check both a supplied error and the missing error fallback.                                    |
| A valid code can be used after a failed binding attempt                  | untested | Follow a failed exchange through a second consent and successful binding.                      |
| Reauthorization restores an existing connection                          | untested | Compare binding identity and refreshed source information across reauthorization.              |
| A disabled connection cannot be refreshed                                | untested | Verify visibility, refresh and repeated state changes together.                                |
| Refreshing a connection updates its authorized inventory                 | untested | Compare authorized source information with the unchanged document list.                        |
| EE - Credential permissions apply to integration management              | untested | Verify enterprise denial even for a role that otherwise qualifies.                             |
| A new import starts without bound pages                                  | untested | Check nesting, page type and binding flags without a target.                                   |
| Binding indicators belong to one knowledge base                          | untested | Compare three pages using one credential across two knowledge bases.                           |
| An invalid target cannot supply binding information                      | untested | Exercise access denial and the wrong source type separately.                                   |
| Preview and estimate leave documents unchanged                           | untested | Compare document identities before and after preview and estimation.                           |
| Unavailable credentials and unknown page types prevent preview           | untested | Assert both errors without revealing page text.                                                |
| The first import creates documents by page identity                      | untested | Use equal titles and distinct page identifiers to check first import.                          |
| A revised selection retains matching documents and removes omitted pages | untested | Verify the retained identity, the new indexing work and the omitted document after cleanup.    |
| Bulk sync excludes inactive documents                                    | untested | Compare all three states after the same bulk request.                                          |
| The selected document must be an editable Notion source                  | untested | Check the archived and wrong-source cases independently.                                       |
| An unchanged page keeps its completed index                              | untested | Compare chunk and document identities across repeated requests.                                |
| An unchanged timestamp cannot complete an unfinished index               | untested | Verify that an initial or interrupted import produces indexed content even without a new edit. |
| A changed page replaces the previous chunks                              | untested | Check old and new text against a stable document identity.                                     |
| A source check failure preserves a previously completed index            | untested | Test both credential loss and an invalid edit time against existing indexed content.           |
| A source check failure without an index leaves an error                  | untested | Follow a first failure through a successful retry.                                             |
| An outdated source check cannot complete a replacement document          | untested | Deliver a late result after replacing the page with one sharing its timestamp.                 |
| A workspace member starts a multi-page crawl                             | untested | Check a non-administrator's job and how its results respect the selected limits.               |
| A single Jina Reader page requires no job                                | untested | Verify direct completion and an unchanged document list.                                       |
| Invalid crawl input is rejected before starting                          | untested | Check all three failures independently of provider availability.                               |
| A provider refusal leaves no job to follow                               | untested | Distinguish missing credentials and provider refusal from asynchronous failure.                |
| A malformed job identifier cannot select a crawl                         | untested | Check invalid characters, the maximum valid length and the first invalid length.               |
| A job from another provider account is inaccessible                      | untested | Check all three uses of a known identifier under the wrong account.                            |
| An older WaterCrawl job can be verified by its provider                  | untested | Check matching and mismatched provider results for an unrecorded job.                          |
| An unrecorded Jina Reader job is refused                                 | untested | Verify that provider visibility alone cannot authorize the lookup.                             |
| Changing an endpoint requires new proof for a job lookup                 | untested | Use the same provider and job identifier on separate endpoints.                                |
| WaterCrawl progress becomes a selectable result                          | untested | Check progress before completion and the final selection.                                      |
| A failed or cancelled Jina Reader job stops polling                      | untested | Drive the preview from each active state to both terminal failures.                            |
| WaterCrawl cancellation and failure appear as errors                     | untested | Exercise all three provider states in the preview.                                             |
| A successful retry replaces a crawl error                                | untested | Compare job identifiers and the visible selection after the retry.                             |
| Leaving a Firecrawl preview discards a late result                       | untested | Resolve a pending status check after closing the preview.                                      |
| An import uses only selected pages                                       | untested | Compare each selected URL and job with the resulting documents.                                |
| Completed Firecrawl pages remain available for import                    | untested | Make the original crawl unavailable at the provider before importing.                          |
| Cleanup preserves results that are still in use                          | untested | Check a shared result after both deletion and expiry.                                          |
| A sync reads the current page only once at a time                        | untested | Check the overlapping request and compare the final text to the live page.                     |
| A saved job cannot silently move to a new endpoint                       | untested | Try the old job even when the new endpoint recognizes its identifier.                          |
| A legacy job without an endpoint requires a new crawl                    | untested | Contrast an incomplete saved job with a jobless single-page source.                            |
| A failed sync can be retried without creating another document           | untested | Verify the terminal error and transition back to waiting on the same document.                 |
