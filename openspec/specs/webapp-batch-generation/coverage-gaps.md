# Web App batch text generation coverage gaps

These scenarios have no linked tests yet. Each note identifies what the corresponding test must verify.

| Scenario                                         | Status   | Note                                                                                             |
| ------------------------------------------------ | -------- | ------------------------------------------------------------------------------------------------ |
| Match the prompt columns before running          | untested | Check the reversed columns, an empty file and a header without data.                             |
| Report the first invalid row                     | untested | Verify the reported column, line number and length boundary for both failures.                   |
| Advance waiting rows without replacing the batch | untested | Observe task identities before and after a blocked submission and the promotion of waiting rows. |
| Recover failed rows or clear the batch           | untested | Verify which rows retry, the retained successes and the empty result set after reset.            |
