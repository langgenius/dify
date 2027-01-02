# End-user connections coverage gaps

These scenarios have no linked tests yet. Each note identifies what the corresponding test must verify.

| Scenario                                             | Status   | Note                                                                                                          |
| ---------------------------------------------------- | -------- | ------------------------------------------------------------------------------------------------------------- |
| Check one connection for two independent nodes       | untested | Assert two distinct requirements, one provider check and absence of both plaintext and encrypted credentials. |
| Reuse a source node's authorization                  | untested | Compare selecting the source and selecting only the reusing tool.                                             |
| Leave a missing selection unresolved                 | untested | Verify readiness, the missing selection and the retained default.                                             |
| Hide another user's connection                       | untested | Compare preflight results and provider checks for foreign and absent connections.                             |
| Require fresh confirmation for changed authorization | untested | Compare changed authorization with a publication that keeps the same requirements.                            |
| Preserve the working grant on failed reauthorization | untested | Check the connection identity, grant and status across failure and subsequent success.                        |
| Reject an unusable replacement key                   | untested | Verify both validation outcomes and the unchanged saved connection.                                           |
