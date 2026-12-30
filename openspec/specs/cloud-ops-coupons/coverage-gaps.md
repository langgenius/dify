# Coverage gaps for Cloud Coupon Operations

These scenarios have no linked test in this repository. The notes describe what to verify when linking existing checks or adding coverage.

| Scenario                                              | Status   | Note                                                              |
| ----------------------------------------------------- | -------- | ----------------------------------------------------------------- |
| An ineligible case cannot issue codes                 | untested | Exercise each ineligible state for the same generation request.   |
| A shared code is available on completion              | untested | Compare the returned code and the saved case outcome.             |
| Individual codes can finish after the request returns | untested | Observe an unfinished task followed by its successful result.     |
| Failed generation does not appear complete            | untested | Check the failed state and absence of a successful export source. |
| An incomplete result cannot be exported               | untested | Try pending generation and a result with no usable identifiers.   |
| An export covers the selected case only               | untested | Compare two cases with distinct redemptions.                      |
