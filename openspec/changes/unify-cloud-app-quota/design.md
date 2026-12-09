## Decisions

Dify and Billing each count ordinary Apps and non-archived Roster Agents directly, then add the two counts. Dify writers evaluate this sum plus the requested growth under a tenant row lock before committing. Billing supplies the entitlement outside that lock. Bulk package planning checks positive growth before materializing resources; each committed child is independently admitted.

App status and Agent quota status are independent of Agent lifecycle and publication. Deploy the additive migration before Billing and API readers. Do not write disabled states during rollout. CDC must capture tenant-owned Agent changes including archive updates.
