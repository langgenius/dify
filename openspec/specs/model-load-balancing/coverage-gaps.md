# Coverage gaps for Model Load Balancing and Runtime Failover

Each row identifies assertions still needed for a scenario in the [specification](spec.md).

| Scenario                                                                             | Status   | Note                                                                                                             |
| ------------------------------------------------------------------------------------ | -------- | ---------------------------------------------------------------------------------------------------------------- |
| Unentitled workspace ignores stored load-balancing entries at runtime                | untested | Confirm a custom invocation uses only its active credential when stored entries exist without entitlement.       |
| Temporary Cloud billing unavailability is not cached as permanently denied           | untested | Retry after a billing outage and check that a successful entitlement lookup takes effect immediately.            |
| Enabling load balancing with a single entry is rejected                              | untested | Submit one stored entry with enablement requested and check that the model stays disabled for load balancing.    |
| Saving a model without a nonempty list leaves load balancing unchanged               | untested | Save empty and omitted lists with opposite enablement flags and compare both entries and flags before and after. |
| Reserved inherit name is rejected for user-created entries                           | untested | Check automatic inheritance on read and reject a user-created entry with the reserved name.                      |
| Replacement update deletes omitted entries and preserves unmodified secrets          | untested | Replace two entries with one, omitting its credentials. Verify deletion and retention of the surviving secret.   |
| Updating a referenced source credential propagates to load-balancing entries         | untested | Rotate the saved credential and verify its new value is used on the next balanced invocation.                    |
| System-hosted route bypasses tenant load-balancing entries                           | untested | Observe the selected credential when a hosted invocation also has tenant entries available.                      |
| Disabling entries down to one deactivates runtime load balancing                     | untested | Disable one of two entries and verify runtime use of the standard credential.                                    |
| Inherit entry without provider-level credentials is dropped at execution time        | untested | Invoke without provider credentials and confirm only the remaining custom entry is used.                         |
| Round-robin distributes requests across healthy entries                              | partial  | Check a complete cycle through three healthy entries with no cooldowns.                                          |
| Rate-limit error cools down the entry for 60 seconds and fails over                  | untested | Check the 60-second cooldown, successful retry and subsequent reuse after expiry.                                |
| Authorization or connection error cools down for 10 seconds and fails over           | untested | Exercise authorization and connection errors separately and verify a 10-second cooldown and retry.               |
| Bad-request or server-unavailable error fails immediately without failover           | untested | Check that both errors surface immediately without a retry or cooldown.                                          |
| All entries exhausted surfaces uninitialized or the last failover error              | untested | Compare an already cooling pool with a pool that exhausts all retries during one call.                           |
| Mid-stream provider error does not trigger load-balancing failover                   | untested | Fail after delivery starts and assert that no other entry is invoked and no cooldown is set.                     |
| EE - Policy-disallowed load-balancing entry is skipped for a permitted entry         | untested | Check selection with one permitted entry and failure when policy disallows all entries.                          |
| Pre-invocation insufficient hosted credits falls back to active custom configuration | partial  | Verify selection through custom load balancing after a denied reservation.                                       |
| Non-admin member cannot save or validate load-balancing configurations               | untested | Check forbidden saves and credential validation for normal and editor roles and compare stored state.            |
| EE - RBAC plugin_model_config governs saving load-balancing configurations           | untested | Grant and revoke `plugin_model_config` and verify save authorization changes accordingly.                        |
