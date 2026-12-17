## Decisions

Dify and Billing each count ordinary Apps and non-archived Roster Agents other than External A2A Agents directly, then add the two counts. Dify writers evaluate this sum plus the requested growth under a tenant row lock before committing. Billing supplies the entitlement outside that lock. Bulk package planning checks positive growth before materializing resources; each committed child is independently admitted.

## Status transitions

Use the existing status field on the counted resource. Ordinary Apps use `normal` and `disabled`. Roster Agents use `active`, `disabled` and `archived` in `agents.status`; do not add `agents.quota_status` or mirror transitions onto a backing App. Workflow-only Agents do not enter the quota-disabled state.

| Operation                      | Ordinary App             | Roster Agent               | Change in slots |
| ------------------------------ | ------------------------ | -------------------------- | --------------- |
| Create                         | absent → normal          | absent → active            | +1              |
| Disable for quota              | normal → disabled        | active → disabled          | 0               |
| Restore from quota disablement | disabled → normal        | disabled → active          | 0               |
| Delete App or archive Agent    | normal/disabled → absent | active/disabled → archived | -1              |

Repeated disable, restore or archive operations do not consume or release additional slots. Archival supersedes disablement: a quota restore must never revive an archived Agent, even if it races with archive. Use source-state predicates on updates. Keep the Agent's normal archive bookkeeping on the archive path only. A quota transition must preserve publication, External Agent enablement, bindings, RBAC, settings and edit timestamps.

## Compatibility and rollout

- A disabled Roster Agent still owns its name. Migrate the existing generated unique-name rule, which currently applies to `active` only, before allowing disabled writes. No quota counter or view is needed. Schedule the generated-column and unique-constraint change for its table-lock and index-rebuild cost. If a development database has already applied the earlier, unpublished version of this revision, downgrade it with that version before applying the replacement.
- Distinguish non-archived identity lookups (including list, binding resolution and cleanup) from checks that specifically require availability. Do not let an existing `active` filter make a disabled Agent look deleted or cause its backing Agent to be recreated. Runtime and Console restrictions belong to SNP-1306.
- Deploy schema and readers (including API enum consumers) before permitting any writer to persist `disabled`. SNP-1304 itself does not automatically transition existing resources. CDC must capture tenant-owned Agent updates, including archival. Before rolling back to readers that do not recognize `disabled`, stop disabled writes and reconcile disabled rows explicitly; the migration does not silently reactivate resources.
