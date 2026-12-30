# Coverage gaps: classic-knowledge-retrieval

These scenarios have no linked test in this repository. The notes identify the missing assertions.

| Scenario                                      | Status   | Note                                                                |
| --------------------------------------------- | -------- | ------------------------------------------------------------------- |
| Update an enabled segment                     | untested | Check stored content and search results after both indexing passes. |
| Disable one segment                           | untested | Compare returned segment identities before and after disablement.   |
| Change a child chunk                          | untested | Compare both parent lists and reject a mismatched child identifier. |
| Cloud restricts child edits                   | untested | Compare child reads and edits across plan eligibility.              |
| A CSV import fails during indexing            | untested | Interrupt indexing after a known row and reconcile the count.       |
| Reject a mixed metadata update                | untested | Compare all documents after a late validation failure.              |
| Remove a custom field                         | untested | Read the schema and two document details after deletion.            |
| Toggle built-in fields                        | untested | Compare display and filtering across both transitions.              |
| Compare filtered hits with workflow sources   | untested | Compare the document and segment identities on both surfaces.       |
| No metadata value matches                     | untested | Inspect both outputs and hit-test history.                          |
| A stale match points outside the library      | untested | Include a valid hit and a stale foreign reference together.         |
| Search an external knowledge base             | untested | Compare provider results and the console without a local model.     |
| Provider authentication or availability fails | untested | Compare rejection, timeout and a valid empty response.              |
| Review an in-use connection                   | untested | Compare the count, cancellation and explicit confirmation.          |
| Usage cannot be checked                       | untested | Hold the check open, fail it and retry.                             |
