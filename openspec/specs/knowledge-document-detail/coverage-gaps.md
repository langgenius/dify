# Coverage gaps: Knowledge Document Detail

Scenarios of this capability that no test in this repository fully verifies. A scenario that is
not listed here is referenced by at least one test (`spec: knowledge-document-detail/<scenario>`);
`scripts/check_openspec_coverage.py` fails when this list and the tests disagree, and
`--report` prints the full scenario-to-test table.

- `untested`: no automated test. The note says what is missing.
- `upstream`: verified only by tests in the knowledge-fs repository, which this check cannot see.
- `partial`: a test references the scenario but does not assert the part named in the note.

| Scenario                                      | Status   | Note                                                                                                                                                                                                                 |
| --------------------------------------------- | -------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Member without read access                    | partial  | No test with a real permission assignment                                                                                                                                                                            |
| Document opens from the list                  | partial  | The link back to Documents is not asserted                                                                                                                                                                           |
| Revision history cannot be loaded             | partial  | The notice shown beside already displayed content is not asserted separately; default selection is covered by `detail/model.spec.ts` › "selects the active revision and falls back to the newest available revision" |
| Deep link to a chunk far into a long document | partial  | Scroll position is not verified in a real browser                                                                                                                                                                    |
| Empty chunk                                   | partial  | The "Empty chunk" text in the reading pane is not asserted                                                                                                                                                           |
| Reading pane presentation                     | partial  | The copy action and list/table rendering are not asserted; complete chunk text is covered by `detail/model.spec.ts` › "uses structured headings and preserves the complete chunk text"                               |
| Image fails to load                           | untested | Fallback text and the 25 MB server limit are untested; placement is covered by "loads protected document images next to the chunk selected by canonical offsets"                                                     |
| Chunks are still loading                      | untested | "—" placeholder while chunks load is untested                                                                                                                                                                        |
| Retrieval count unknown                       | untested | Source naming is covered by "uses source provenance instead of exposing an internal source id"; file size by "renders a valid empty file size as zero bytes"                                                         |
| Document facts                                | partial  | Added date, last-indexed time and revision number are not asserted separately                                                                                                                                        |
| Index figures                                 | partial  | Average chunk length and the 7-day retrieval count are not asserted separately                                                                                                                                       |
| Creating a field fails                        | partial  | Concurrent-change refusal on save has no test                                                                                                                                                                        |
| Field name rules                              | partial  | The 255-character limit is not asserted separately                                                                                                                                                                   |
| Reserved field name                           | untested | Reserved names are not asserted one by one                                                                                                                                                                           |
| Read-only member                              | untested | Read-only state of the Meta Data panel is untested; name validation is covered by "validates a metadata name in the metadata drawer before submitting it"                                                            |
| Models are not configured                     | partial  | Session restore is covered by "restores an accepted re-index after the document page remounts"                                                                                                                       |
| Confirmed re-index from the header            | untested | Backend behaviour; needs a full-stack test (see knowledge-documents)                                                                                                                                                 |
