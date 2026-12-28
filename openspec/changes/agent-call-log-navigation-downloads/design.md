# Design

## Workflow log navigation

Use a dedicated discovery read under the retained Workflow log. Scope it to the admitted workspace, application, and run. Return the persisted node execution identifier used by the existing Call log, including when a runtime node identifier differs. Keep this response limited to navigation fields and include only executions with direct Calls. Authorization for full Workflow execution details stays with the existing reader.

## Attachment links

Add a same-origin download address to the Console representation of a delivered file. Keep the existing stable file reference for clients that already use it. Generate each address from the verified log origin and its Call and file association so the client can follow it without decoding a reference. Draft Last Run uses the admitted draft node execution for this check. These addresses go through the existing attachment handling and file ownership checks. The address carries identity and supplies no additional access.

## Verification

Use isolated dev run logs to compare the log-only reader with a reader who can open the full Workflow. Inspect persisted node IDs and open the corresponding Call history. Use actual delivered files to verify the returned addresses, attachment bytes, source scope, and denial for a log reader without file access.
