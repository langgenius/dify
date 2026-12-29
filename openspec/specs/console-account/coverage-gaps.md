# Coverage gaps: console-account

These scenarios have no linked test in this repository. The notes identify the missing assertions.

| Scenario                                             | Status   | Note                                                                                 |
| ---------------------------------------------------- | -------- | ------------------------------------------------------------------------------------ |
| A password check belongs to one session              | untested | Use separate browser sessions and verify the status after a rejected attempt.        |
| Two administrators race to initialize                | untested | Race two submissions and inspect both account and workspace counts.                  |
| Return after installation                            | untested | Reload the page in a fresh session and repeat submission.                            |
| An existing workspace prevents bootstrapping         | untested | Check the refusal against an installation with only workspace state.                 |
| Registration is closed                               | untested | Compare challenge responses and subsequent admission for a member and a new address. |
| An expired code cannot sign in                       | untested | Expire the challenge between delivery and submission.                                |
| A banned account cannot sign in                      | untested | Repeat both enabled sign-in methods after a ban.                                     |
| First sign-in through a provider                     | untested | Check the account identifier on two callbacks and count memberships.                 |
| An unrecognized provider identity needs registration | untested | Exercise both registration policies with distinct new identities.                    |
| Replace a forgotten password                         | untested | Check both passwords in clean sessions and replay the reset.                         |
| An email changes during recovery                     | untested | Change the account address between verification and confirmation.                    |
| Stay in a protected editor after renewal             | untested | Expire only the access credential and check the specific editor after renewal.       |
| Complete both checks                                 | untested | Follow both deliveries and read the saved profile.                                   |
| An intermediate proof expires or is reused           | untested | Expire and replay each stage separately.                                             |
| Substitute a different address or account            | untested | Check account and destination substitution independently.                            |
| A code belongs to another member                     | untested | Check for pending work for both accounts.                                            |
| EE - Membership synchronization fails                | untested | Simulate a failed sync and follow the queued request.                                |
| Cloud retains a deletion history                     | untested | Check historical role details separately from active memberships.                    |
