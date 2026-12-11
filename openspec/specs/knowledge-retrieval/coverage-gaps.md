# Coverage gaps: Knowledge Retrieval

Scenarios of this capability that no test in this repository fully verifies. A scenario that is
not listed here is referenced by at least one test (`spec: knowledge-retrieval/<scenario>`);
`scripts/check_openspec_coverage.py` fails when this list and the tests disagree, and
`--report` prints the full scenario-to-test table.

- `untested`: no automated test. The note says what is missing.
- `upstream`: verified only by tests in the knowledge-fs repository, which this check cannot see.
- `partial`: a test references the scenario but does not assert the part named in the note.

| Scenario | Status | Note |
|---|---|---|
| Run an image-only query | partial | Record label "Query images" is not asserted |
| Nothing to ask | partial | Covers the workflow node only; the composer's disabled Run for blank text and the console payload rule have no test |
| Attach a fifth image | untested | No test for the 4-image cap in the composer |
| Pick an unsupported or oversized file | partial | Server side only; composer-side refusal and its message are untested |
| Reference another user's upload through the API | partial | HTTP status mapping (404 / 413 / 400) at the console endpoint is untested |
| Fast returns chunks without an answer | partial | Absence of a generated answer is not asserted; pipeline behaviour is only tested in the backend repository |
| Research returns an answer with evidence | partial | Mocked task; no full-stack research run |
| Open the composer | untested | The default mode and the absence of an automatic mode are not asserted |
| Fast fuses semantic and full-text recall | untested | Pipeline behaviour is tested in the backend repository only |
| Deep expands through the knowledge graph | untested | Pipeline behaviour is tested in the backend repository only |
| Research works through several steps | untested | Pipeline behaviour is tested in the backend repository only |
| Fast searches by the image itself | untested | Image handling per mode is tested in the backend repository only |
| Deep or Research describes the image | untested | Image handling per mode is tested in the backend repository only |
| A run takes a long time | partial | Rate-limit rejection of a run is untested |
| Expand the chunk list | partial | Score formatting is covered by `web/features/new-rag/retrieval/__tests__/model.spec.ts` › "normalizes trace evidence metadata and keeps the score readable"; the "+N" image overflow is untested |
| Read an evidence card | partial | The "Rev n" and "Page n" labels are not asserted |
| A chunk carries more than four images | untested | The 4-thumbnail cap and the "+N" overflow are untested |
| See the first chunks of a result | partial | The initial counts of 3 and 5 are not asserted as such |
| Load further pages of evidence | partial | The page size of 100 is not asserted |
| Open a chunk | partial | Arrival in the document viewer at the right chunk is not tested end to end |
| The source document cannot be resolved | partial | The "not found" branch (lookup succeeds with no document) is untested |
| A run returns no chunk | partial | Only the unpublished case; the advice text is not asserted |
| A saved record cannot be loaded | partial | Research records only; a single-query record that fails to load is untested |
| Watch a running research task | partial | The elapsed-time label is not asserted |
| Leave the page during research | partial | Mocked task; continued execution in the background is not tested end to end |
| Live progress is unavailable | untested | The one-second polling fallback is not asserted |
| Citation number has no matching chunk | untested | Out-of-range and in-code citations are untested |
| Cancel fails | untested | Neither a successful cancel request nor a refused one is asserted; the Cancel button is only checked for presence |
| Cancel a running task | untested | No test sends a cancel request or asserts the "Canceled" state |
| Filter to workflow queries | untested | The source filter and origin badge have no component test; `web/features/new-rag/retrieval/__tests__/model.spec.ts` › "keeps the trace source and defaults legacy traces to retrieval tests" covers only the mapping |
| First visit to a new knowledge base | partial | Covers the opposite branch; the two empty-state texts are not asserted |
| Queries from other callers | partial | Mapping only; the origin label and the filter options have no component test |
| Read a record row | partial | The attached-image count on a row is not asserted |
| The record's image file no longer belongs to the viewer | untested | Placeholder rendering is untested |
| Choose a bad case reason | partial | The **Low score** reason is not exercised |
| Keep a result as a golden question | partial | The "Saved as golden question" state and **View in Quality** are not asserted |
| The result has no saved single-query record | partial | Research results are not covered |
| The result has no chunks | untested | Hiding **Keep golden question** for a result without chunks is untested |
| Member without query permission | partial | Server-side refusal of a query without permission is not tested for these endpoints |
