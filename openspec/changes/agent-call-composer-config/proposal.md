# Proposal

## Why

Agent App and Workflow Agent editors need to save the same delegation configuration. An External Agent connection may commit before the Composer returns its response. Retrying that operation must preserve later edits and removals.

## What Changes

- Save typed Call Agent candidates and the optional temporary creation setting in the existing Agent configuration and version history.
- Add candidates independently of the prompt. An editor can also add a candidate by inserting a new Agent reference in the prompt.
- Retain and identify unresolved prompt references when an editor removes a candidate.
- Protect delegation settings when applying Agent Builder edits. Guard managed Composer revisions and recover the original result of a candidate addition.
- Candidate discovery and target details, publish readiness rules, and runtime delegation remain separate capabilities delivered by their own changes.

## Capabilities

### Modified Capabilities

- `agent-v2-composer` gains delegation configuration, editing safeguards, and idempotent candidate addition.

## Impact

Configurations saved before this change read with an empty candidate list and temporary creation disabled. Drafts with delegation edits require a current revision for subsequent Composer changes. Agent and node editing permissions apply to candidate writes.
