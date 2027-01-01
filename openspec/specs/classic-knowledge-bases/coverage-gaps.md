# Coverage gaps: classic-knowledge-bases

These scenarios have no linked test in this repository. The notes identify the missing assertions.

| Scenario                                            | Status   | Note                                                                         |
| --------------------------------------------------- | -------- | ---------------------------------------------------------------------------- |
| Choose economical indexing                          | untested | Create an economical dataset with no embedding provider.                     |
| Use high-quality indexing                           | untested | Compare an implicit default with an unavailable model during preparation.    |
| Select who can see the library                      | untested | Save each choice and compare access for the creator and two other members.   |
| Creator access cannot be initialized                | untested | Fail the creator policy step and check for an orphan library.                |
| A member loses access                               | untested | Compare the former member's session and an independently issued key.         |
| Reading a dataset does not authorize key management | untested | Exercise both operations with a read-only role.                              |
| Confirm a library used by an app                    | untested | Exercise cancellation and confirmation with a linked app.                    |
| Clear key bindings after deletion                   | untested | Replay both keys after deletion including a previously cached request.       |
| Estimate before import                              | untested | Check document count after two previews with different rules.                |
| One file fails to index                             | untested | Compare batch progress, document detail and retrieval after a mixed outcome. |
| Pause and resume                                    | untested | Check allowed and invalid transitions on the same document.                  |
| Retry selected failures                             | untested | Inspect accepted work and retrieval before the retry finishes.               |
| Refresh an existing website document                | untested | Submit two refreshes and verify the final document identifier and count.     |
| Reject an ineligible source                         | untested | Compare status and enabled flags before and after both requests.             |
| Request summaries for a mixed selection             | untested | Inspect summary work for the valid documents after rejection.                |
| Disable a document with a summary                   | untested | Run the same query before disablement, after removal and after re-enabling.  |
