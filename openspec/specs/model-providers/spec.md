# Model Providers and Model Catalog

## Purpose

Define the observable behavior of workspace model provider discovery, routing between system-hosted and custom credentials, Cloud hosted quota selection, model catalog construction and status resolution, model enablement, capability and parameter-rule discovery, workspace default model selection, and runtime model resolution in Dify. Credential lifecycle, masking, and Enterprise credential policy enforcement are owned by [Credential Management](../credential-management/spec.md); plugin installation and uninstall cleanup are owned by [Plugin Management](../plugin-management/spec.md); load balancing, cooldown failover, and hosted quota settlement are owned by [Model Load Balancing](../model-load-balancing/spec.md). Note: a few current quirks are documented as observed and tracked separately—provider-filtered model listing compares the supplied provider string directly without legacy-name normalization (so legacy short names, unknown IDs, and malformed IDs currently return an empty list instead of resolving or failing); default-model validation checks whether the model name is active anywhere in the workspace rather than specifically on the chosen provider; preferred-provider switching reports success even when refused or unchanged; and unrestricted hosted quota buckets do not mark models `quota-exceeded` when exhausted. Provider names in examples are synthetic unless illustrating built-in legacy aliases.

## Requirements

### Requirement: Discover installed model providers and normalize identity

A workspace's model provider catalog SHALL be assembled from installed model plugins filtered by deployment include/exclude rules. Providers SHALL use canonical `<organization>/<plugin>/<provider>` identifiers, while bare lowercase built-in Langgenius names SHALL normalize to `langgenius/<name>/<name>` (with `google` mapping to `langgenius/gemini/google`) and remain accepted in provider lookups. Empty or malformed identifiers SHALL be rejected.

#### Scenario: Legacy built-in provider name resolves alongside canonical identifier

- **GIVEN** a workspace with the Langgenius `openai` and `gemini` model plugins installed
- **WHEN** a member looks up provider details or resolves a runtime model using `openai` or `google`, or using `langgenius/openai/openai` or `langgenius/gemini/google`
- **THEN** both forms resolve to the same provider configuration

#### Scenario: Malformed or unknown provider identifier is rejected

- **GIVEN** a workspace with installed model plugins
- **WHEN** a member requests a provider using an empty identifier, a malformed identifier, or a provider that is not installed or is excluded by deployment configuration
- **THEN** the request fails as invalid or not found

### Requirement: Present full provider details and lightweight summaries

Full provider listings SHALL support filtering by model type (`llm`, `text-embedding`, `rerank`, `speech2text`, `moderation`, `tts`) and return metadata, configuration methods (`predefined-model`, `customizable-model`), credential schemas, preferred route, and custom/system status without decrypted custom-model secrets. Lightweight summaries SHALL skip secret decryption and live credit checks. Icons SHALL serve `icon_small` and `icon_small_dark` in `zh_hans` or English.

#### Scenario: Full provider listing filters by model type without exposing secrets

- **GIVEN** a workspace with provider `acme` supporting `llm` and `rerank`, and provider `beta` supporting only `tts`, each with saved custom credentials
- **WHEN** a member lists providers filtered to `llm`
- **THEN** only `acme` is returned, its custom configuration is reported as active, and decrypted credential secret payloads are omitted

#### Scenario: Lightweight summary reflects hosting eligibility without checking live credit balance

- **GIVEN** a Cloud workspace with a verified Marketplace provider whose hosted quota pool is enabled for the workspace plan but currently has zero remaining credits
- **WHEN** a member requests the lightweight provider summary list
- **THEN** the provider's hosted configuration is still summarized as enabled without performing a live credit-balance query

#### Scenario: Remote-debug plugin binding shadows an installed model plugin in summaries

- **GIVEN** a workspace that has both an installed model plugin and an active remote-debug binding for the same provider
- **WHEN** a member requests the lightweight provider summary list
- **THEN** the summary reflects the remote-debug plugin binding metadata

### Requirement: Determine preferred provider route and effective fallback

Each provider SHALL track a preference and an effective catalog route. Without a saved preference, prefer Cloud hosting if enabled, then configured custom models or credentials, then enabled hosting, else `custom`. A `system` preference SHALL use `custom` when hosting is disabled, no buckets exist, or all buckets are invalid and custom configuration exists. An unconfigured `custom` preference SHALL use `system` only with enabled hosting and a valid bucket.

#### Scenario: Exhausted hosted quota falls back to custom only when custom configuration exists

- **GIVEN** a Cloud provider that prefers `system` and whose only hosted bucket is exhausted
- **WHEN** the workspace loads the catalog
- **THEN** the effective route is `custom` if the provider has custom credentials or a custom model, and `system` otherwise

#### Scenario: A valid free bucket keeps the catalog on system when paid credits run out

- **GIVEN** a Cloud provider that prefers `system`, with custom credentials, an exhausted `paid` bucket and a valid `free` bucket
- **WHEN** the workspace loads the catalog
- **THEN** the effective route stays `system` and the selected bucket remains `paid`
- **AND** any fallback after a credit reservation fails applies only to that invocation, as specified in [Model Load Balancing](../model-load-balancing/spec.md)

#### Scenario: Preferred custom falls back to system only when unconfigured

- **GIVEN** a Cloud workspace where provider `acme` has valid hosted quota and prefers `custom`
- **WHEN** `acme` has no custom credentials or custom models versus when it has custom credentials
- **THEN** when unconfigured the effective route falls back to `system`, whereas when configured the effective route remains `custom`

#### Scenario: Switching preference to system is ignored when hosting is unavailable

- **GIVEN** a self-hosted workspace (or a Cloud provider without enabled system hosting) where provider `acme` prefers `custom`
- **WHEN** a permitted member requests switching `acme` to `system`
- **THEN** the stored preference does not switch to `system`

### Requirement: Resolve Cloud system hosting and quota buckets

System-hosted configuration SHALL exist only on Cloud for verified Marketplace plugins enabled for hosting. Quotas SHALL support `trial` (Sandbox), `paid` (paid plans), and third-party `free` buckets measured in `times`, `tokens`, or `credits` (`-1` means unlimited). Each provider SHALL select the plan's matching hosted bucket when offered, or an offered `free` bucket if the workspace has a free-quota record; exhausted buckets SHALL NOT borrow from other buckets.

#### Scenario: Community and Enterprise deployments do not expose Cloud system hosting

- **GIVEN** a Community or Enterprise deployment
- **WHEN** a workspace loads its model provider catalog
- **THEN** no provider has system hosting enabled and all providers operate on the `custom` route

#### Scenario: Selected hosted bucket does not borrow from another bucket when exhausted

- **GIVEN** a Cloud workspace on a paid plan whose `paid` credit pool is exhausted for provider `acme`, while `acme` also defines a `trial` bucket
- **WHEN** the workspace evaluates `acme`'s hosted quota
- **THEN** the `paid` bucket remains selected and exhausted rather than borrowing from `trial`

#### Scenario: Zero-cost hosted models remain discoverable after automatic fallback to custom

- **GIVEN** a Cloud provider `acme` that prefers `system`, has exhausted all its hosted buckets, has fallen back to `custom` credentials, and offers an enabled zero-cost hosted model
- **WHEN** a member lists all models for `acme`
- **THEN** the zero-cost hosted model is merged into the catalog alongside the custom-route models

### Requirement: Build the model catalog and compute model statuses

A provider's catalog SHALL build hosted models on `system` and predefined plus user-added models on `custom`, deduplicated by `(model, model_type, origin)` and ordered by model type and provider position. Workspace-wide active listings SHALL include only `active`, non-deprecated models. Each model SHALL report `active`, `no-configure`, `quota-exceeded`, `no-permission`, `disabled`, or `credential-removed`; custom models whose dynamic schema lookup fails SHALL be omitted.

#### Scenario: Predefined custom-route model transitions across configuration and disablement

- **GIVEN** provider `acme` on the `custom` route with predefined model `acme-chat`
- **WHEN** `acme` has no provider credentials, then receives valid provider credentials, and then `acme-chat` is disabled
- **THEN** `acme-chat` reports `no-configure`, then `active`, and then `disabled`

#### Scenario: Custom model reports credential-removed when its active credential is deleted while others remain

- **GIVEN** customizable model `acme-custom` with two saved model credentials where one is active
- **WHEN** the active credential is deleted
- **THEN** `acme-custom` remains in the catalog with status `credential-removed`
- **AND** deleting the last remaining credential removes the custom model entry from the catalog

#### Scenario: Deleting a custom model entry leaves orphaned credentials available to re-add

- **GIVEN** a customizable model with saved model credentials
- **WHEN** a member deletes the custom model from the model list without deleting its credentials
- **THEN** the model disappears from active catalog listings while its credentials remain available to be re-added

#### Scenario: Workspace-wide active model listing excludes disabled and deprecated models

- **GIVEN** a workspace with an active LLM, a disabled LLM, and an active deprecated LLM
- **WHEN** a member lists available models for `llm`
- **THEN** only the active non-deprecated LLM is returned

#### Scenario: Restrictive hosted allowlist sets no-permission over disabled and exempts zero-cost models

- **GIVEN** a Cloud provider on the `system` route whose selected hosted bucket is exhausted and restricts access to `model-paid` (non-zero cost) and `model-free` (zero cost), while `model-enterprise` is unlisted and also marked disabled in workspace settings
- **WHEN** the workspace lists models for that provider
- **THEN** `model-enterprise` has status `no-permission` (overriding `disabled`), `model-paid` has status `quota-exceeded`, and `model-free` remains `active`

### Requirement: Enable and disable workspace models

A workspace SHALL be able to enable or disable any `(provider, model, model_type)` entry independently of its credentials. Disabling a model SHALL exclude it from active listings and automatic default discovery and SHALL block runtime credential resolution for that model. Disabling or deleting a model SHALL NOT automatically clear or rewrite an existing workspace default-model selection.

#### Scenario: Disabling a model removes it from active listings and blocks runtime use

- **GIVEN** an active model `acme-chat`
- **WHEN** a permitted member disables `acme-chat`
- **THEN** `acme-chat` disappears from active model listings and runtime invocations targeting `acme-chat` fail as disabled
- **AND** re-enabling `acme-chat` restores it to active listings and runtime use

### Requirement: Expose model capabilities and LLM parameter rules

Model schemas SHALL expose capability flags (`tool-call`, `multi-tool-call`, `agent-thought`, `vision`, `stream-tool-call`, `document`, `video`, `audio`, `structured-output`, `polling`), properties, pricing, deprecation, and origin. Multimodal support SHALL require declared feature flags; structured-output SHALL use feature flags or infer support from `json_schema` on legacy schemas. LLM parameter-rule discovery SHALL return active-route rules, or an empty list if unconfigured.

#### Scenario: Parameter-rule discovery returns empty list when model is unconfigured

- **GIVEN** an LLM on provider `acme` with no usable credentials on the active route
- **WHEN** a member queries parameter rules for that model
- **THEN** an empty rule list is returned without error

#### Scenario: Legacy schema without feature flags infers structured-output support from json_schema rule

- **GIVEN** an LLM schema that omits `features` but declares a `json_schema` parameter rule
- **WHEN** callers evaluate its capabilities
- **THEN** multimodal features are treated as unsupported (text-only) while structured-output is treated as supported

### Requirement: Manage workspace default models per model type

A workspace SHALL store at most one default `(provider, model)` per model type (`llm`, `text-embedding`, `rerank`, `speech2text`, `moderation`, `tts`). Reads SHALL return only the saved selection without auto-selecting a fallback, using placeholder provider metadata if the plugin schema is unavailable. Batch updates SHALL validate all non-null entries, atomically replace defaults, and clear omitted or null types. Onboarding SHALL set the first active LLM only if unset.

#### Scenario: Batch default update atomically replaces and clears defaults

- **GIVEN** a workspace with saved defaults for `llm` and `text-embedding`
- **WHEN** a permitted member submits a batch update setting a valid `llm` default and passing `null` (or omitting) `text-embedding`
- **THEN** the `llm` default is updated and the `text-embedding` default is cleared in a single transaction

#### Scenario: Invalid default update rejects the whole batch without partial writes

- **GIVEN** a workspace with an existing `llm` default
- **WHEN** a permitted member submits a batch update containing one valid `llm` entry and one entry with an unknown provider or inactive model name
- **THEN** the entire batch is rejected and the previously saved defaults remain unchanged

#### Scenario: Onboarding default LLM initialization is idempotent

- **GIVEN** a workspace with no saved default `llm` and at least one active LLM
- **WHEN** onboarding initialization runs once or concurrently
- **THEN** the first active LLM is persisted as the default `llm` and subsequent runs leave an existing default unchanged

### Requirement: Resolve model instances strictly at runtime

Runtime resolution SHALL resolve an explicit `(provider, model, model_type)` or the saved default without falling back to an arbitrary active model. Requiring custom credentials SHALL force `custom` without falling back to hosting. System-route resolution SHALL reject models outside the quota allowlist before reading credentials. Disabled models and absent credentials SHALL fail before invocation; an empty credential map after removing an active provider credential passes through to invocation.

#### Scenario: Runtime default resolution fails when no default is configured

- **GIVEN** a workspace with active LLMs in its catalog but no saved default `llm`
- **WHEN** runtime execution requests the default `llm` model instance
- **THEN** resolution fails indicating no default model is configured rather than auto-selecting an active model

#### Scenario: Runtime default resolution fails when the saved default model is disabled

- **GIVEN** a workspace whose saved default `llm` was subsequently disabled
- **WHEN** runtime execution requests the default `llm` model instance
- **THEN** resolution fails indicating the model is disabled

#### Scenario: Custom-required resolution does not fall back to system hosting

- **GIVEN** a Cloud workspace where provider `acme` has valid system hosting but no custom credentials
- **WHEN** runtime execution requests an `acme` model with custom credentials required
- **THEN** resolution fails as uninitialized instead of using system hosting

#### Scenario: System-route resolution rejects models outside the quota allowlist

- **GIVEN** a Cloud workspace where provider `acme` is on the `system` route with a restrictive allowlist that omits `acme-pro`
- **WHEN** runtime execution requests `acme-pro`
- **THEN** resolution fails before attempting invocation

#### Scenario: Provider with a removed active credential yields empty credentials at runtime

- **GIVEN** a custom-route provider whose active credential was deleted while another stored credential remains unselected
- **WHEN** runtime execution resolves a predefined model for that provider
- **THEN** resolution succeeds with an empty credential map and delegates failure handling to provider invocation

### Requirement: Gate provider and model operations by role or Enterprise RBAC

Authenticated workspace members SHALL be allowed to read provider listings, summaries, credits, model lists, active models, defaults, and parameter rules. When RBAC is disabled, updating defaults, managing custom models, toggling model enablement, and switching preferred provider type SHALL require `owner` or `admin`. When RBAC is enabled, those checks SHALL be replaced by `plugin_model_config` (defaults, custom models, enablement) and `credential_use` (preferred provider switching).

#### Scenario: Non-admin workspace member can inspect catalog but cannot modify defaults or model status

- **GIVEN** RBAC is disabled and a user holds a normal or editor workspace role
- **WHEN** the member lists providers, active models, defaults, or parameter rules
- **THEN** the read requests succeed
- **AND** attempting to update default models, disable a model, or switch preferred provider type fails as forbidden

#### Scenario: EE - RBAC permissions govern model configuration and preferred provider switching

- **GIVEN** an Enterprise deployment with RBAC enabled
- **WHEN** a non-admin member granted `plugin_model_config` updates default models or disables a model, or a member granted `credential_use` switches preferred provider type
- **THEN** the permitted operations succeed, while operations lacking the corresponding RBAC permission fail as forbidden
