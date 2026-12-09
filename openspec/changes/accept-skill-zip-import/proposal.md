# Proposal

## Why

External skill registries distribute versioned ZIP packages. A workspace editor can already stage a ZIP as a folder transfer and then pass its ID to `import.skill`. A direct upload lets integrations that already hold the ZIP create or update a draft in one request.

## What Changes

- Accept a skill ZIP as an alternative to the existing folder input on `import.skill`.
- Validate the ZIP under the skill import limits and return the existing draft response.
- Preserve the separate publication operation and support the same optional optimistic check on overwrite.
- External registry configuration, upstream provenance, synchronization, and app version selection are outside this change.

## Capabilities

### Modified Capabilities

- `openapi-endpoint-design` describes the alternate `import.skill` input and its validation.

## Impact

The change adds an input option to the existing operation. Current folder requests and their permission and publication flows continue to work.
