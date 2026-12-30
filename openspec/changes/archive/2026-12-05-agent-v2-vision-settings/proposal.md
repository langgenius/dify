# Proposal

## Why

Agent V2 image uploads currently give authors no indication of the configured model's vision support and no way to choose image resolution in Chat Features. This leaves incompatible settings undetected during configuration (#41125).

## What Changes

Show a vision advisory for known text-only models and expose high/low image resolution for vision-capable models. Preserve generic file uploads, existing attachment options, editable drafts and read-only snapshots. Missing model metadata must not be presented as confirmed incompatibility.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `openspec/specs/agent-v2-authoring/spec.md`: model-aware image configuration in Chat Features.

## Impact

Frontend configuration only; no runtime, upload transport, model execution or saved-schema changes. Existing configurations retain their image detail and attachment settings. Other app editors retain their existing controls.
