# Coverage gaps: Account Email Identity

Scenarios of this capability that no test in this repository fully verifies. A scenario that is
not listed here is referenced by at least one test (`spec: account-email-identity/<scenario>`);
`scripts/check_openspec_coverage.py` fails when this list and the tests disagree, and
`--report` prints the full scenario-to-test table.

- `untested`: no automated test. The note says what is missing.
- `partial`: a test references the scenario but does not assert the part named in the note.

| Scenario                                                                   | Status   | Note                                                                                                                                                             |
| -------------------------------------------------------------------------- | -------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| EE - Accounts written by Dify Enterprise are found by equivalent addresses | untested | Dify Enterprise produces the outcome and verifies it in its own repository: its normalizer runs against a byte-identical copy of the published acceptance cases. |
