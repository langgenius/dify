# Workspace resource tags coverage gaps

These scenarios have no linked tests yet. Each note identifies what the corresponding test must verify.

| Scenario                                                     | Status   | Note                                                                                     |
| ------------------------------------------------------------ | -------- | ---------------------------------------------------------------------------------------- |
| Check app and knowledge base binding permissions             | untested | Test the Console role boundary separately from a dataset client lacking edit permission. |
| Keep Agent classifications on roster identities              | untested | Check both identities and a dataset editor attempting the same Agent change.             |
| EE - Check Agent access separately for each requested target | untested | Read both targets after independent binding requests with different edit permissions.    |
| EE - Require snippet modification permission                 | untested | Check both binding directions under a denied snippet grant.                              |
| Assign a mixture of usable and unavailable tags              | untested | Check the exact bound set and count with mixed and repeated tag identifiers.             |
| Remove one binding from a shared tag                         | untested | Inspect counts and filtered apps before and after removing one binding.                  |
| Rename then delete a tag                                     | untested | Verify the renamed filter, count and type isolation before and after deletion.           |
| Scope counts to visible knowledge bases                      | untested | Compare counts and visible tags for restricted and unrestricted lists.                   |
