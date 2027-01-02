# Coverage gaps: service-api-clients

These scenarios have no linked test in this repository. The notes identify the missing assertions.

| Scenario                                  | Status   | Note                                                                       |
| ----------------------------------------- | -------- | -------------------------------------------------------------------------- |
| A disabled app cannot run                 | untested | Exercise both states with the old key and inspect run history.             |
| Missing caller information                | untested | Compare omitted and valid user values.                                     |
| The same caller label is reused           | untested | Cross the two conversation identifiers with the same user label.           |
| Another caller knows a message identifier | untested | Inspect the original conversation and feedback after both attempts.        |
| Compare a blocking and a streaming answer | untested | Reassemble a streamed answer and compare its identifiers to saved history. |
| Use the wrong app mode                    | untested | Check the error and the absence of a new conversation.                     |
| Stop a live task                          | untested | Observe independent live streams and check which receives the stop.        |
| Read older records                        | untested | Page both lists against stable history for two users.                      |
| List a mixed set of bindings              | untested | Repeat collection access after the last eligible binding disappears.       |
| Distinguish inaccessible targets          | untested | Compare the three direct reads and their error categories.                 |
| A document belongs to another library     | untested | Repeat the mismatch with a read and a text edit.                           |
| Import text or a file                     | untested | Poll both accepted batches and compare an omitted upload.                  |
| Check a batch without documents           | untested | Compare empty and missing-library responses.                               |
| Rename through a legacy text operation    | untested | Check index work separately for omitted, null and empty text.              |
| Use a legacy knowledge source import      | untested | Exercise both legacy formats and compare client and service failures.      |
| Bind several knowledge tags               | untested | Check tag lists on two targets and repeat with a missing target.           |
