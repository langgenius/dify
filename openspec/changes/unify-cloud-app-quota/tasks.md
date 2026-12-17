## Implementation

- [x] Add additive App/Agent usage counting.
- [x] Replace the separate Agent quota field with `AgentStatus.DISABLED`. Preserve the Roster name reservation and distinguish non-archived lookups from availability checks.
- [x] Verify disable, restore and archive from both non-archived states, including retries, concurrent archive/restore, edit timestamps and Agent App deletion. Update API enum contracts and Billing fixtures.
- [x] Add the two resource counts in Billing and invalidate cached usage for Agent changes.
- [x] Check actual growth at import, creation and Roster persistence boundaries.
- [x] Verify exhausted, unlimited, idempotent and concurrent admissions with targeted tests.
