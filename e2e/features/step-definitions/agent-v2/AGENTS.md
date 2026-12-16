# Agent V2 step definitions

This file scopes Cucumber step definitions for Agent v2. Feature scenarios, tags, fixtures, and runtime contracts live in [`features/agent-v2/AGENTS.md`](../../agent-v2/AGENTS.md). Package-wide runner, locator, lifecycle, and cleanup rules live in [`e2e/AGENTS.md`](../../../AGENTS.md).

## Step organization

Keep steps grouped by Agent product capability, such as configuration, Build draft, resource configuration, lifecycle, Access Point, and runtime behavior. Group by the domain action that owns the wording instead of mechanically pairing a step file with each feature file. Fixture-resolution steps should remain separate from behavior steps because they validate environment readiness rather than perform a user journey.

Cucumber step definitions are globally registered. Do not duplicate step text across files.
