# Coverage gaps for Model Providers and Model Catalog

Each row identifies assertions still needed for a scenario in the [specification](spec.md).

| Scenario | Status | Note |
| --- | --- | --- |
| Legacy built-in provider name resolves alongside canonical identifier | untested | Compare lookups by the OpenAI and Google aliases with both canonical plugin identifiers. |
| Malformed or unknown provider identifier is rejected | untested | Exercise empty, malformed, excluded and uninstalled provider identifiers. |
| Full provider listing filters by model type without exposing secrets | untested | Check model-type filtering and ensure the response omits decrypted provider and model secrets. |
| Lightweight summary reflects hosting eligibility without checking live credit balance | untested | Verify that a plan with zero balance still advertises hosting without a live credit lookup. |
| Remote-debug plugin binding shadows an installed model plugin in summaries | untested | Compare summary metadata for installed and remote-debug bindings of the same provider. |
| A valid free bucket keeps the catalog on system when paid credits run out | partial | Load the catalog with custom credentials and both buckets present. Verify the route stays `system` even after a failed reservation. |
| Preferred custom falls back to system only when unconfigured | untested | Check an unconfigured and a configured custom provider against the same valid hosted quota. |
| Switching preference to system is ignored when hosting is unavailable | untested | Reload the saved preference after requesting `system` for a provider without hosting. |
| Community and Enterprise deployments do not expose Cloud system hosting | untested | Inspect catalog routes on both Community and Enterprise deployments. |
| Selected hosted bucket does not borrow from another bucket when exhausted | partial | Exhaust the paid pool while the provider offers a trial pool and confirm no switch to trial. |
| Zero-cost hosted models remain discoverable after automatic fallback to custom | partial | Check that one listing contains both a zero-cost hosted model and a distinct custom model after fallback. |
| Predefined custom-route model transitions across configuration and disablement | untested | Follow one model through initial setup, credential addition and disablement. |
| Custom model reports credential-removed when its active credential is deleted while others remain | untested | Delete the active credential and then the last remaining credential. Check model status and removal. |
| Deleting a custom model entry leaves orphaned credentials available to re-add | untested | Delete the model only and verify its saved credentials remain selectable when adding it again. |
| Workspace-wide active model listing excludes disabled and deprecated models | untested | List active LLMs with disabled and deprecated models in the same workspace. |
| Restrictive hosted allowlist sets no-permission over disabled and exempts zero-cost models | untested | Check permission precedence and the zero-cost exception in a single exhausted, restricted catalog. |
| Disabling a model removes it from active listings and blocks runtime use | untested | Verify listing and execution after disabling and re-enabling the same model. |
| Parameter-rule discovery returns empty list when model is unconfigured | untested | Query rules on an unconfigured route and verify a successful empty response. |
| Legacy schema without feature flags infers structured-output support from json_schema rule | untested | Check structured output and multimodal support on a legacy schema with only `json_schema`. |
| Batch default update atomically replaces and clears defaults | partial | Exercise explicit null as well as omission when clearing the embedding default. |
| Onboarding default LLM initialization is idempotent | untested | Run onboarding concurrently and verify the first active LLM is saved once and preserved on rerun. |
| Runtime default resolution fails when no default is configured | untested | Attempt default resolution with other active models available and no saved selection. |
| Runtime default resolution fails when the saved default model is disabled | untested | Disable the saved default and check that runtime resolution reports the disabled model. |
| Provider with a removed active credential yields empty credentials at runtime | untested | Resolve a predefined model after deleting the selected credential and inspect the map passed to invocation. |
| Non-admin workspace member can inspect catalog but cannot modify defaults or model status | untested | Check read access and denied writes for both normal and editor roles with RBAC disabled. |
| EE - RBAC permissions govern model configuration and preferred provider switching | untested | Grant `plugin_model_config` and `credential_use` independently and check both allowed and denied operations. |
