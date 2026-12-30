# Coverage gaps: workflow-model-outputs

These scenarios have no linked test in this repository. The notes identify the missing assertions.

| Scenario                                    | Status   | Note                                                                         |
| ------------------------------------------- | -------- | ---------------------------------------------------------------------------- |
| Stream a direct answer                      | untested | Concatenate text and compare it with the final node output.                  |
| Wait for a polled result                    | untested | Observe progress, the terminal text event and downstream execution together. |
| Polling exceeds a limit                     | untested | Exercise elapsed time and attempt exhaustion independently.                  |
| A provider returns an incomplete status     | untested | Supply both malformed responses and check that polling stops.                |
| Separate reasoning from the answer          | untested | Compare answer and reasoning with and without a dedicated value.             |
| Keep tagged output                          | untested | Switch format for the same tagged response.                                  |
| Use a validated object                      | untested | Read a nested property in a downstream node.                                 |
| Reject an unusable structured result        | untested | Compare absent and invalid structured data against the same schema.          |
| Extract from a tool call or a text response | untested | Compare both forms of the same object.                                       |
| No object can be extracted                  | untested | Check both the execution state and the extraction outputs.                   |
| A required field is missing                 | untested | Compare a missing key with and without a substitute key.                     |
| Number conversion fails                     | untested | Distinguish a failed conversion from a valid numeric zero.                   |
| A choice is outside the allowed list        | untested | Compare a configured option with a different string.                         |
