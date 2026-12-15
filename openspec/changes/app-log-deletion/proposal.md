# Proposal

## Why

Application operators need to clear old conversations and workflow runs without disrupting ongoing use. They should be able to select a historical period, preview the scope, and see how much work finished even if a cleanup task stops partway through.

## What Changes

- Add asynchronous cleanup of historical logs still in the live application log store. Support completion, chat, legacy agent chat, chatflow, workflow, and new Agent.
- Only the workspace Owner can view or change the per-application Service API log deletion setting in Console. It defaults to off. On Cloud, enabling and using it requires a paid plan.
- Require explicit filters and a bounded UTC time range. Use the recorded timestamps and activity visible during processing to protect newer messages and active executions.
- Provide preview, submission, progress, cancellation, and task history. Report deleted and skipped conversations or workflow runs separately.
- Delete eligible logs and their directly owned log records in batches. After each successful batch, attempt to reclaim uploads and tool-generated files while protecting active uses, including paused workflows. Preserve the question and answer text of saved annotations.
- Advise Service API users to download files before deletion. Warn that links and images in saved annotations or other completed workflow runs may break.

### Out of Scope

- Certifying personal data erasure or purging every copy. Archived workflow bundles, backups, exports, and independently retained traces have separate lifecycles.
- Freezing application writes, continuously enforcing a retention policy, or guaranteeing that late writes cannot appear after cleanup.
- Deleting user directory entries, application annotations, Agent configuration, host applications' workflow runs, or logs for internal application modes.
- Manual cleanup from Console remains a follow-up. This change includes the Console setting for Service API access.

## Capabilities

### New Capabilities

- `openspec/specs/app-log-deletion/spec.md`

### Modified Capabilities

None.

## Impact

The change is additive. Existing credentials gain no deletion access by default. A migration adds the per-application setting and persistent task history.

Committed deletions cannot be undone through Dify. Statistics derived from live logs can decrease. A completed task means the historical log scan finished. Skipped logs and files that could not be reclaimed may remain.
