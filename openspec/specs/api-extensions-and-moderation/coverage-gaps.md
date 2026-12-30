# API extensions and moderation coverage gaps

These scenarios have no linked tests yet. Each note identifies what the corresponding test must verify.

| Scenario                                                 | Status   | Note                                                                                                    |
| -------------------------------------------------------- | -------- | ------------------------------------------------------------------------------------------------------- |
| Reject duplicate names and short keys                    | untested | Verify both failures with an unchanged list and no endpoint contact.                                    |
| Keep the key on an ordinary edit                         | untested | Check the credential used by the endpoint and the masked read after updating.                           |
| Reject an unresponsive extension                         | untested | Compare the saved name, endpoint and key after failed creation and update.                              |
| Reuse a verified verdict for repeated text               | untested | Compare submitted segments, order and batch boundaries for a repeated segment and a verified cache hit. |
| Enforce a timely rejection despite an outage             | untested | Deliver rejection and unavailability in both orders and verify the phase and reply.                     |
| Do not approve unchecked text                            | untested | Check both timeout and incomplete responses, including the next check's submitted text.                 |
| Allow continuation only for a recognized platform outage | untested | Check model invocation and absence of a cached approval after a timeout.                                |
| Report explicit policy failures safely                   | untested | Verify the public failure classification and withholding of unchecked content.                          |
