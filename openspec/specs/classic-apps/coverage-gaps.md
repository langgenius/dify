# Classic app configuration and execution coverage gaps

These scenarios have no linked tests yet. Each note identifies what the corresponding test must verify.

| Scenario                                          | Status   | Note                                                                                                               |
| ------------------------------------------------- | -------- | ------------------------------------------------------------------------------------------------------------------ |
| Apply feature defaults in each classic editor     | untested | Read back all three defaults after publishing configurations that omit the respective fields.                      |
| Reject invalid legacy Agent settings              | untested | Check the active strategy after a rejected publish.                                                                |
| Change the selected knowledge base                | untested | Read both the active configuration and knowledge base associations after success and a forced association failure. |
| Preserve an unchanged secret on a configured tool | untested | Verify the value used by the same tool after a masked round trip.                                                  |
| Use a model override only in preview              | untested | Compare preview and published model use and check rejection of a non-debug override.                               |
| Resolve moderation before annotation matching     | untested | Observe the reply and model calls for blocked and permitted annotation matches.                                    |
| Prefer the advertised tool calling capability     | untested | Exercise models advertising single and multiple tool calls with the same configured strategy.                      |
| Reject an unknown reasoning mode                  | untested | Compare rejection of an unknown mode with successful chat and completion selection.                                |
