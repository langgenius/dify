## Decisions

A Dify-owned SQL view projects ordinary Apps and Roster Agents by tenant, kind and logical ID. Billing reports this projection; writers check it under a tenant row lock before committing growth. Billing supplies the entitlement outside that lock. Bulk package planning checks positive growth before materializing resources; each committed child is independently admitted.

App status and Agent quota status are independent of Agent lifecycle and publication. Deploy the additive migration before Billing and API readers. Do not write disabled states during rollout. CDC must capture tenant-owned Agent changes including archive updates.
