## Why

Cloud workspaces can create Roster Agents independently of their Apps quota. Counting backing Apps instead would omit unbacked Agents and include workflow-local runtime records.

## What Changes

Count each ordinary App and each non-archived, non-external Roster Agent once. Require capacity only for operations that add slots. Keep quota disablement independent from publication and archival. No feature switch, automatic suspension, or runtime access changes.

## Capabilities

### Modified Capabilities

- `agent-v2-lifecycle`: Cloud admission for Roster creation, copy, import and save.

## Impact

Cloud workspaces at their limit can no longer add a non-external Roster Agent. Existing resources are not changed. Billing retains the existing Apps usage/limit response.
