# External services and contracts

Scope: every boundary where this repository talks to something it does not own or that is
consumed by something else — other services (billing, the plugin daemon, enterprise, knowledge
and agent backends, model providers, MCP servers), the HTTP APIs the backend publishes, and the
generated clients and schemas that describe them.

See [API schemas](../../api/controllers/API_SCHEMA_GUIDE.md),
[API contracts](../../api/README.md#api-contracts),
[billing and SaaS calls](../../api/AGENTS.md#billing-and-saas-calls),
[web package contracts](../../web/AGENTS.md#package-contracts) and
[displaying errors](../../web/docs/toasts.md#errors). DIFY-SEC-08 covers outbound request security.

## Rules

### DIFY-EXT-01 — Reach another service only through a typed, registered operation

**Rule.** A call to another service MUST go through that service's one client module, as a typed
function per operation that is listed in a reviewed registry (an allow-list of operations with
method, path, permission and size limits, or a client generated from the service's OpenAPI
snapshot). A new upstream endpoint is added by registering the operation and regenerating or
extending the client. Code MUST NOT forward a caller-supplied path, method or body to another
service, hand-write a URL or response type outside the client module, or read the service's URL
and secret settings elsewhere. An operation that is declared but not executable fails before any
credential is issued or I/O happens.

**Why.** A raw pass-through lets a console user reach upstream endpoints nobody reviewed, with a
credential minted for them; a hand-written call has no permission mapping, no size limit, no
contract check and breaks silently when the upstream changes.

**Test case.** `uv run --project api --dev python api/dev/generate_billing_client.py --check`
(CI "Check Billing Client Is Generated From Snapshot"); ruff TID251 in `make lint`;
`api/tests/unit_tests/services/knowledge_fs/test_product_operations.py` ›
`test_unregistered_product_operations_fail_closed`;
`api/tests/unit_tests/dev/test_generate_knowledge_fs_contract.py` ›
`test_raw_console_proxy_registry_is_removed`.

### DIFY-EXT-02 — Work on another service's data is one operation there, not a composition here

**Rule.** An action that changes state owned by another service MUST be a single operation that
the owning service executes. The caller MUST NOT implement it as "read from upstream, transform
locally, write back". If the operation does not exist, it is added to the owning service first,
then registered (DIFY-EXT-01) and pinned (DIFY-EXT-05).

**Why.** A composition on the calling side has no transaction with the owner, sees only what the
public API exposes, and silently works for a subset of cases.

**Test case.** `api/tests/unit_tests/controllers/console/knowledge_fs/test_tidy.py` ›
`test_an_action_is_applied_to_the_finding_in_the_path`. Gap: no structural check; a reviewer
rejects a handler that calls more than one client method to perform one user action on another
service's data.

### DIFY-EXT-03 — Relay an upstream refusal as a validated failure with a stable code

**Rule.** When another service refuses or fails, the API passes on only what a public failure
model validates from the response (code, category, action, parameters, reference) with message
text from its own safe-copy table; it MUST NOT build a user-facing message from `str(exc)`, an
upstream diagnostic or a bare status code, and MUST NOT drop the failure object on the way to the
handler. A refusal the user can act on carries its reason as a stable machine-readable code, and
the endpoint declares that outcome. The web maps the codes it knows to translated text
(`describeRequestError` and the `requestErrors` catalogue) and falls back to a generic message
for a code it does not know.

**Why.** Without the object the UI can only say "request rejected" for a reason the user could
have fixed; with raw upstream text, internal detail reaches the browser and English prose appears
in a localised UI. Free text can be neither translated nor tested.

**Test case.** `api/tests/unit_tests/services/knowledge_fs/test_product_remote_http.py` ›
`test_json_remote_replaces_registered_failure_messages_with_safe_bff_copy`;
`api/tests/unit_tests/controllers/console/knowledge_fs/test_resources.py` ›
`test_console_settings_conflict_exposes_documented_failure_details`;
`web/features/new-rag/settings/__tests__/save-error.spec.ts`. Gap: no test fails when a backend
error code documented in the generated contract has no `requestErrors` entry.

### DIFY-EXT-04 — The schema a client sees is derived from the model that validates

**Rule.** Every schema shown to a client — OpenAPI for an endpoint, the input schema of a tool —
MUST be generated from the Pydantic model that validates that input or serialises that output;
hand-written schema dictionaries, new Flask-RESTX `fields.*` models and `@marshal_with` are not
allowed. The set of advertised operations and the set of handlers are the same set. Each handler
carries a one-line docstring that states its effect and precondition (it becomes the operation
description), binary and multipart bodies are documented as such, and a test enumerates the
routes of a controller so a new route cannot ship undescribed or uncovered.

**Why.** Two descriptions of the same arguments drift: the advertised schema promises names and
ranges that validation does not enforce, clients send calls that fail, and a second accepted
spelling goes unnoticed (DIFY-SEC-02). An undocumented operation is used by guessing.

**Test case.** `uv run --project api --dev python api/dev/lint_response_contracts.py
--fail-on-mismatch` (CI "Run Response Contract Linter");
`api/tests/unit_tests/services/knowledge_agent/test_mcp_tool_contract.py` ›
`test_the_advertised_schema_is_the_one_derived_from_the_arguments_model`,
`test_every_advertised_tool_has_a_handler_and_no_handler_is_unadvertised`;
`api/tests/unit_tests/controllers/console/knowledge_fs/test_tidy.py` ›
`test_the_endpoint_table_covers_every_tidy_route`.

### DIFY-EXT-05 — Generated and pinned artefacts change in the same commit as their source, by their generator

**Rule.** A change to a source of generation MUST include the regenerated output in the same
commit, produced by the generator and never edited by hand: request/response models →
`api/openapi/markdown/*.md` and `packages/contracts/generated/**`; an upstream service's contract
→ its pinned snapshot, provenance and lock (exported from a clean, committed upstream checkout,
with the pinned commit named in the message); the billing OpenAPI snapshot → `api/services/billing_client`;
locale files → `web/i18n/resources.generated.d.ts`; `pyproject.toml` → `uv.lock`. Wire field
names keep the upstream spelling and are marked as public names for the naming lint rather than
renamed on one side.

**Why.** Consumers type-check against the generated output: stale output compiles against an API
that no longer exists and fails at runtime, and the drift check fails the pull request after
review is done. CI does not clone the other service, so the pin is the only description of the
boundary it can verify.

**Test case.** `uv lock --project api --check` (CI "Check UV lockfile");
`api/dev/generate_billing_client.py --check`; `api/dev/generate_knowledge_fs_contract.py --check`
(`.github/workflows/knowledge-fs-ci.yml`); `pnpm -C web i18n:check` (CI "Check generated i18n
types"); `.github/workflows/autofix.yml` regenerates the OpenAPI markdown and contracts. Gap: no
blocking job fails when committed `packages/contracts/generated/**` differs from a fresh
generation; autofix pushes the difference instead.

### DIFY-EXT-06 — An optional dependency's outage degrades only its own feature

**Rule.** Failure of a dependency that is not needed for the task at hand (billing, usage
metering, tracing, a marketplace, an optional package that is not installed) MUST NOT fail that
task. The dependent part reports "unavailable" with its own typed error or UI error state and a
retry; the rest of the page or request proceeds. An outage is never recorded as a negative answer
(no entitlement, quota zero, feature off), and conversely is never read as a grant of something
that needs the dependency's confirmation.

**Why.** One slow or failing side service takes down features that do not need it: a user's own
credentials stop working because a metering service is down, or a settings page cannot be opened
because one usage number failed to load.

**Test case.** `api/tests/unit_tests/core/test_provider_manager.py` ›
`test_billing_outage_preserves_custom_credentials_and_disables_hosting`;
`api/tests/unit_tests/services/test_credit_pool_service.py` ›
`test_billing_outage_does_not_permit_an_unreserved_hosted_call`;
`web/app/components/header/account-setting/__tests__/billing-storage-error.browser.spec.tsx` ›
"keeps the billing deep link usable when storage usage fails and retries".

### DIFY-EXT-07 — Outbound calls have a deadline, reuse a pooled client and close what they open

**Rule.** Every outbound call has an explicit timeout, and a group of calls made for one request
shares one deadline; a wait loop stops when its deadline passes. HTTP clients are created once
per process and request class and reused, never per call (DIFY-DATA-14 for what they may not
share). Every response body, stream and fallback connection is closed on all paths — success,
error, cancellation and before switching to a fallback transport.

**Why.** A client built per call pays the TLS setup each time on admission paths; an unclosed
body or a half-open stream leaks a connection until the pool is empty; a loop without a deadline
keeps a worker busy forever.

**Test case.** `api/tests/unit_tests/services/enterprise/test_base.py` ›
`test_concurrent_calls_share_one_client`, `test_error_response_does_not_close_shared_client`;
`api/tests/unit_tests/libs/test_archive_storage.py` ›
`test_get_object_stream_closes_body_when_cancelled`,
`test_download_closes_body_after_incomplete_read`.
