# Coverage gaps for Cloud Compliance Document Downloads

These scenarios have no linked test in this repository. The notes describe what to verify when linking existing checks or adding coverage.

| Scenario                                             | Status   | Note                                                                   |
| ---------------------------------------------------- | -------- | ---------------------------------------------------------------------- |
| The role and plan must both qualify                  | untested | Check a role mismatch and a plan mismatch separately.                  |
| A protected document is delivered as a marked copy   | untested | Inspect the returned document and corresponding outcome.               |
| A generation failure is visible                      | untested | Fail copy generation and inspect the user result and recorded outcome. |
| A completed download can be reused                   | untested | Compare the links and copy generation count on an immediate repeat.    |
| A concurrent request reports work in progress        | untested | Hold the first preparation open while submitting the second.           |
| An unsuccessful link request preserves the allowance | untested | Compare allowance changes after failure, invalid response and success. |
