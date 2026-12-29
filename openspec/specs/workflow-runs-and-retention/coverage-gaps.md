# Coverage gaps: workflow-runs-and-retention

These assertions still need linked tests. Partial entries identify what the existing tests leave unchecked.

| Scenario | Status | Note |
| --- | --- | --- |
| Members view logs and traces while CSV exports and monthly archives enforce privileged roles and Cloud paid plans | untested | Compare editor, admin and owner privileges for viewing, exporting, downloading and deleting across plans and deployments. |
| EE - Expanding nested Workflow-as-Tool traces requires permission on every source app | untested | Check nested trace expansion with and without source-app permission and verify separate log and monitor grants. |
| Draft debugging runs appear in Console Run History but stay excluded from published Workflow App Logs | untested | Compare draft, published and triggered runs across history and logs, including Chatflow IDs and trigger metadata. |
| Workflow App Log filters combine run UUID or text keywords, inclusive dates, and multi-role caller filters | untested | Exercise exact UUID and keyword matches, inclusive dates, multiple caller roles and invalid bounds. |
| Node traces mask secrets, flag offloaded outputs, expand retry attempts, and project external-agent stops | untested | Check masking in inline and offloaded data, retry ordering, truncation and cancellation projection without changing stored records. |
| Daily workflow statistics group published runs in the viewer's profile timezone and exclude debug runs | untested | Check local-day buckets, distinct callers, tokens and average interactions without debug runs, plus invalid ranges and modes. |
| Workflow Log CSV export limits active tasks, sanitizes spreadsheet formulas, rejects late cancel, and expires after 7 days | untested | Check duplicate tasks, late cancellation, formula escaping, omitted system keys and download expiry after seven days. |
| Free-plan cleanup deletes ended Sandbox runs past 30 days while sparing paused runs and recently downgraded workspaces | untested | Verify the 30-day threshold and exemptions for pauses, recent downgrades and unknown billing status. |
| Paid-plan archiving verifies bundles before live cleanup and preserves paused and Chatflow runs | untested | Check bundle verification before cleanup, preservation of paused and Chatflow runs, archive notices and idempotent restoration. |
| Monthly archive downloads deduplicate ZIP preparation and yield to owner-only permanent deletion | untested | Request concurrent downloads, start deletion and verify that downloads stop and only archived bundles and temporary ZIPs disappear. |
