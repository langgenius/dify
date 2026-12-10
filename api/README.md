# Dify Backend API

## Setup and Run

[`uv`](https://docs.astral.sh/uv/), Docker Compose, and the Node.js and pnpm versions pinned in the root `package.json` are required. Run the commands below from the repository root, with each long-running service in its own terminal.

### Using scripts (recommended)

1. Run setup for a new checkout (copies env files and installs dependencies). This overwrites `api/.env`, `web/.env.local`, and `docker/middleware.env`; preserve existing configuration before rerunning it.

   ```bash
   ./dev/setup
   ```

1. Review `api/.env`, `web/.env.local`, and `docker/middleware.env` values (see the `SECRET_KEY` note below).

1. Start middleware (PostgreSQL/Redis/Weaviate).

   ```bash
   ./dev/start-docker-compose
   ```

1. Start backend (runs migrations first).

   ```bash
   ./dev/start-api
   ```

1. Start Dify [web](../web) service.

   ```bash
   ./dev/start-web
   ```

   `./dev/setup` and `./dev/start-web` install JavaScript dependencies through the repository root workspace, so you do not need a separate `cd web && pnpm install` step.

1. Set up your application by visiting `http://localhost:3000`.

1. Start the worker service (executes queued async tasks).

   ```bash
   ./dev/start-worker
   ```

1. Start Celery Beat when scheduled tasks are needed. This is required when
   `KNOWLEDGE_FS_LIFECYCLE_WORKER_ENABLED=true` so provisioning and deletion
   outbox commands are dispatched to the lifecycle worker.

   ```bash
   ./dev/start-beat
   ```

### Environment notes

> [!IMPORTANT]
>
> When the frontend and backend run on different subdomains, set COOKIE_DOMAIN to the site’s top-level domain (e.g., `example.com`). The frontend and backend must be under the same top-level domain in order to share authentication cookies.

Leave `SECRET_KEY` empty to let Dify generate a persistent key in the storage directory. To manage it explicitly, generate a value with `openssl rand -base64 42` and set `SECRET_KEY` in `api/.env`.

### Hosted AI credits (Cloud)

`HOSTED_<PROVIDER>_TRIAL_MODELS` and `HOSTED_<PROVIDER>_PAID_MODELS` accept comma-separated model IDs. A workspace uses only its plan's list. `HOSTED_MODEL_CREDIT_CONFIG` sets prices by the same IDs (default: 1 credit); a price does not grant access.

For example, with OpenAI hosting credentials configured:

```dotenv
HOSTED_OPENAI_TRIAL_ENABLED=true
HOSTED_OPENAI_TRIAL_MODELS=gpt-4o-mini
HOSTED_OPENAI_PAID_ENABLED=true
HOSTED_OPENAI_PAID_MODELS=gpt-4o
HOSTED_MODEL_CREDIT_CONFIG=gpt-4o:0
```

A paid workspace can use hosted `gpt-4o` even with no remaining credits. A trial workspace cannot use it on hosted credentials, regardless of balance. To offer a model to both plans, include its ID in both lists. An empty list means **no name restriction** on the provider's hosted models; to close a bucket, turn off its `*_ENABLED` flag.

### Timezones and local-time conversion

The backend uses `zoneinfo` with the system IANA timezone database, falling back to the explicitly required `tzdata` package. `LOG_TZ` is validated when configuration loads. Valid names and aliases are accepted, and differently cased names such as `utc` and `asia/shanghai` are resolved to their canonical spelling when needed. Unknown nonempty values are rejected; they never silently fall back to UTC. Explicit `None` and empty-string values retain their existing unset behavior.

When parsing a local time without an explicit UTC offset, `parse_time_range` and the Time conversion tools apply these rules:

- A repeated time resolves to its **later occurrence**.
- A nonexistent time shifts **forward by the actual size of the timezone transition**, preserving its position within the gap. The returned local time is normalized to a real wall-clock time.

The `pytz` migration intentionally changes the repeated-hour choice in `Europe/Dublin`: `2024-10-27 01:30` now resolves to `01:30Z` (`01:30+00:00`), whereas the previous `is_dst=False` policy selected `00:30Z` (`01:30+01:00`). Both instants exist; the new policy consistently chooses by chronological order rather than by the timezone database's DST label. New York's existing later-occurrence behavior is preserved.

## Testing

Test real production behavior with real objects. Do not use mocks, `SimpleNamespace`, or other shortcuts that bypass real testing.

Backend unit-test directories must exactly mirror the production code's relative directory structure, and filenames must match the production filenames with a `test_` prefix. For example, `api/libs/schedule_utils.py` maps to `api/tests/unit_tests/libs/test_schedule_utils.py`.

Apply the same rule to provider-local suites: `<provider>/src/<package>/module.py` maps to `<provider>/tests/unit_tests/src/<package>/test_module.py`.

Run from the repository root:

```bash
uv sync --project api --group dev
make test
make test TARGET_TESTS=./api/tests/unit_tests/<path>
make lint
make type-check
```

`make test` includes provider unit tests and runs controller tests separately. Integration suites are CI-only and are not expected to run locally. Test environment defaults live in `api/pyproject.toml` under `tool.pytest_env`; see the backend [agent guide](AGENTS.md) for package conventions.

## API contracts

Service API requests that resolve an EndUser are forbidden when the app's current
published workflow declares EndUser tool authentication. A caller-supplied `user`
identifier is not proof of personal authorization. This applies to both app API
keys and resource access tokens, before any EndUser is provisioned or logged in.
App/account-only operations remain available, and unpublished draft requirements
do not change access to the current publication.
Execution also checks the selected workflow version, including explicit historical
versions and graphs reloaded by queued or resumed tasks. These paths cannot bypass
the restriction by selecting a different publication after app-level admission.

The [API schema guide](controllers/API_SCHEMA_GUIDE.md) owns schema changes and verification. Generate the OpenAPI specifications and TypeScript/Zod contracts through the workspace script:

```bash
pnpm -C packages/contracts gen-api-contract
```

Refresh the checked-in Markdown reference with:

```bash
uv run --project api python api/dev/generate_swagger_markdown_docs.py \
  --swagger-dir packages/contracts/openapi --markdown-dir api/openapi/markdown --keep-swagger-json
```

Update the backend schema owner and regenerate contracts instead of converting types manually or editing generated files.

## Enterprise single-URL webhooks

The existing `/triggers/webhook/<webhook_id>` URL identifies a logical app/node
binding. In Enterprise, each receipt snapshots Built-in (when admitted) and every
enabled, ready, non-suspended AppRunner deployment returned by the trusted inner
targets API. Built-in switches never gate AppRunner. If no target is admitted,
the endpoint returns 404 without storing an empty receipt. CE/Cloud and the debug
URL retain native execution semantics; debug never broadcasts.

Publication atomically saves the logical node configuration used for the single
HTTP response. Draft edits, switches, target order, and subsequent node deletion
cannot substitute an environment-specific response. Bindings and their last
published configuration survive graph deletion for older deployed revisions.
This unreleased schema has no legacy per-environment URL migration/backfill.

The public handler bounds body bytes to the lower of the configured webhook
limit and 10 MiB, combined header-name/value UTF-8 bytes to 64 KiB, query bytes to
64 KiB, and method length to 16. It stores raw body bytes as base64, not a Flask
request or parsed files. Queries must be valid UTF-8 or percent-encoded; UTF-8
decode/encode preserves their bytes through the JSON inner contract, including
percent escapes, repeated parameters, and `+`. Host and headers are forwarded as
received. Caller `Idempotency-Key` headers are ordinary headers, not event IDs.

A successful HTTP response means the receipt and complete target plan committed
atomically, not that every workflow has already executed. Parsing, validation,
and file ownership belong to each target; failures are recorded independently.
AppRunner 4xx rejections other than 429 are terminal; throttling, server errors,
and transport errors retry only that target with the same UUID event/revision/
environment admission epoch and trigger admission epoch. Retry never discovers
newly enabled deployments. Disabling a Built-in webhook atomically cancels its
pending/running deliveries and clears their leases; re-enabling accepts new
requests without replaying the old ones. Already-created workflow logs retain
their existing execution semantics.

Run Celery workers consuming `triggered_workflow_dispatcher` and Celery beat.
`ENABLE_WEBHOOK_DELIVERY_RECOVERY_TASK` defaults on: every 30 seconds it wakes
up to 100 due deliveries, recovers abandoned five-minute leases, and removes up
to 100 complete terminal plans older than `WORKFLOW_LOG_RETENTION_DAYS` (default
30). Pending/running plans and their successful siblings are never purged.
Disabling recovery disables both retries after a lost wakeup and payload cleanup.
The existing app-deletion task separately removes every delivery state and then
its raw receipts in tenant/app-scoped batches. If delivery deletion fails,
receipt deletion waits for the cleanup retry rather than orphaning active work.

Built-in stores one SQL workflow-trigger log per delivery, before broker
publication. Recovery republishes that same log; the existing worker's SQL claim
and renewable execution lease prevent another internal start. If a worker dies
after execution may have started, the existing worker reconciles a persisted
result or refuses automatic replay with an unknown-result failure. This is not
exactly-once external workflow side effects. File creation before log commit may
leave an unused upload on a crash; no duplicate workflow start is required to
recover broker publication. AppRunner owns its event deduplication and admission
rechecks independently.
