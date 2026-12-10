Billing compares actual Apps limits while serializing changes to the subscription. A qualifying paid downgrade travels with the existing invoice fulfillment snapshot; terminal webhooks and expiry scans use their existing revocation paths. These callers propagate errors and do not mark fulfillment complete if Dify is unavailable.

Billing locks the workspace in Dify's primary database, ranks only available resources, and updates only excess statuses in a single transaction. Repeating this operation on a selection that already fits changes nothing. It writes no transition history or adjustment deadline. Confirmation, restoration and deletion backfill must take the same workspace lock.

Creation continues to use the existing Apps quota check. The downgrade operates on resources visible to its retention query; it does not change admission for in-flight creates.
