# Annotation replies coverage gaps

These scenarios have no linked tests yet. Each note identifies what the corresponding test must verify.

| Scenario                                         | Status   | Note                                                                                       |
| ------------------------------------------------ | -------- | ------------------------------------------------------------------------------------------ |
| Import only complete pairs                       | untested | Check trimming, valid record count and rejection when no usable pair remains.              |
| Identify an oversized field                      | untested | Test exact and one-over limits separately for questions and answers.                       |
| Reject an import that exceeds remaining capacity | untested | Check remaining quota independently of the per-file limit.                                 |
| Keep embeddings when adjusting the threshold     | untested | Read back the threshold and verify that embeddings were neither replaced nor recalculated. |
| Skip indexing for disabled replies               | untested | Observe each edit type with matching disabled.                                             |
| Remove only committed matches from the index     | untested | Exercise duplicates, foreign identifiers and a failure during the bulk change.             |
