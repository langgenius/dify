# Coverage gaps for Cloud Knowledge Capacity

These scenarios have no linked test in this repository. The notes describe what to verify when linking existing checks or adding coverage.

| Scenario                                                                         | Status   | Note                                                                                  |
| -------------------------------------------------------------------------------- | -------- | ------------------------------------------------------------------------------------- |
| Disabling a document does not release a slot                                     | untested | Compare counts and new upload eligibility before and after disabling.                 |
| A processing failure still occupies capacity                                     | untested | Compare the retained failed document with a successfully processed one.               |
| Only completed removal frees the document slot                                   | untested | Read the quota on both sides of completed removal.                                    |
| A workspace without a vector store has no measured usage                         | untested | Verify the storage reading and the capacity decision before first use.                |
| A failed reading preserves the limit without claiming free space                 | untested | Check the dedicated reading and its rendered card together.                           |
| Unverified storage blocks the Documents page                                     | untested | Fail or invalidate the fresh storage read after selection.                            |
| The classic knowledge API distinguishes paid access during a measurement failure | untested | Compare the explicit unknown flag across plans separately from total billing failure. |
| A full storage allocation blocks a new upload                                    | untested | Check exact equality while the document count still permits an upload.                |
