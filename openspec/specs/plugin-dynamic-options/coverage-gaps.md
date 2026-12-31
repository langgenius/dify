# Plugin parameter options coverage gaps

These scenarios have no linked tests yet. Each note identifies what the corresponding test must verify.

| Scenario                                                | Status   | Note                                                                                             |
| ------------------------------------------------------- | -------- | ------------------------------------------------------------------------------------------------ |
| Choose between a trigger draft and a saved subscription | untested | Verify which credential source is used with an active draft and with only a saved subscription.  |
| Reject a missing credential or wrong package            | untested | Distinguish provider discovery from the actual options request and check no credential dispatch. |
| Represent a successful empty lookup                     | untested | Check that the empty list is a successful result rather than an error.                           |
| Handle a rejected lookup                                | untested | Compare a plugin permission rejection and an internal failure containing sensitive test data.    |
