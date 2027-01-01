# External Agent management and monitoring coverage gaps

These scenarios have no linked tests yet. Each note identifies what the corresponding test must verify.

| Scenario                                                  | Status   | Note                                                                                                     |
| --------------------------------------------------------- | -------- | -------------------------------------------------------------------------------------------------------- |
| Check permission before contacting a remote Agent         | untested | Verify absence of outbound requests for role denial and invalid authentication settings.                 |
| Keep failed verification separate from a saved connection | untested | Check failed verification, then read the public details of a successfully verified and saved connection. |
| Resolve a conflicting save                                | untested | Compare the authoritative saver and save time after a stale write and reload.                            |
| Edit, disable and remove an External Agent                | untested | Read profile and connection metadata after each operation and verify post-deletion lookup.               |
| Keep app details out of aggregate monitoring              | untested | Compare the two representations including when no apps have calls.                                       |
| Inspect only the permitted step                           | untested | Check the selected step identity and the absence of authorization values and unrelated step bodies.      |
| Avoid exposing a secret prefix at the display boundary    | untested | Place both values across the cutoff in field names and content.                                          |
| Show file metadata without its content                    | untested | Inspect the summary and both encoded and plain inline data representations.                              |
