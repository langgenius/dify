# Model Load Balancing and Runtime Failover

## Purpose

Define the observable behavior of per-model credential load balancing, entitlement gating, round-robin credential selection, error-driven cooldown and in-invocation failover, hosted quota reservation and settlement, hosted-credit-to-custom fallback, and runtime error normalization in Dify. Provider discovery, model catalog statuses, and default model selection are owned by [Model Providers and Model Catalog](../model-providers/spec.md); credential lifecycle, masking, deletion cascades, and Enterprise credential policy rules are owned by [Credential Management](../credential-management/spec.md). Note: several current code-alignment gaps are documented as observed and tracked separately—load-balancing writes do not enforce the feature entitlement (gating happens at runtime loading); replacement updates query all credential sources for a `(provider, model, model_type)` so omitting rows from another source deletes them; updating an existing entry with a new saved credential reference changes its display name without rebinding its stored credentials unless inline credentials are also submitted; saving inline load-balancing credentials skips remote provider validation; and dedicated load-balancing credential validation checks legacy privileged roles rather than Enterprise RBAC. Provider and credential names in examples are synthetic.

## Requirements

### Requirement: Gate runtime load balancing by deployment or Cloud plan entitlement

Runtime load balancing SHALL be active only when the workspace is entitled: Cloud deployments SHALL follow the workspace subscription's load-balancing entitlement, and self-hosted or Enterprise deployments SHALL follow the deployment's load-balancing flag. Temporary Cloud billing lookup failures SHALL NOT be cached as denied, whereas resolved boolean entitlements SHALL be cached briefly. Unentitled workspaces SHALL ignore stored load-balancing entries at runtime.

#### Scenario: Unentitled workspace ignores stored load-balancing entries at runtime

- **GIVEN** a workspace whose deployment flag or Cloud plan does not entitle model load balancing, even if load-balancing entries exist in storage
- **WHEN** a model is invoked on the `custom` route
- **THEN** load balancing is not activated and invocation uses the single active credential

#### Scenario: Temporary Cloud billing unavailability is not cached as permanently denied

- **GIVEN** a Cloud workspace whose billing entitlement lookup temporarily fails
- **WHEN** billing recovers on a subsequent catalog load
- **THEN** the workspace immediately resolves its real load-balancing entitlement without waiting for a negative cache to expire

### Requirement: Configure per-model load balancing entries and enablement

Load balancing SHALL be configured per `(provider, model, model_type)` and enabling it SHALL require more than one stored entry. Entries SHALL support an auto-created inherited provider entry (`__inherit__`, forbidden for new user entries), saved-credential references (inheriting updates and deletion cascades), or inline credentials protected at rest. Updates SHALL replace the list, rejecting unknown IDs, deleting omitted entries, and preserving omitted secrets on existing entries.

#### Scenario: Enabling load balancing with fewer than two entries is rejected

- **GIVEN** a model with zero or one stored load-balancing entry
- **WHEN** a permitted member attempts to enable load balancing for that model
- **THEN** the request is rejected because more than one load-balancing entry is required

#### Scenario: Reserved inherit name is rejected for user-created entries

- **GIVEN** a model with provider-level custom configuration
- **WHEN** a permitted member reads its load-balancing entries, and then attempts to create a new custom entry named `__inherit__`
- **THEN** the read surfaces the `__inherit__` entry automatically, while creating a new entry with the reserved name `__inherit__` is rejected

#### Scenario: Replacement update deletes omitted entries and preserves unmodified secrets

- **GIVEN** a model with load-balancing entries `key-a` and `key-b`
- **WHEN** a permitted member submits an update containing only `key-a` with its enabled flag changed and credentials omitted
- **THEN** `key-b` is deleted and `key-a` keeps its previously stored credentials with the updated enabled state

#### Scenario: Updating a referenced source credential propagates to load-balancing entries

- **GIVEN** a load-balancing entry created from saved provider credential `prod-1`
- **WHEN** `prod-1` is updated with rotated credentials
- **THEN** the referencing load-balancing entry reflects the updated credentials

### Requirement: Activate load balancing only on custom routes with multiple assembled entries

Runtime load balancing SHALL activate only when the workspace is entitled, the effective route is `custom`, load balancing is enabled for the model, and more than one enabled, readable entry is assembled. System-hosted routes SHALL NEVER use tenant load-balancing entries. Disabled or unreadable entries SHALL be excluded during assembly; if an assembled `__inherit__` entry lacks provider-level managed credentials, it SHALL be dropped at execution time even if only one entry remains.

#### Scenario: System-hosted route bypasses tenant load-balancing entries

- **GIVEN** a Cloud workspace with load-balancing entries configured for model `acme-chat` whose effective route is `system`
- **WHEN** `acme-chat` is invoked
- **THEN** the invocation runs on the hosted system route and does not use the tenant's load-balancing entries

#### Scenario: Disabling entries down to one deactivates runtime load balancing

- **GIVEN** a model with load balancing enabled and two entries where one entry is disabled
- **WHEN** the model is invoked on the `custom` route
- **THEN** runtime load balancing does not activate and invocation uses the model's standard active credential

#### Scenario: Inherit entry without provider-level credentials is dropped at execution time

- **GIVEN** a custom-model-only provider with load balancing enabled using `__inherit__` and one custom entry `key-a`, and no provider-level credential
- **WHEN** the model is invoked on the `custom` route
- **THEN** `__inherit__` is dropped from the runtime pool and execution proceeds using `key-a`

### Requirement: Select credentials round-robin and fail over on cooldown-eligible errors

Active load balancing SHALL select credentials round-robin across processes for all model invocation types, skipping entries in cooldown or failing Enterprise credential policy. Within an invocation, rate-limit errors (60s cooldown), authorization or connection errors (10s cooldown), and Enterprise fallback policy denials (60s cooldown) SHALL fail over to the next entry. Bad-request, server-unavailable, quota, generic, and mid-stream errors SHALL fail immediately without cooldown or failover.

#### Scenario: Round-robin distributes requests across healthy entries

- **GIVEN** a custom-route model with three enabled, healthy load-balancing entries `A`, `B`, and `C`
- **WHEN** three consecutive invocations run
- **THEN** each invocation selects the next entry in round-robin order

#### Scenario: Rate-limit error cools down the entry for 60 seconds and fails over

- **GIVEN** a model with load-balancing entries `A` and `B` where `A` returns a rate-limit error and `B` succeeds
- **WHEN** the model is invoked and selects `A` first
- **THEN** `A` is placed in cooldown for 60 seconds, the same invocation automatically retries with `B` and succeeds, and subsequent invocations skip `A` until its cooldown expires

#### Scenario: Authorization or connection error cools down for 10 seconds and fails over

- **GIVEN** a model with load-balancing entries `A` and `B` where `A` fails with an authorization or connection error and `B` succeeds
- **WHEN** the model is invoked and selects `A` first
- **THEN** `A` is placed in cooldown for 10 seconds and the invocation succeeds via `B`

#### Scenario: Bad-request or server-unavailable error fails immediately without failover

- **GIVEN** a model with load-balancing entries `A` and `B` where `A` returns a bad-request error or server-unavailable error
- **WHEN** the model is invoked and selects `A` first
- **THEN** the error is raised immediately without placing `A` in cooldown and without trying `B`

#### Scenario: All entries exhausted surfaces uninitialized or the last failover error

- **GIVEN** a model whose load-balancing entries are all already in cooldown, versus a model where every entry fails with a rate-limit error during the invocation
- **WHEN** the model is invoked
- **THEN** all-in-cooldown fails as uninitialized, whereas all-failing-in-flight surfaces the last cooldown-eligible invocation error

#### Scenario: Mid-stream provider error does not trigger load-balancing failover

- **GIVEN** a streaming LLM invocation that already began yielding chunks from load-balancing entry `A`
- **WHEN** entry `A` raises a rate-limit or connection error mid-stream
- **THEN** the error propagates to the caller without placing `A` in cooldown or retrying entry `B`

#### Scenario: EE - Policy-disallowed load-balancing entry is skipped for a permitted entry

- **GIVEN** an Enterprise deployment where load-balancing entry `A` violates the Enterprise credential policy and entry `B` is permitted
- **WHEN** the model is invoked
- **THEN** entry `A` is skipped and the invocation executes using entry `B`, or fails if no permitted entry remains

### Requirement: Reserve, settle, and release hosted quotas during invocation

Custom-route invocations SHALL incur no hosted quota charge. On Cloud `system` routes, zero-cost models and unlimited quotas (`-1`) SHALL execute without deduction; metered `trial`/`paid` credit pools SHALL reserve fixed-cost credits (or 1 unit for `times`) before invocation, commit on success, release on failure, and reject token-based pools; `free` quotas SHALL settle post-invocation (buffering streams until terminal usage is committed) and fail if the full charge cannot be deducted.

#### Scenario: Failed hosted invocation releases its credit reservation

- **GIVEN** a Cloud workspace invoking a metered hosted model on the `system` route
- **WHEN** credits are reserved before invocation and the provider call raises an error
- **THEN** the unsettled credit reservation is released so the workspace is not charged for the failed call

#### Scenario: Token-settled free-quota streaming buffers until usage is committed

- **GIVEN** a Cloud workspace invoking a streaming LLM under a token-metered `free` quota bucket
- **WHEN** the provider streams response chunks
- **THEN** chunks are buffered until terminal usage is settled against the `free` quota, and if deduction exceeds the remaining limit, quota exceeded is raised

### Requirement: Fall back from exhausted Cloud hosted credits to custom credentials

When a Cloud invocation on a `trial` or `paid` hosted `system` route fails before provider execution with definitive insufficient hosted credits, the runtime SHALL fall back to the `custom` route for the same model if it is active and yields custom credentials, applying custom load balancing when configured. Otherwise, or for non-credit failures, the original error SHALL propagate without fallback.

#### Scenario: Pre-invocation insufficient hosted credits falls back to active custom configuration

- **GIVEN** a Cloud workspace whose `system` trial or paid credit pool has insufficient credits for model `acme-chat`, while `acme-chat` is also active with valid custom credentials (with or without load balancing)
- **WHEN** an app invokes `acme-chat`
- **THEN** the invocation transparently falls back to the `custom` route (including custom load balancing if enabled) and succeeds

#### Scenario: Insufficient hosted credits propagates when no active custom configuration exists

- **GIVEN** a Cloud workspace whose `system` credit pool has insufficient credits for model `acme-chat`, and `acme` has no active custom configuration for `acme-chat`
- **WHEN** an app invokes `acme-chat`
- **THEN** the hosted credit exhaustion error propagates to the caller

### Requirement: Normalize runtime invocation errors and gate load-balancing administration

Provider and plugin runtime failures SHALL be normalized into connection, server-unavailable, rate-limit, authorization, bad-request, and generic invocation errors. Saving a model's load-balancing configuration SHALL require `owner` or `admin` when Enterprise RBAC is disabled, and `plugin_model_config` when RBAC is enabled. Dedicated load-balancing credential validation SHALL require a privileged workspace role (`owner` or `admin`).

#### Scenario: Non-admin member cannot save or validate load-balancing configurations

- **GIVEN** RBAC is disabled and a user holds a normal or editor workspace role
- **WHEN** the member attempts to save load-balancing entries or validate a load-balancing credential
- **THEN** the request fails as forbidden and stored configurations remain unchanged

#### Scenario: EE - RBAC plugin_model_config governs saving load-balancing configurations

- **GIVEN** an Enterprise deployment with RBAC enabled
- **WHEN** a member granted `plugin_model_config` updates a model's load-balancing configuration versus a member lacking `plugin_model_config`
- **THEN** the granted member's update succeeds while the unpermitted member's request fails as forbidden
