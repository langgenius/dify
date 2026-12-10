## Why

A lower subscription limit currently rejects new resources without disabling existing excess resources. A Stripe delivery is not an entitlement change: scheduling, retries and renewal recovery must not change the retained set.

## What changes

On an effective Cloud downgrade, disable only the excess available Apps and Roster Agents. Repeating fulfillment does not rewrite an in-quota selection or start a new adjustment period. No public API changes, restoration, manual selection, or legacy Team migration in this change.

## Capabilities

- Modified: `openspec/specs/agent-v2-lifecycle/spec.md`.
